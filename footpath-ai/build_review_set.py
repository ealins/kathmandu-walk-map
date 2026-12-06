"""Build one manual review page for a set of untagged roads.
Usage: python build_review_set.py <name> <inside|outside> <classes,comma,separated> [start] [count]
Example: python build_review_set.py round5 outside tertiary 0 300
Writes <name>/index.html with up to 3 local photos per road (Mapillary, within 25 m),
shortest roads first. Roads you already answered (confirmed*.json, answers_round*.csv) are left out.
Keys come from keys.txt via footpath_check_v2.load_keys(); nothing is printed."""
import csv, glob, json, os, re, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import footpath_check_v2 as fc

name, where, classes = sys.argv[1], sys.argv[2], sys.argv[3].split(',')
start = int(sys.argv[4]) if len(sys.argv) > 4 else 0
count = int(sys.argv[5]) if len(sys.argv) > 5 else 10 ** 6
keyname = sys.argv[6] if len(sys.argv) > 6 else name  # keep saved answers when rebuilding an existing page
fc.load_keys()
tok = os.environ['MAPILLARY_TOKEN']

ring = json.load(open('ring_road_polygon.json', encoding='utf-8'))['polygon']
done = set()
for f in glob.glob('confirmed*.json'):
    done |= set(json.load(open(f, encoding='utf-8')))
for f in glob.glob('answers_round*.csv'):
    done |= {r['osm_way'] for r in csv.DictReader(open(f, encoding='utf-8-sig'))}
cache = json.load(open('cache_unknown_v2.json', encoding='utf-8'))
cls = lambda r: r['hw'].replace('_link', '')
if where.startswith('ids='):
    # A given list of road ids (e.g. roads you marked "can't tell"); answered-in-CSV roads are allowed.
    want = set(json.load(open(where[4:], encoding='utf-8')))
    rows = [r for r in json.load(open('roads_any.json', encoding='utf-8'))
            if str(r['id']) in want and cls(r) in classes]
else:
    rows = [r for r in json.load(open('roads_any.json', encoding='utf-8'))
            if r['osm'] == 'unk' and cls(r) in classes and str(r['id']) not in done
            and fc.inside_ring(r['lon'], r['lat'], ring) == (where == 'inside')]
rows.sort(key=lambda r: (classes.index(cls(r)), r['len_km']))
rows = rows[start:start + count]
print(len(rows), 'roads for', name, flush=True)

os.makedirs(f'{name}/photos', exist_ok=True)
out, fails, no_photo = [], 0, 0
used = {}  # photo id -> road that first showed it
# Photos already shown on an earlier page are avoided too (value None = not on this page).
for old in os.environ.get('AVOID_PAGES', '').split(','):
    if old and os.path.exists(old):
        for x in json.loads(re.search(r'const ROADS=(\[.*?\]);', open(old, encoding='utf-8').read(), re.S).group(1)):
            for m in x['imgs']:
                used.setdefault(m['src'].rsplit('_', 1)[-1][:-4], None)


def candidates(lat, lon, max_m=None):
    """All photos within 25 m, newest first (same rule as the model run, without the cut to 3)."""
    max_m = max_m or fc.MAX_DIST_M
    d = max_m / 100000 * 1.6
    q = urllib.parse.urlencode({'fields': 'id,geometry,thumb_1024_url,captured_at',
                                'bbox': f'{lon-d},{lat-d},{lon+d},{lat+d}', 'limit': 50})
    j = fc.fetch_json('https://graph.mapillary.com/images?' + q, headers={'Authorization': 'OAuth ' + tok})
    keep = []
    for im in j.get('data', []):
        ilon, ilat = im['geometry']['coordinates']
        dd = fc.math.hypot((ilon - lon) * 111320 * fc.math.cos(fc.math.radians(lat)), (ilat - lat) * 110574)
        if im.get('thumb_1024_url') and dd <= max_m:
            keep.append(im)
    keep.sort(key=lambda im: im.get('captured_at') or 0, reverse=True)
    return keep
for i, r in enumerate(rows, 1):
    key = str(r['id'])
    try:
        cand = [{'id': p['id'], 'year': time.gmtime((p.get('captured_at') or 0) / 1000).tm_year,
                 'url': p['thumb_1024_url']} for p in candidates(r['lat'], r['lon'])]
        far = False
        if not cand:
            cand = [{'id': p['id'], 'year': time.gmtime((p.get('captured_at') or 0) / 1000).tm_year,
                     'url': p['thumb_1024_url']} for p in candidates(r['lat'], r['lon'], 60)]
            far = bool(cand)
    except Exception as e:
        print('photo search failed', key, str(e)[:80], file=sys.stderr)
        cand, far = [], False
    fresh = [p for p in cand if p['id'] not in used]
    photos = fresh[:3] if fresh else cand[:3]
    same_as = sorted({used[p['id']] for p in photos if used.get(p['id'])})
    imgs = []
    for p in photos:
        fn = f"photos/{key}_{p['id']}.jpg"
        path = os.path.join(name, fn)
        if not os.path.exists(path):
            try:
                url = p.get('url') or fc.fetch_json(
                    f"https://graph.mapillary.com/{p['id']}?fields=thumb_1024_url",
                    headers={'Authorization': 'OAuth ' + tok})['thumb_1024_url']
                open(path, 'wb').write(urllib.request.urlopen(url, timeout=60).read())
            except Exception as e:
                fails += 1
                print('photo failed', key, p['id'], str(e)[:80], file=sys.stderr)
                continue
        imgs.append({'src': fn, 'year': p['year'], 'link': f"https://www.mapillary.com/app/?pKey={p['id']}"})
    no_photo += not imgs
    for p in photos:
        used.setdefault(p['id'], key)
    note = ' · photos up to 60 m away' if far else ''
    out.append({'id': key, 'name': (r['name'] or '(no name)') + ' · ' + r['hw'].replace('_', ' ') + note,
                'km': f"{r['len_km']:.3f}", 'imgs': imgs, 'same': same_as})
    if i % 50 == 0:
        print(f'{i}/{len(rows)} roads done', flush=True)

out.sort(key=lambda x: not x['imgs'])  # roads without any photo go to the end (stable, keeps order)
pos = {x['id']: n for n, x in enumerate(out, 1)}
for x in out:
    if x['same']:
        x['name'] += ' · same photos as road ' + ', '.join(str(pos[k]) for k in x['same'])
    del x['same']
page = open('review/index.html', encoding='utf-8').read()
page = re.sub(r'const ROADS=\[.*?\];', lambda m: 'const ROADS=' + json.dumps(out, ensure_ascii=False) + ';',
              page, count=1, flags=re.S)
area = ('inside the Ring Road' if where == 'inside' else 'in the valley outside the Ring Road'
        if where == 'outside' else "that you marked can't tell or left blank, with new photos,")
page = page.replace('The model thought these 97 roads inside the Ring Road probably have a footpath.',
                    f'These {len(out)} {" and ".join(classes)} roads {area} have no footpath tag yet, shortest first.')
page = page.replace('Footpath check: inside the Ring Road', f'Footpath check: {name}')
page = re.sub(r"(const KEY=')([^']*)(')", lambda m: m.group(1) + m.group(2) + '_' + keyname + m.group(3), page, count=1)
page = page.replace('my_footpath_answers.csv', f'my_footpath_answers_{keyname}.csv')
open(f'{name}/index.html', 'w', encoding='utf-8').write(page)
print(f'wrote {name}/index.html: {len(out)} roads, {sum(len(x["imgs"]) for x in out)} photos, '
      f'{no_photo} roads without photos, {fails} photo failures', flush=True)
