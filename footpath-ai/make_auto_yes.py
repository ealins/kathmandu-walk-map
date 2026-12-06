"""Write auto_yes.json: untagged roads, inside and outside the Ring Road (not trunk, not already answered by you)
where the NVIDIA model said 'yes' on all 3 photos. On your 403 answers that rule was right 92% of the time.
The model's 'no' answers are NOT used (too often wrong)."""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import footpath_check_v2 as f
truth = json.load(open('confirmed_all.json'))
ring = json.load(open('ring_road_polygon.json'))['polygon']
caches = [json.load(open(c)) for c in ('cache_unknown_v2.json', 'cache_nvidia_far.json') if os.path.exists(c)]
out = {}
for r in json.load(open('roads_any.json', encoding='utf-8')):
    k = str(r['id'])
    if r['osm'] != 'unk' or k in truth or r['hw'].split('_')[0] == 'trunk':
        continue
    for c in caches:
        votes = [x.split(':')[0] for x in (c.get(k) or {}).get('photo_answers', [])]
        if len(votes) == 3 and votes.count('yes') == 3:
            out[k] = 'yes'
json.dump(out, open('auto_yes.json', 'w'), indent=1)
print(len(out), 'roads where the model said yes on all 3 photos')
