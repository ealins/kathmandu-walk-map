"""Build footpaths.json for the Kathmandu Valley Walks app.
Every main road (trunk/primary/secondary/tertiary and links) in the app's area, with its footpath status:
  1 = has footpath (OSM sidewalk tag, your confirmed answer, or the model's yes on all 3 photos)
  2 = no footpath (OSM tag or your confirmed answer; the model's 'no' is never used)
  3 = unknown
Coordinates use the app's own projection (meta.json: metres from lon0/lat0), rounded to 1 m.
Format: {"w": [[status, x0, y0, x1, y1, ...], ...], "src": {...counts...}}"""
import json, os, sys, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import footpath_check_v2 as fc

META = {"lon0": 85.36, "lat0": 27.689999999999998, "kx": 98571.04833628933, "ky": 110574.0,
        "bbox": [85.2, 27.58, 85.52, 27.8]}
b = META['bbox']
q = ('[out:json][timeout:180];way["highway"~"^(trunk|primary|secondary|tertiary)(_link)?$"]'
     f'({b[1]},{b[0]},{b[3]},{b[2]});out tags geom;')
j = None
for url in fc.OVERPASS:
    try:
        j = fc.fetch_json(url, data=urllib.parse.urlencode({'data': q}).encode(), timeout=200,
                          headers={'User-Agent': 'kathmandu-walk-map-footpath-check/1.0',
                                   'Content-Type': 'application/x-www-form-urlencoded'})
        if j.get('elements'):
            break
    except Exception as e:
        print('Overpass failed, trying next:', url, e, file=sys.stderr)
if not j or not j.get('elements'):
    sys.exit('No Overpass server answered.')

you = json.load(open('confirmed_all.json'))
auto = json.load(open('auto_yes.json')) if os.path.exists('auto_yes.json') else {}
out, src = [], {}
for w in j['elements']:
    g = w.get('geometry')
    if not g:
        continue
    k = str(w['id'])
    s = fc.status(w.get('tags', {}))
    if s == 'yes':
        code, why = 1, 'osm yes'
    elif s == 'no':
        code, why = 2, 'osm no'
    elif you.get(k) == 'yes':
        code, why = 1, 'you yes'
    elif you.get(k) == 'no':
        code, why = 2, 'you no'
    elif k in auto:
        code, why = 1, 'model yes'
    else:
        code, why = 3, 'unknown'
    src[why] = src.get(why, 0) + 1
    row = [code]
    for p in g:
        row += [round((p['lon'] - META['lon0']) * META['kx']), round((p['lat'] - META['lat0']) * META['ky'])]
    out.append(row)
json.dump({'w': out, 'src': src}, open('footpaths.json', 'w'), separators=(',', ':'))
print(len(out), 'main roads;', src, f"{os.path.getsize('footpaths.json') / 1024:.0f} KB")
