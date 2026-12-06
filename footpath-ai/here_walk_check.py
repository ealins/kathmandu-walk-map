"""Walking baseline for the 15-minute map, using HERE Routing v8 (pedestrian).

For each test point (a grid inside the Ring Road, every --grid metres) it asks HERE for walking routes
to a point --reach metres away to the north, east, south and west, and back again (8 routes per point).
HERE's walking time uses a fixed speed (default 1 m/s; we pass --speed, default 1.33 m/s = 4.8 km/h),
so the useful measurement is the DETOUR: real walking distance / straight-line distance.

Outputs:
  here_walk_routes.csv   one row per route: point, direction, out/back, straight m, route m, minutes, detour
  here_walk_points.csv   one row per point: median detour, and how far you really get in 15 minutes
  here_walk_summary.txt  the baseline: median detour, effective straight-line speed, suggested standard
Needs HERE_API_KEY in keys.txt. Cached in here_cache.json, so re-runs don't pay twice.
  python here_walk_check.py --dry-run      count requests only, no calls
  python here_walk_check.py --max-requests 400
"""
import argparse, csv, json, math, os, statistics, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import footpath_check_v2 as fc

ap = argparse.ArgumentParser()
ap.add_argument('--grid', type=float, default=1000, help='spacing of test points in metres')
ap.add_argument('--reach', type=float, default=1200, help='straight-line distance to each target (15 min at 4.8 km/h)')
ap.add_argument('--speed', type=float, default=1.33, help='walking speed passed to HERE, m/s (0.5-2)')
ap.add_argument('--max-requests', type=int, default=1000)
ap.add_argument('--dry-run', action='store_true')
a = ap.parse_args()

ring = json.load(open('ring_road_polygon.json', encoding='utf-8'))['polygon']
lons, lats = [p[0] for p in ring], [p[1] for p in ring]
lat0 = sum(lats) / len(lats)
mlat, mlon = 110574, 111320 * math.cos(math.radians(lat0))
pts = []
lat = min(lats)
while lat <= max(lats):
    lon = min(lons)
    while lon <= max(lons):
        if fc.inside_ring(lon, lat, ring):
            pts.append((round(lat, 6), round(lon, 6)))
        lon += a.grid / mlon
    lat += a.grid / mlat
DIRS = {'N': (1, 0), 'E': (0, 1), 'S': (-1, 0), 'W': (0, -1)}
jobs = []
for i, (la, lo) in enumerate(pts, 1):
    for d, (dy, dx) in DIRS.items():
        tgt = (round(la + dy * a.reach / mlat, 6), round(lo + dx * a.reach / mlon, 6))
        jobs.append((i, la, lo, d, 'out', (la, lo), tgt))
        jobs.append((i, la, lo, d, 'back', tgt, (la, lo)))
print(f'{len(pts)} test points, {len(jobs)} routes needed (grid {a.grid:.0f} m, reach {a.reach:.0f} m)')
if a.dry_run:
    sys.exit()

fc.load_keys()
key = os.environ.get('HERE_API_KEY')
if not key:
    sys.exit('HERE_API_KEY missing. Put it in keys.txt next to this script.')
cache = json.load(open('here_cache.json')) if os.path.exists('here_cache.json') else {}
calls = 0
rows = []
for i, la, lo, d, way, o, t in jobs:
    ck = f'{o[0]},{o[1]}>{t[0]},{t[1]}@{a.speed}'
    if ck not in cache:
        if calls >= a.max_requests:
            print(f'Reached --max-requests {a.max_requests}; re-run to continue.')
            break
        q = urllib.parse.urlencode({'transportMode': 'pedestrian', 'origin': f'{o[0]},{o[1]}',
                                    'destination': f'{t[0]},{t[1]}', 'return': 'summary',
                                    'pedestrian[speed]': a.speed, 'apiKey': key})
        try:
            j = json.load(urllib.request.urlopen('https://router.hereapi.com/v8/routes?' + q, timeout=60))
            s = j['routes'][0]['sections']
            cache[ck] = {'length': sum(x['summary']['length'] for x in s),
                         'duration': sum(x['summary']['duration'] for x in s)}
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors='replace')[:200]
            if e.code in (401, 403, 429):
                json.dump(cache, open('here_cache.json', 'w'))
                sys.exit(f'Stopped: HTTP {e.code} {body}')
            cache[ck] = {'error': f'HTTP {e.code}'}
        except (IndexError, KeyError):
            cache[ck] = {'error': 'no route'}
        calls += 1
        if calls % 20 == 0:
            json.dump(cache, open('here_cache.json', 'w'))
        time.sleep(0.25)
    c = cache[ck]
    if 'length' in c:
        straight = math.hypot((t[0] - o[0]) * mlat, (t[1] - o[1]) * mlon)
        rows.append({'point': i, 'lat': la, 'lon': lo, 'direction': d, 'way': way, 'straight_m': round(straight),
                     'route_m': c['length'], 'minutes': round(c['duration'] / 60, 1),
                     'detour': round(c['length'] / straight, 2)})
json.dump(cache, open('here_cache.json', 'w'))

with open('here_walk_routes.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ['point'])
    w.writeheader(); w.writerows(rows)
byp = {}
for r in rows:
    byp.setdefault(r['point'], []).append(r)
with open('here_walk_points.csv', 'w', newline='', encoding='utf-8') as f:
    w = csv.writer(f)
    w.writerow(['point', 'lat', 'lon', 'routes', 'median_detour', 'real_reach_15min_m', 'worst_direction'])
    for p, rs in byp.items():
        md = statistics.median(r['detour'] for r in rs)
        worst = max(rs, key=lambda r: r['detour'])
        w.writerow([p, rs[0]['lat'], rs[0]['lon'], len(rs), round(md, 2),
                    round(a.speed * 900 / md), f"{worst['direction']} {worst['way']} x{worst['detour']}"])
if rows:
    det = sorted(r['detour'] for r in rows)
    q = lambda p: det[min(len(det) - 1, int(p * len(det)))]
    md = statistics.median(det)
    asym = [abs(x['detour'] - y['detour']) for x in rows for y in rows
            if x['point'] == y['point'] and x['direction'] == y['direction'] and x['way'] == 'out' and y['way'] == 'back']
    txt = (f'Routes measured: {len(rows)} at {len(byp)} points inside the Ring Road (HERE pedestrian, speed {a.speed} m/s)\n'
           f'Detour (walking distance / straight line): median {md:.2f}, 25% {q(.25):.2f}, 75% {q(.75):.2f}, worst 10% above {q(.9):.2f}\n'
           f'Out vs back difference: median {statistics.median(asym) if asym else 0:.2f}\n'
           f'Effective straight-line speed at {a.speed * 3.6:.1f} km/h walking: {a.speed * 3.6 / md:.1f} km/h\n'
           f'15 minutes really reaches (straight line): median {a.speed * 900 / md:.0f} m, '
           f'25% of places only {a.speed * 900 / q(.75):.0f} m\n'
           f'Suggested baseline for the 15-minute map: walk {a.speed * 3.6:.1f} km/h along streets, '
           f'or a straight-line radius of {a.speed * 900 / md:.0f} m where no routing is used.\n')
    open('here_walk_summary.txt', 'w', encoding='utf-8').write(txt)
    print(txt)
print(f'HERE requests made this run: {calls}')
