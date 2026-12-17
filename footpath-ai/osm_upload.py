"""Upload footpath_edits_for_josm.osm to OpenStreetMap as ONE changeset, under your own account.

Login: OAuth 2 (PKCE) in your browser. Your password never reaches this script.
Needs OSM_CLIENT_ID in keys.txt: register an app at openstreetmap.org -> My Settings ->
OAuth 2 applications, with redirect URI http://127.0.0.1:8899/callback,
"Confidential application" UNticked, permission "Modify the map" only.

  python osm_upload.py --dry-run     build and check the change, upload nothing
  python osm_upload.py --login       open the browser login once, save the token
  python osm_upload.py --upload      upload (asks you to type YES first)
"""
import argparse, base64, hashlib, http.server, json, os, secrets, sys, threading, urllib.error, \
    urllib.parse, urllib.request, webbrowser
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
import footpath_check_v2 as fc

OSM = 'https://www.openstreetmap.org'
API = 'https://api.openstreetmap.org/api/0.6'
REDIRECT = 'http://127.0.0.1:8899/callback'
TOKEN_FILE = 'osm_token.json'  # stays on this PC; never commit
COMMENT = ('Add sidewalk tags to main roads in Kathmandu Valley, reviewed by hand on street-level photos '
           '(Mapillary); also corrects 17 AI-assisted sidewalk=yes tags from changeset 193124521 to no')
SOURCE = 'mapillary'


def build_change(cs_id):
    root = ET.parse('footpath_edits_for_josm.osm').getroot()
    ways = [w for w in root.findall('way') if w.get('action') == 'modify']
    ch = ET.Element('osmChange', version='0.6', generator='footpath osm_upload.py')
    mod = ET.SubElement(ch, 'modify')
    for w in ways:
        nw = ET.SubElement(mod, 'way', id=w.get('id'), version=w.get('version'), changeset=str(cs_id))
        for nd in w.findall('nd'):
            ET.SubElement(nw, 'nd', ref=nd.get('ref'))
        for t in w.findall('tag'):
            ET.SubElement(nw, 'tag', k=t.get('k'), v=t.get('v'))
    return ch, ways


def login(client_id):
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    state = secrets.token_urlsafe(16)
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200); self.send_header('Content-Type', 'text/plain; charset=utf-8'); self.end_headers()
            self.wfile.write('Logged in. You can close this tab and go back to the script.'.encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(('127.0.0.1', 8899), H)
    t = threading.Thread(target=srv.handle_request, daemon=True); t.start()
    url = OSM + '/oauth2/authorize?' + urllib.parse.urlencode({
        'response_type': 'code', 'client_id': client_id, 'redirect_uri': REDIRECT, 'scope': 'write_api',
        'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256'})
    print('Opening the OpenStreetMap login page. Log in and click Authorize.\nIf it does not open, visit:\n' + url)
    webbrowser.open(url)
    t.join(timeout=600)
    srv.server_close()
    if got.get('state') != state or 'code' not in got:
        sys.exit('Login did not complete: ' + json.dumps({k: v for k, v in got.items() if k != 'code'}))
    data = urllib.parse.urlencode({'grant_type': 'authorization_code', 'code': got['code'], 'redirect_uri': REDIRECT,
                                   'client_id': client_id, 'code_verifier': verifier}).encode()
    tok = json.load(urllib.request.urlopen(urllib.request.Request(OSM + '/oauth2/token', data=data), timeout=60))
    json.dump({'access_token': tok['access_token']}, open(TOKEN_FILE, 'w'))
    print('Login saved on this PC (osm_token.json).')


def api(method, path, token, body=None, ctype='text/xml'):
    req = urllib.request.Request(API + path, data=body, method=method,
                                 headers={'Authorization': 'Bearer ' + token, 'Content-Type': ctype})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors='replace')[:400]
        sys.exit(f'OSM API {method} {path} refused: HTTP {e.code} {body} | Retry-After={e.headers.get("Retry-After")}')


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--dry-run', action='store_true'); g.add_argument('--login', action='store_true')
    g.add_argument('--upload', action='store_true'); g.add_argument('--whoami', action='store_true')
    a = ap.parse_args()
    if a.dry_run:
        ch, ways = build_change(0)
        tags = {}
        for w in ways:
            v = next(t.get('v') for t in w.findall('tag') if t.get('k') == 'sidewalk')
            tags[v] = tags.get(v, 0) + 1
        print(f'{len(ways)} ways would be modified: ' + ', '.join(f'sidewalk={k}: {n}' for k, n in tags.items()))
        print('Comment:', COMMENT); print('Source:', SOURCE); return
    fc.load_keys()
    if a.login:
        cid = os.environ.get('OSM_CLIENT_ID')
        if not cid:
            sys.exit('OSM_CLIENT_ID missing in keys.txt.')
        login(cid); return
    if not os.path.exists(TOKEN_FILE):
        sys.exit('Not logged in yet: run  python osm_upload.py --login')
    token = json.load(open(TOKEN_FILE))['access_token']
    ch, ways = build_change(0)
    print(f"Ways to modify: {len(ways)}\nComment: {COMMENT}")
    if a.whoami:
        return
    if input('Type YES to upload this as one changeset: ').strip() != 'YES':
        sys.exit('Not uploaded.')
    cs = ET.Element('osm'); c = ET.SubElement(cs, 'changeset')
    for k, v in (('comment', COMMENT), ('source', SOURCE), ('created_by', 'footpath osm_upload.py'),
                 ('hashtags', '#Kathmandu;#footpaths')):
        ET.SubElement(c, 'tag', k=k, v=v)
    cs_id = api('PUT', '/changeset/create', token, ET.tostring(cs)).strip()
    print('Changeset', cs_id, 'opened.', flush=True)
    ch, _ = build_change(cs_id)
    try:
        api('POST', f'/changeset/{cs_id}/upload', token, ET.tostring(ch))
        print('Uploaded.')
    except urllib.error.HTTPError as e:
        print('Upload refused:', e.code, e.read().decode(errors='replace')[:300])
        print('Nothing in this changeset was applied (uploads are all-or-nothing). '
              'If it is a version conflict, rebuild with make_josm_file.py and try again.')
    finally:
        api('PUT', f'/changeset/{cs_id}/close', token)
        print(f'Changeset closed: {OSM}/changeset/{cs_id}')


if __name__ == '__main__':
    main()
