"""walk_grid.geojson for the app: 500 m squares around each HERE grid point inside the Ring Road.
Properties: f = footpath share of known main roads within 15-min reach (-1 if none known),
r = real 15-minute reach in metres (straight line), d = median detour."""
import csv, json, math
cells = []
for p in csv.DictReader(open('walk_grid.csv', encoding='utf-8')):
    la, lo = float(p['lat']), float(p['lon'])
    dla, dlo = 250 / 110574, 250 / (111320 * math.cos(math.radians(la)))
    ring = [[round(lo - dlo, 6), round(la - dla, 6)], [round(lo + dlo, 6), round(la - dla, 6)],
            [round(lo + dlo, 6), round(la + dla, 6)], [round(lo - dlo, 6), round(la + dla, 6)]]
    ring.append(ring[0])
    f = p['footpath_share_of_known']
    cells.append({'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': [ring]},
                  'properties': {'f': float(f) if f else -1, 'r': round(float(p['real_reach_15min_m'])),
                                 'd': float(p['median_detour'])}})
json.dump({'type': 'FeatureCollection', 'features': cells}, open('walk_grid.geojson', 'w'), separators=(',', ':'))
print(len(cells), 'cells')
