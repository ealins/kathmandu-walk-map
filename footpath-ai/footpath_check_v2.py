#!/usr/bin/env python3
"""Ask a vision model whether main roads in the Kathmandu valley have a footpath,
using Mapillary street photos. Standard library only.

Test mode (default): takes roads that ALREADY have a sidewalk tag in OSM and checks
how often the model agrees. Run mode (--mode unknown): classifies roads with no tag.
Results go to results_v2.csv and are cached in cache_v2.json, so re-runs don't pay twice.

Keys are read from keys.txt or the environment:
  NVIDIA_API_KEY (or OPENROUTER_API_KEY with --provider openrouter), MAPILLARY_TOKEN

OpenRouter extras (no photo calls):
  --provider openrouter --list-models   vision models, free ones marked, with context length
  --provider openrouter --key-info      this key's limit, usage and free-tier status
Re-check reviewed roads with another model:
  --provider openrouter --model <id> --ids-from confirmed.json --reuse-photos-from cache_unknown_v2.json
"""
import argparse, base64, csv, io, json, math, os, re, sys, time, urllib.error, urllib.parse, urllib.request

sys.stdout.reconfigure(errors='replace') if hasattr(sys.stdout, 'reconfigure') else None

BBOX = (27.58, 85.20, 27.80, 85.52)  # same area as footpaths.html
OVERPASS = ['https://overpass.private.coffee/api/interpreter',
            'https://overpass-api.de/api/interpreter',
            'https://maps.mail.ru/osm/tools/overpass/api/interpreter',
            'https://overpass.kumi.systems/api/interpreter']
NVIDIA_URL = 'https://integrate.api.nvidia.com/v1/chat/completions'
OPENROUTER_URL = 'https://openrouter.ai/api/v1/chat/completions'
CLOUDFLARE_URL = 'https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions'
PROVIDERS = {'nvidia': ('NVIDIA_API_KEY', NVIDIA_URL), 'openrouter': ('OPENROUTER_API_KEY', OPENROUTER_URL),
             'cloudflare': ('CLOUDFLARE_API_TOKEN', CLOUDFLARE_URL),
             'kimi': ('MOONSHOT_API_KEY', 'https://api.moonshot.ai/v1/chat/completions')}
# Check the exact name on build.nvidia.com; set --model if this one is not offered.
DEFAULT_MODEL = 'nvidia/nemotron-3.5-super-vl-120b-a12b'
PROMPT = ('This photo was taken from a vehicle or on foot on or beside a road. '
          'Is there a pedestrian footpath or sidewalk beside the carriageway? '
          'Answer yes only if you can see a paved or kerbed walking strip beside the carriageway. '
          'Answer no only if the road edge is clearly visible and there is no such strip. '
          'Answer unsure if the road edge is dark, hidden by vehicles or people, cut off, '
          'or the camera looks far from the road. '
          'Answer with one word only: yes, no, or unsure.')
MAX_DIST_M = 25
MAX_PHOTOS = 3
GOOD_SINCE_MS = 1546300800000  # 2019-01-01 UTC
YES = {'both', 'left', 'right', 'separate', 'yes'}
NO = {'no', 'none'}


def status(tags):
    v = tags.get('sidewalk')
    if v:
        if v in YES: return 'yes'
        if v in NO: return 'no'
    b, l, r = tags.get('sidewalk:both'), tags.get('sidewalk:left'), tags.get('sidewalk:right')
    if any(x in ('yes', 'separate') for x in (b, l, r) if x): return 'yes'
    if b in NO: return 'no'
    if l in NO and r in NO: return 'no'
    return 'unk'


def fetch_json(url, data=None, headers=None, timeout=90):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def roads(mode):
    """Road list from Overpass; saved to roads_<mode>.json and reused if Overpass is down."""
    saved = f'roads_{mode}.json'
    for attempt in range(6):
        out = roads_overpass(mode)
        if out is not None:
            json.dump(out, open(saved, 'w', encoding='utf-8'))
            return out
        if os.path.exists(saved):
            print('Overpass down; using the saved road list', saved, file=sys.stderr)
            return json.load(open(saved, encoding='utf-8'))
        print('No Overpass server answered; waiting 2 min and trying again.', file=sys.stderr)
        time.sleep(120)
    sys.exit('No Overpass server answered. Try again later.')


