"""F8: agent-runner's adapter. Serves agent-runner's run page over HTTP through the adapter's answers, on the busy
example run; remakes the example from agent-runner's demo project. Skips with a print when no checkout is here."""
import http.client
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import server  # noqa: E402
from lab.adapter import Request, load  # noqa: E402
from lab.sleep import Live  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


# what holds without a checkout
for p in sorted((ROOT / 'lab').rglob('*.py')):
    text = p.read_text(encoding='utf-8')
    check('agent_runner' not in text and 'agent-runner' not in text, f'lab/{p.name} names nothing of agent-runner')

adapter = load(ROOT / 'adapters' / 'agent_runner')
check(adapter.name == 'agent-runner', 'adapters/agent_runner loads as an Adapter named agent-runner')
busy = adapter.example()
check(len(busy['needs']) == 17 and len(busy['sessions']) == 41 and busy['slots'] == 3,
      'its example is the busy run: 17 Needs you, 38 chats and 3 slots')

with tempfile.TemporaryDirectory() as tmp:
    gone = type(adapter)(checkout=Path(tmp) / 'nowhere')
    check(not gone.found() and gone.watch() == [], 'a missing checkout is found missing, with nothing to watch')

checkout = Path(os.environ.get('AGENT_RUNNER_CHECKOUT') or Path.home() / 'repos' / 'agent-runner')
if not (checkout / 'agent_runner' / 'web_page.html').is_file():
    print(f'skip: no agent-runner checkout at {checkout}, so its run page is not served')
    sys.exit(1 if FAILED else 0)

adapter = type(adapter)(checkout=checkout)
check(adapter.found(), f'the checkout at {checkout} holds the run page')
watched = adapter.watch()
check(adapter.frame in watched and any(p.suffix == '.js' for p in watched),
      'the watched files are the page parts and web_page.html')


class Handler(BaseHTTPRequestHandler):
    """The smallest server that asks the adapter, as the lab's will: every request is answered by it, or 404."""

    def log_message(self, *a):
        pass

    def ask(self, method):
        url = urlsplit(self.path)
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        got = adapter.answer(Request(method, url.path, parse_qs(url.query), body))
        status, ctype, data = (got.status, got.type, got.body) if got else (404, 'text/plain', b'no answer')
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.ask('GET')

    def do_POST(self):
        self.ask('POST')


srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{srv.server_address[1]}'


def get(path, data=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, data=data), timeout=30) as r:
            return r.status, r.headers.get('Content-Type', ''), r.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get('Content-Type', ''), e.read().decode('utf-8')


try:
    status, ctype, page = get('/?t=lab')
    check(status == 200 and ctype.startswith('text/html'), 'GET / serves the run page as HTML')
    check('/*PAGE_PARTS:' not in page and '/*PAGE_PRINT*/' not in page and '/*UI_THEMES*/' not in page,
          'the page has its parts and print in, as a run serves it')
    last = sorted((checkout / 'agent_runner' / 'page').glob('*.js'))[-1].read_text(encoding='utf-8')
    check(last.strip()[:200] in page, 'the page holds the checkout\'s own page files')
    print_ = adapter.page_print()
    check(f"PAGE_PRINT='{print_}'" in page, 'the page carries its print')

    status, _, text = get('/snapshot?t=lab')
    snap = json.loads(text)
    check(status == 200 and len(snap['needs']) == 17, '/snapshot is the busy example run')
    check(snap['page'] == print_ and snap['boot'] == adapter.boot and snap['restart_needed'] == '',
          '/snapshot is stamped with the page print and boot, so the page does not ask for a restart')

    live = adapter.answer(Request('GET', '/events', {}, b''))
    check(isinstance(live, Live) and live.type.startswith('text/event-stream'), '/events is a live stream the lab holds')
    text = live.text()
    check(text.startswith('data: {') and json.loads(text[6:])['page'] == print_ and 'retry:' not in text,
          'its event is the stamped snapshot, with no retry of its own')
    quiet = adapter.answer(Request('GET', '/p/quiet/events', {}, b''))
    check(isinstance(quiet, Live) and json.loads(quiet.text()[6:]) == json.loads(get('/p/quiet/snapshot?t=lab')[2]),
          'a project\'s /events streams that project\'s snapshot')
    status, _, text = get('/goals?t=lab')
    check(status == 200 and json.loads(text) == {'ok': True, 'code': 0, 'out': '', 'argv': [], 'goals': []},
          '/goals gives the example\'s goals (none)')
    status, _, _ = get('/act?t=lab', data=b'{"name": "drop", "args": {"tid": "F1"}}')
    check(status == 404, 'POST /act runs nothing: no answer')
    check(':root[data-ui=' in adapter.themes_css() and adapter.themes_css() in page,
          'the UI themes are read from the checkout and put in the page')
    status, _, _ = get('/plan-search?t=lab&q=greet')
    check(status == 404, 'a request the adapter has no answer for is not answered')
finally:
    srv.shutdown()
    srv.server_close()

# in the lab: /events is held open, and a fake phone lock cuts it on the server, as a run's real /events is cut
lab_srv = server.serve(adapter, port=0)
try:
    conn = http.client.HTTPConnection('127.0.0.1', lab_srv.server_address[1], timeout=20)
    conn.request('GET', f'/events?t={server.TOKEN}', headers={'Accept': 'text/event-stream'})
    resp = conn.getresponse()
    first = resp.readline()
    check(resp.status == 200 and first.startswith(b'data: {') and json.loads(first[6:])['boot'] == adapter.boot,
          'the lab holds /events open and sends the snapshot')
    ended = threading.Event()

    def read_to_end():
        try:
            while resp.readline():
                pass
        except OSError:
            pass
        ended.set()

    threading.Thread(target=read_to_end, daemon=True).start()
    check(not ended.wait(1.5), 'the stream stays open while the page is awake')
    lab_srv.lab.sleep.start(300, 'lock', real=30)
    check(ended.wait(10), 'a fake phone lock cuts /events on the server')
    lab_srv.lab.sleep.wake()
    conn.close()
finally:
    lab_srv.stopped.set()
    lab_srv.shutdown()
    lab_srv.server_close()

# the make-example step, from the checkout's demo project
if (checkout / 'agent_runner' / 'demo.py').is_file():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'busy.json'
        try:
            adapter.make_example(out)
            made = json.loads(out.read_text(encoding='utf-8'))
            check(len(made['needs']) == 17 and made['slots'] == 3 and len(made['sessions']) == 41,
                  'make_example writes a busy run: 17 Needs you, 38 chats and 3 slots')
        except Exception as e:  # noqa: BLE001
            check(False, f'make_example writes a busy run ({e})')
else:
    print('skip: the checkout has no demo project, so make_example is not run')

sys.exit(1 if FAILED else 0)
