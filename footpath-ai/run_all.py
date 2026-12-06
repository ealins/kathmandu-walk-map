"""Keep the footpath batches going with no one watching (started by the Windows task 'FootpathBatches').
Free only: NVIDIA free tier. Order: untagged roads inside the Ring Road the model has not checked yet,
then roads outside the Ring Road (primary, secondary, tertiary). Trunk roads are left out.
After each batch: auto_yes.json and the JOSM file are rebuilt, and status.txt is updated.
Only one copy runs at a time; it stops itself after 20 hours (the next daily start carries on)."""
import json, msvcrt, os, subprocess, sys, time, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import footpath_check_v2 as fc

lock = open('run_all.lock', 'w')
try:
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
except OSError:
    sys.exit('Another run_all.py is already running.')

START = time.time()
LOG = open('run_all.log', 'a', encoding='utf-8')


def log(msg):
    line = f'{datetime.datetime.now():%Y-%m-%d %H:%M} {msg}'
    print(line, flush=True)
    LOG.write(line + '\n'); LOG.flush()


def todo():
    ring = json.load(open('ring_road_polygon.json', encoding='utf-8'))['polygon']
    truth = json.load(open('confirmed_all.json'))
    nv = json.load(open('cache_unknown_v2.json'))
    far = json.load(open('cache_nvidia_far.json')) if os.path.exists('cache_nvidia_far.json') else {}
    order = {'primary': 0, 'secondary': 1, 'tertiary': 2}
    inside, outside = [], []
    for r in json.load(open('roads_any.json', encoding='utf-8')):
        k, cls = str(r['id']), r['hw'].split('_')[0]
        if r['osm'] != 'unk' or cls not in order or k in truth:
            continue
        done = far.get(k, {}).get('answer') not in (None, 'error') or \
            nv.get(k, {}).get('answer') in ('yes', 'no', 'unsure')
        if done:
            continue
        (inside if fc.inside_ring(r['lon'], r['lat'], ring) else outside).append((order[cls], r['len_km'], k))
    return [k for *_, k in sorted(inside)], [k for *_, k in sorted(outside)]


def run_batch(name, ids):
    json.dump({k: 'unk' for k in ids}, open(f'todo_{name}.json', 'w'))
    for attempt in range(1, 40):
        if time.time() - START > 20 * 3600:
            return False
        p = subprocess.run([sys.executable, '-u', 'footpath_check_v2.py', '--ids-from', f'todo_{name}.json',
                            '--far', '60', '--limit', '100000', '--sleep', '20',
                            '--cache', 'cache_nvidia_far.json', '--out', f'results_nvidia_{name}.csv'],
                           capture_output=True, text=True, encoding='utf-8', errors='replace')
        out = p.stdout + p.stderr
        open(f'run_{name}.log', 'w', encoding='utf-8').write(out)
        if 'Results:' in out:
            log(f'{name}: batch finished')
            return True
        wait = 3600 if 'Stopped on HTTP' in out else 300  # NVIDIA limit: wait an hour; internet drop: 5 min
        log(f'{name}: attempt {attempt} stopped ({out.strip().splitlines()[-1][:120] if out.strip() else "no output"}); '
            f'waiting {wait // 60} min')
        time.sleep(wait)
    return False


def rebuild():
    for cmd in (['make_auto_yes.py'], ['make_josm_file.py', 'confirmed_all.json:you', 'auto_yes.json:model'],
                ['make_ai_predictions.py']):
        p = subprocess.run([sys.executable, '-I'] + cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
        log(' '.join(cmd) + ': ' + (p.stdout.strip().splitlines() or ['(no output)'])[0][:150])
    inside, outside = todo()
    truth = json.load(open('confirmed_all.json')); auto = json.load(open('auto_yes.json'))
    open('status.txt', 'w', encoding='utf-8').write(
        f'Updated {datetime.datetime.now():%Y-%m-%d %H:%M}\n'
        f'Checked by you (yes/no): {len(truth)}\n'
        f'Tagged yes by the model (yes on all 3 photos): {len(auto)}\n'
        f'Waiting for the model: {len(inside)} inside the Ring Road, {len(outside)} outside\n')


log('run_all started')
tried = set()  # roads already sent this run; a road whose reply stays empty is not retried forever
while time.time() - START < 20 * 3600:
    inside, outside = [[k for k in x if k not in tried] for x in todo()]
    if not inside and not outside:
        log('nothing left for the model to check')
        break
    name, ids = ('inside', inside) if inside else ('outside', outside[:150])
    tried.update(ids)
    log(f'{name}: {len(ids)} roads in this batch ({len(inside)} inside, {len(outside)} outside left)')
    ok = run_batch(name, ids)
    rebuild()
    if not ok:
        break
log('run_all stopped')