def roads_overpass(mode):
    q = ('[out:json][timeout:120];way["highway"~"^(trunk|primary|secondary|tertiary)(_link)?$"]'
         f'({",".join(map(str, BBOX))});out tags geom;')
    for url in OVERPASS:
        try:
            j = fetch_json(url, data=urllib.parse.urlencode({'data': q}).encode(), timeout=150,
                           headers={'User-Agent': 'kathmandu-walk-map-footpath-check/1.0',
                                    'Accept': 'application/json',
                                    'Content-Type': 'application/x-www-form-urlencoded'})
            if j.get('elements'):
                break
        except Exception as e:
            print('Overpass server failed, trying next:', url, e, file=sys.stderr)
    else:
        return None
    out = []
    for w in j['elements']:
        if not w.get('geometry'):
            continue
        s = status(w.get('tags', {}))
        if mode == 'any' or (mode == 'test' and s in ('yes', 'no')) or (mode == 'unknown' and s == 'unk'):
            g = w['geometry']
            mid = g[len(g) // 2]
            t = w.get('tags', {})
            out.append({'id': w['id'], 'name': t.get('name', ''), 'hw': t.get('highway', ''),
                        'lanes': t.get('lanes', ''), 'width': t.get('width', ''),
                        'osm': s, 'lat': mid['lat'], 'lon': mid['lon'], 'len_km': way_km(g)})
    return out


def reviewed_roads(truth, old_photos):
    """Road list for --ids-from without Overpass: names and lengths from earlier results,
    coordinates from the OSM API only for roads that have no earlier photos to reuse."""
    known = {}
    for fn in ('results_unknown_v2.csv', 'review_yes.csv'):
        if os.path.exists(fn):
            for row in csv.DictReader(open(fn, encoding='utf-8')):
                if row.get('osm_way'):
                    known.setdefault(row['osm_way'], row)
    if os.path.exists('roads_any.json'):  # saved Overpass list has coordinates for every road
        for rr in json.load(open('roads_any.json', encoding='utf-8')):
            known.setdefault(str(rr['id']), {})
            known[str(rr['id'])].update(name=rr['name'], length_km=rr['len_km'], lat=rr['lat'], lon=rr['lon'])
    out = []
    for wid in sorted(truth, key=int):
        k = known.get(wid, {})
        if k.get('lat') is not None:
            out.append({'id': int(wid), 'name': k.get('name', ''), 'osm': 'unk', 'lat': k['lat'], 'lon': k['lon'],
                        'len_km': float(k.get('length_km') or 0)})
            continue
        r = {'id': int(wid), 'name': k.get('name', ''), 'osm': 'unk', 'lat': None, 'lon': None,
             'len_km': float(k.get('length_km') or 0)}
        if len((old_photos.get(wid) or {}).get('photos') or []) < 2:
            try:
                j = fetch_json(f'https://api.openstreetmap.org/api/0.6/way/{wid}/full.json',
                               headers={'User-Agent': 'kathmandu-walk-map-footpath-check/1.0'})
                nodes = [e for e in j['elements'] if e['type'] == 'node']
                way = next(e for e in j['elements'] if e['type'] == 'way')
                byid = {n['id']: n for n in nodes}
                g = [byid[n] for n in way['nodes'] if n in byid]
                mid = g[len(g) // 2]
                r.update(lat=mid['lat'], lon=mid['lon'], name=way.get('tags', {}).get('name', r['name']),
                         len_km=way_km(g))
            except Exception as e:
                print('Could not get way', wid, 'from the OSM API:', e, file=sys.stderr)
            time.sleep(1)
        out.append(r)
    return out


def way_km(g):
    return sum(math.hypot((b['lon'] - a['lon']) * 111320 * math.cos(math.radians(a['lat'])),
                          (b['lat'] - a['lat']) * 110574) for a, b in zip(g, g[1:])) / 1000


def inside_ring(lon, lat, poly):
    c = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i - 1], poly[i]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            c = not c
    return c


def should_stop(e):
    """Stop the whole run on rate-limit, payment or credit style errors."""
    code = getattr(e, 'code', None)
    body = ''
    try:
        body = e.read().decode(errors='replace')[:300] if hasattr(e, 'read') else ''
    except Exception:
        pass
    text = (str(e) + ' ' + body).lower()
    if code in (402, 403, 429) or any(w in text for w in ('credit', 'quota', 'billing', 'insufficient')):
        return f'HTTP {code}: {body[:150]}' if code else text[:150]
    return None


def good_photos(token, lat, lon, max_m=None):
    """Up to 3 photos within 25 m (or max_m): newest first."""
    max_m = max_m or MAX_DIST_M
    d = max(0.0004, max_m / 100000 * 1.6)  # box a bit larger than the radius
    q = urllib.parse.urlencode({'fields': 'id,geometry,thumb_1024_url,captured_at',
                                'bbox': f'{lon-d},{lat-d},{lon+d},{lat+d}', 'limit': 20})
    j = fetch_json('https://graph.mapillary.com/images?' + q,
                   headers={'Authorization': 'OAuth ' + token})
    keep = []
    for im in j.get('data', []):
        ilon, ilat = im['geometry']['coordinates']
        dd = math.hypot((ilon - lon) * 111320 * math.cos(math.radians(lat)), (ilat - lat) * 110574)
        if im.get('thumb_1024_url') and dd <= max_m:
            keep.append(im)
    keep.sort(key=lambda im: im.get('captured_at') or 0, reverse=True)  # newest first, so 2019+ come first
    return keep[:MAX_PHOTOS]


def photos_by_id(token, ids):
    """Same photos as an earlier run, so two models see identical images."""
    out = []
    for pid in ids:
        j = fetch_json(f'https://graph.mapillary.com/{pid}?fields=id,thumb_1024_url,captured_at',
                       headers={'Authorization': 'OAuth ' + token})
        if j.get('thumb_1024_url'):
            out.append(j)
    return out


def combine(answers):
    if answers.count('yes') >= 2 and 'no' not in answers:
        return 'yes'
    if answers.count('no') >= 2 and 'yes' not in answers:
        return 'no'
    return 'unsure'


def ask_model(key, model, img_bytes, url=NVIDIA_URL):
    b64 = base64.b64encode(img_bytes).decode()
    body = {'model': model, 'max_tokens': 2048, 'temperature': 0,
            'messages': [{'role': 'user', 'content': [
                {'type': 'text', 'text': PROMPT},
                {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + b64}}]}]}
    headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
    if url == OPENROUTER_URL:
        headers['X-Title'] = 'footpath-check'
    for wait in (30, 60, 120, 240, None):
        try:
            j = fetch_json(url, data=json.dumps(body).encode(), headers=headers, timeout=180)
            break
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors='replace')
            # OpenRouter free models: the provider behind the model is busy. This does not
            # use up the daily free quota, so wait and try again instead of stopping.
            if e.code == 429 and ('upstream' in text or url == NVIDIA_URL) and wait:
                print(f'  rate-limited (429), waiting {wait} s', file=sys.stderr)
                time.sleep(wait)
                continue
            raise urllib.error.HTTPError(e.url, e.code, e.msg, e.headers, io.BytesIO(text.encode()))
    if 'error' in j and not j.get('choices'):
        raise RuntimeError('model error: ' + json.dumps(j['error'])[:200])
    if 'cloudflare' in url and j.get('usage'):
        print('  usage', json.dumps(j['usage']), file=sys.stderr)
    msg = j['choices'][0]['message']
    content = msg.get('content') or ''
    if isinstance(content, list):
        content = ' '.join(part.get('text', '') for part in content if isinstance(part, dict))
    content = content.strip().lower()
    found = re.findall(r'\b(yes|no|unsure)\b', content)
    if found:
        return found[-1]
    text = msg.get('reasoning_content') or msg.get('reasoning') or content or 'no text'
    return 'empty: ' + text[:80].replace('\n', ' ')


