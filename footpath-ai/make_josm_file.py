"""Make a JOSM file that adds sidewalk tags from your confirmed answers.
Reads confirmed_all.json ({way_id: "yes"/"no"}), downloads each way's CURRENT version and its nodes
from the OSM API (read-only, no login), and writes footpath_edits_for_josm.osm with action="modify"
on each way that still has no sidewalk tag. Ways already tagged by someone else are skipped.
Open the file in JOSM, review, then upload yourself. This script never uploads anything."""
import csv, json, sys, time, urllib.request
import xml.etree.ElementTree as ET

# Arguments: answer files with a label, e.g. confirmed_all.json:you auto_yes.json:model
SRCS = [a.split(':') for a in sys.argv[1:]] or [['confirmed_all.json', 'you']]
OUT = 'footpath_edits_for_josm.osm'
TAG = {'yes': 'yes', 'no': 'no'}  # sidewalk=yes / sidewalk=no, as agreed
OUR_CHANGESETS = {'193124521', '193261638'}
SIDEWALK_KEYS = ('sidewalk', 'sidewalk:both', 'sidewalk:left', 'sidewalk:right')
UA = {'User-Agent': 'kathmandu-walk-map-footpath-check/1.0'}

answers, origin = {}, {}
for fn, label in SRCS:
    for k, v in json.load(open(fn, encoding='utf-8')).items():
        if k not in answers:  # earlier files win (your own answers before the model's)
            answers[k], origin[k] = v, label


def get(url):
    for attempt in range(4):
        try:
            return ET.fromstring(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120).read())
        except Exception as e:
            print('retrying', url[:80], e, file=sys.stderr)
            time.sleep(10 * (attempt + 1))
    raise SystemExit('OSM API did not answer: ' + url[:100])


ids = sorted(answers, key=int)
ways, node_ids = {}, set()
for i in range(0, len(ids), 100):
    root = get('https://api.openstreetmap.org/api/0.6/ways?ways=' + ','.join(ids[i:i + 100]))
    for w in root.findall('way'):
        ways[w.get('id')] = w
        node_ids |= {nd.get('ref') for nd in w.findall('nd')}
    time.sleep(1)
nodes = {}
nl = sorted(node_ids, key=int)
for i in range(0, len(nl), 400):
    root = get('https://api.openstreetmap.org/api/0.6/nodes?nodes=' + ','.join(nl[i:i + 400]))
    for n in root.findall('node'):
        nodes[n.get('id')] = n
    time.sleep(1)

osm = ET.Element('osm', version='0.6', generator='footpath_check make_josm_file')
log, changed, skipped = [], 0, 0
for wid in ids:
    w = ways.get(wid)
    if w is None:
        log.append([wid, origin[wid], answers[wid], 'skipped: way deleted or not found'])
        skipped += 1
        continue
    tags = {t.get('k'): t.get('v') for t in w.findall('tag')}
    have = {k: tags[k] for k in SIDEWALK_KEYS if k in tags}
    # Our own earlier upload (changeset 193124521) put a model 'yes' here and you now say otherwise: correct it.
    if (have and w.get('changeset') in OUR_CHANGESETS and origin[wid] == 'you'
            and set(have) == {'sidewalk'} and have['sidewalk'] != TAG[answers[wid]]):
        for t in w.findall('tag'):
            if t.get('k') == 'sidewalk':
                t.set('v', TAG[answers[wid]])
        w.set('action', 'modify')
        for attr in ('timestamp', 'changeset', 'user', 'uid'):
            w.attrib.pop(attr, None)
        osm.append(w)
        log.append([wid, origin[wid], answers[wid], f'corrected sidewalk={have["sidewalk"]} -> {TAG[answers[wid]]} (way version {w.get("version")})'])
        changed += 1
        continue
    if have:
        log.append([wid, origin[wid], answers[wid], 'skipped: already tagged ' + ' '.join(f'{k}={v}' for k, v in have.items())])
        skipped += 1
        continue
    w.set('action', 'modify')
    ET.SubElement(w, 'tag', k='sidewalk', v=TAG[answers[wid]])
    for attr in ('timestamp', 'changeset', 'user', 'uid'):
        w.attrib.pop(attr, None)
    osm.append(w)
    log.append([wid, origin[wid], answers[wid], f'sidewalk={TAG[answers[wid]]} (way version {w.get("version")})'])
    changed += 1
# nodes go first in the file, unchanged
need = {nd.get('ref') for w in osm.findall('way') for nd in w.findall('nd')}
for nid in sorted(need, key=int, reverse=True):
    n = nodes[nid]
    for attr in ('timestamp', 'changeset', 'user', 'uid'):
        n.attrib.pop(attr, None)
    osm.insert(0, n)

ET.ElementTree(osm).write(OUT, encoding='utf-8', xml_declaration=True)
with open('footpath_edits_list.csv', 'w', newline='', encoding='utf-8') as f:
    wr = csv.writer(f)
    wr.writerow(['osm_way', 'answer_from', 'answer', 'what_happens'])
    wr.writerows(log)
print(f'{OUT}: {changed} ways get a sidewalk tag, {skipped} skipped (see footpath_edits_list.csv)')
import collections
print(collections.Counter((r[1], r[2]) for r in log if not r[3].startswith('skipped')))
