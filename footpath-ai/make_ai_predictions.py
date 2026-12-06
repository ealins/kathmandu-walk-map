"""Write ai_predictions.csv: one row per untagged main road with the AI (NVIDIA) answer next to yours."""
import csv, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import footpath_check_v2 as f
ring = json.load(open('ring_road_polygon.json'))['polygon']
nv = json.load(open('cache_unknown_v2.json'))
far = json.load(open('cache_nvidia_far.json')) if os.path.exists('cache_nvidia_far.json') else {}
you = json.load(open('confirmed_all.json')); auto = json.load(open('auto_yes.json'))
with open('ai_predictions.csv', 'w', newline='', encoding='utf-8-sig') as fh:
    w = csv.writer(fh)
    w.writerow(['osm_way', 'name', 'road_class', 'area', 'ai_answer', 'ai_photo_votes', 'your_answer', 'in_josm_file_as', 'osm_link'])
    for r in sorted(json.load(open('roads_any.json', encoding='utf-8')), key=lambda r: r['id']):
        if r['osm'] != 'unk':
            continue
        k = str(r['id'])
        c = far.get(k) if far.get(k) and far[k]['answer'] != 'error' else nv.get(k)
        ai = c['answer'] if c else 'not checked yet'
        votes = ' '.join(x.split(':')[0] for x in (c or {}).get('photo_answers', []))
        used = f"sidewalk={you[k]} (your answer)" if k in you else ('sidewalk=yes (AI, yes on all 3 photos)' if k in auto else '')
        w.writerow([k, r['name'], r['hw'], 'inside Ring Road' if f.inside_ring(r['lon'], r['lat'], ring) else 'outside',
                    ai.replace('no_good_photo', 'no usable photo'), votes, you.get(k, ''), used,
                    f'https://www.openstreetmap.org/way/{k}'])
print('wrote ai_predictions.csv')