def load_keys():
    # Keys can come from keys.txt next to this script (NAME=value lines) instead of the environment.
    keyfile = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'keys.txt')
    if os.path.exists(keyfile):
        for line in open(keyfile, encoding='utf-8'):
            line = line.strip()
            if line.startswith('#'):
                continue
            sep = '=' if '=' in line else (':' if ':' in line else None)
            if sep:
                k, v = line.split(sep, 1)
                k = k.strip()
                if 'kimi' in k.lower() or 'moonshot' in k.lower():
                    k = 'MOONSHOT_API_KEY'  # accept 'kimi api key: ...' style lines too
                if v.strip() and k not in os.environ:
                    os.environ[k] = v.strip()
    return keyfile


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['test', 'unknown'], default='test')
    ap.add_argument('--limit', type=int, default=20, help='roads to check this run')
    ap.add_argument('--provider', choices=sorted(PROVIDERS), default='nvidia')
    ap.add_argument('--model', default=None, help='model id; required with --provider openrouter')
    ap.add_argument('--out', default=None)
    ap.add_argument('--max-calls', type=int, default=0, help='stop after this many model calls (0 = no cap)')
    ap.add_argument('--far', type=float, default=0, help='if fewer than 2 photos within 25 m, look this far (m)')
    ap.add_argument('--sleep', type=float, default=5, help='seconds between model calls')
    ap.add_argument('--cache', default=None, help='cache file (default depends on mode and provider)')
    ap.add_argument('--ids-from', default=None, help='JSON {way_id: "yes"/"no"}: check only these roads and score against it')
    ap.add_argument('--reuse-photos-from', default=None, help='cache file whose photo ids to reuse, so the same photos are judged')
    ap.add_argument('--list-models', action='store_true', help='list vision models for the provider, then stop')
    ap.add_argument('--check-keys', action='store_true', help='say which key names were found (never prints values)')
    ap.add_argument('--ping', action='store_true', help='make ONE tiny test call to --model, then stop')
    ap.add_argument('--key-info', action='store_true', help='openrouter only: show the key limit and usage, then stop')
    a = ap.parse_args()

    keyfile = load_keys()
    if a.check_keys:
        for n in ('MAPILLARY_TOKEN', 'NVIDIA_API_KEY', 'OPENROUTER_API_KEY', 'CLOUDFLARE_API_TOKEN', 'CLOUDFLARE_ACCOUNT_ID', 'MOONSHOT_API_KEY'):
            v = os.environ.get(n) or ''
            print(f'{n:22} {"present, " + str(len(v)) + " characters" if v else "MISSING"}')
        if os.path.exists(keyfile):
            names = []
            for line in open(keyfile, encoding='utf-8'):
                line = line.strip()
                names.append(line.split('=', 1)[0].strip() if '=' in line else
                             line.split(':', 1)[0].strip() + ' (with ":")' if ':' in line else
                             ('(blank line)' if not line else f'(line with no "=", {len(line)} characters)'))
            print('Names in keys.txt, in order:', ', '.join(names))
        return
    key_name, api_url = PROVIDERS[a.provider]
    nkey, mtok = os.environ.get(key_name), os.environ.get('MAPILLARY_TOKEN')
    if not nkey:
        sys.exit(f'{key_name} missing. Put it in keys.txt next to this script.')
    if a.provider == 'cloudflare':
        acct = os.environ.get('CLOUDFLARE_ACCOUNT_ID')
        if not acct:
            sys.exit('CLOUDFLARE_ACCOUNT_ID missing. Put it in keys.txt next to this script.')
        api_url = CLOUDFLARE_URL.format(account=acct)
        a.model = a.model or '@cf/meta/llama-4-scout-17b-16e-instruct'

    if a.ping:
        tiny = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')
        model = a.model or DEFAULT_MODEL
        try:
            print('ping', a.provider, model, '->', ask_model(nkey, model, tiny, api_url))
        except urllib.error.HTTPError as e:
            print('ping', a.provider, model, '-> HTTP', e.code, e.read().decode(errors='replace')[:200])
        return

    if a.provider == 'kimi' and (a.list_models or a.key_info):
        auth = {'Authorization': 'Bearer ' + nkey, 'Accept': 'application/json'}
        for base in ('https://api.moonshot.ai', 'https://api.moonshot.cn'):
            try:
                if a.key_info:
                    print(base, 'balance:', fetch_json(base + '/v1/users/me/balance', headers=auth).get('data'))
                else:
                    ms = fetch_json(base + '/v1/models', headers=auth).get('data', [])
                    print(base, 'models:')
                    for m in sorted(ms, key=lambda m: m['id']):
                        extra = {k: m[k] for k in ('supports_image_in', 'context_length') if k in m}
                        print('  ', m['id'], extra or '')
            except urllib.error.HTTPError as e:
                print(base, '-> HTTP', e.code, e.read().decode(errors='replace')[:150])
            except Exception as e:
                print(base, '->', e)
        return

    if a.provider == 'openrouter' and (a.list_models or a.key_info):
        auth = {'Authorization': 'Bearer ' + nkey, 'Accept': 'application/json'}
        if a.key_info:
            d = fetch_json('https://openrouter.ai/api/v1/key', headers=auth).get('data', {})
            for k in ('limit', 'limit_remaining', 'limit_reset', 'usage', 'usage_daily',
                      'usage_monthly', 'is_free_tier', 'free_model_daily_requests', 'effective_budget'):
                if k in d:
                    print(f'{k:16} {d[k]}')
            try:
                c = fetch_json('https://openrouter.ai/api/v1/credits', headers=auth).get('data', {})
                print(f"{'total_credits':16} {c.get('total_credits')}\n{'total_usage':16} {c.get('total_usage')}")
            except Exception as e:
                print('credits endpoint not available for this key:', e)
            return
        ms = fetch_json('https://openrouter.ai/api/v1/models', headers=auth).get('data', [])
        vis = [m for m in ms if 'image' in (m.get('architecture') or {}).get('input_modalities', [])]
        free = lambda m: str((m.get('pricing') or {}).get('prompt')) in ('0', '0.0') and \
            str((m.get('pricing') or {}).get('completion')) in ('0', '0.0')
        vis.sort(key=lambda m: (not free(m), m['id']))
        print(f'{len(vis)} models accept image input, {sum(map(free, vis))} of them free.\n')
        print(f"{'free':5} {'context':>9}  id")
        for m in vis:
            print(f"{'FREE' if free(m) else '':5} {m.get('context_length') or '':>9}  {m['id']}")
        return
    if not mtok:
        sys.exit('MAPILLARY_TOKEN missing. Put it in keys.txt next to this script.')
    if a.provider != 'nvidia' and not a.model:
        sys.exit('Give --model with --provider openrouter (see --list-models).')
    a.model = a.model or DEFAULT_MODEL

    if a.list_models:
        j = fetch_json('https://integrate.api.nvidia.com/v1/models',
                       headers={'Authorization': 'Bearer ' + nkey, 'Accept': 'application/json'})
        words = ('vision', 'vl', 'vlm', 'omni', 'cosmos', 'neva', 'paligemma', 'phi-3', 'phi-4', 'llama-4', 'gemma-3', 'pixtral', 'qwen', 'kosmos', 'fuyu')
        ids = sorted(m['id'] for m in j.get('data', []) if any(w in m['id'].lower() for w in words))
        print('Model ids that may accept images (check each on build.nvidia.com):')
        print('\n'.join(ids) or '(none matched; list was empty)')
        print('\nProbing each with a tiny test image (about 1 cheap call each):')
        tiny = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')
        for mid in ids:
            body = {'model': mid, 'max_tokens': 5, 'temperature': 0,
                    'messages': [{'role': 'user', 'content': [
                        {'type': 'text', 'text': 'Say ok.'},
                        {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + tiny}}]}]}
            req = urllib.request.Request(NVIDIA_URL, data=json.dumps(body).encode(),
                                         headers={'Authorization': 'Bearer ' + nkey, 'Content-Type': 'application/json'})
            try:
                urllib.request.urlopen(req, timeout=60).read()
                print('  WORKS      ', mid)
            except urllib.error.HTTPError as e:
                print('  HTTP', e.code, '  ', mid, '-', e.read().decode(errors='replace')[:90].replace('\n', ' '))
            except Exception as e:
                print('  FAILED     ', mid, '-', str(e)[:90])
        return

    truth = json.load(open(a.ids_from, encoding='utf-8')) if a.ids_from else None
    if truth:
        a.mode = 'unknown'  # same CSV layout; road list comes from the file instead
    if a.provider != 'nvidia':
        cache_file = a.cache or f'cache_{a.provider}.json'
        a.out = a.out or (f'results_{a.provider}_reviewed.csv' if truth else f'results_{a.provider}_{a.mode}.csv')
    else:
        cache_file = a.cache or ('cache_v2.json' if a.mode == 'test' else 'cache_unknown_v2.json')
        a.out = a.out or ('results_v2.csv' if a.mode == 'test' else 'results_unknown_v2.csv')
    cache = json.load(open(cache_file, encoding='utf-8')) if os.path.exists(cache_file) else {}
    old_photos = json.load(open(a.reuse_photos_from, encoding='utf-8')) if a.reuse_photos_from else {}
    if truth:
        rows = reviewed_roads(truth, old_photos)
        print(f'{len(rows)} of {len(truth)} reviewed roads ready.')
    else:
        rows = roads(a.mode)
    if truth:
        pass
    elif a.mode == 'unknown':
        # Only sections whose middle point is inside the Ring Road, longest first.
        ring = json.load(open('ring_road_polygon.json', encoding='utf-8'))['polygon']
        rows = [r for r in rows if inside_ring(r['lon'], r['lat'], ring)]
        rows.sort(key=lambda r: -r['len_km'])
    else:
        rows.sort(key=lambda r: r['id'])
    rows = rows[:a.limit]
    print(f'{len(rows)} roads to check in {a.mode} mode.')

    calls = errors_in_row = 0
    answers = {}
    with open(a.out, 'w', newline='', encoding='utf-8') as f:
        wr = csv.writer(f)
        if a.mode == 'test':
            wr.writerow(['osm_way', 'name', 'osm_tag', 'model_answer', 'photo_ids', 'photo_years', 'photo_answers'])
        else:
            wr.writerow(['osm_way', 'name', 'model_answer', 'photos_used', 'newest_photo_year', 'length_km', 'osm_link'])
        for r in rows:
            key = str(r['id'])
            c = cache.get(key)
            if a.max_calls and calls >= a.max_calls and (not c or c['answer'] == 'error'):
                print(f'Reached --max-calls {a.max_calls}; stopping. Re-run to continue.')
                break
            if not c or c['answer'] == 'error':
                got, step = [], 'finding Mapillary photos'
                ids, years, ans = [], [], 'error'
                try:
                    prev = (old_photos.get(key) or {}).get('photos') or []
                    if len(prev) >= 2:
                        photos = photos_by_id(mtok, prev)
                    elif r['lat'] is None:
                        raise RuntimeError('no location for this road')
                    else:
                        photos = good_photos(mtok, r['lat'], r['lon'])
                        if len(photos) < 2 and a.far:
                            photos = good_photos(mtok, r['lat'], r['lon'], a.far)
                    if len(photos) < 2:
                        ans = 'no_good_photo'
                    else:
                        for p in photos:
                            step = 'downloading a photo'
                            img = urllib.request.urlopen(p['thumb_1024_url'], timeout=60).read()
                            step = f'asking the {a.provider} model'
                            got.append(ask_model(nkey, a.model, img, api_url))
                            calls += 1
                            ids.append(p['id'])
                            years.append(time.gmtime((p.get('captured_at') or 0) / 1000).tm_year)
                            time.sleep(a.sleep)  # stay under free-tier rate limits (1.5 s hit 429 on nemotron)
                        ans = combine(got)
                except Exception as e:
                    print('Error on road', key, 'while', step, '->', e, file=sys.stderr)
                    why = should_stop(e)
                    if why:
                        print(f'Model calls made before stopping: {calls}.', file=sys.stderr)
                        sys.exit('Stopped on ' + why)
                c = {'answer': ans, 'photos': ids, 'years': years, 'photo_answers': got}
                # Not cached, so a re-run retries: roads where a reply came back empty.
                if not any(g.startswith('empty') for g in got):
                    cache[key] = c
                    json.dump(cache, open(cache_file, 'w', encoding='utf-8'))
                errors_in_row = errors_in_row + 1 if ans == 'error' else 0
            answers[key] = c['answer']
            name = r['name'].encode('ascii', 'replace').decode()
            if a.mode == 'test':
                wr.writerow([r['id'], name, r['osm'], c['answer'],
                             ' '.join(c['photos']), ' '.join(map(str, c['years'])),
                             ' '.join(g.split(':')[0] for g in c['photo_answers'])])
            else:
                wr.writerow([r['id'], name, c['answer'], len(c['photos']), max(c['years'], default=''),
                             round(r['len_km'], 3), f"https://www.openstreetmap.org/way/{r['id']}"])
            f.flush()
            if errors_in_row > 20:
                print(f'Model calls made before stopping: {calls}.', file=sys.stderr)
                sys.exit('Stopped: more than 20 roads in a row failed.')

    if a.mode == 'test':
        ok = tot = 0
        for r in rows:
            ans = answers.get(str(r['id']))
            if ans in ('yes', 'no'):
                tot += 1
                ok += (ans == ('yes' if r['osm'] == 'yes' else 'no'))
        print(f'Agreement with OSM on answered roads: {ok}/{tot}. Unsure or failed answers are not counted.')
    if truth:
        tally = {}
        for r in rows:
            k = str(r['id'])
            ans = answers.get(k)
            tally[(truth[k], ans)] = tally.get((truth[k], ans), 0) + 1
        ok = sum(n for (t, m), n in tally.items() if t == m)
        tot = sum(n for (t, m), n in tally.items() if m in ('yes', 'no'))
        print(f'Agreement with your review on answered roads: {ok}/{tot} (of {len(rows)} roads).')
        for (t, m), n in sorted(tally.items(), key=lambda x: str(x)):
            print(f'  reviewed {t:3} -> model {m}: {n}')
    print(f'Model calls made this run: {calls}. Results: {a.out}')


if __name__ == '__main__':
    main()
