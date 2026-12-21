"""F4: a fake sleep. A 5-minute lock cuts the page's live connection, refuses a new one until the wake, and on return
the page reconnects and gets the current state; a left tab keeps it. In chromium (skipped without it) the page sees
hidden, pagehide, freeze, then resume, pageshow, visible, its clock jumped 5 minutes, and it reconnects by itself."""
import http.client
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import server, sleep  # noqa: E402
from lab.adapter import Adapter, Answer  # noqa: E402

FAILED = []
T = server.TOKEN


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def call(url, data=None, method=None, cookie=None, dest=None):
    """(status, body text, headers) of a request."""
    req = urllib.request.Request(url, data=data, method=method)
    if cookie:
        req.add_header('Cookie', cookie)
    if dest:
        req.add_header('Sec-Fetch-Dest', dest)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode('utf-8'), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8'), e.headers


def wait_for(ok, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ok():
            return True
        time.sleep(0.05)
    return ok()


class Stream:
    """A live stream read in a thread: its events' data, and whether it has ended."""

    def __init__(self, port):
        self.conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        self.conn.request('GET', f'/events?t={T}', headers={'Accept': 'text/event-stream'})  # as an EventSource asks
        self.resp = self.conn.getresponse()
        self.status = self.resp.status
        self.data = []
        self.ended = threading.Event()
        if self.status == 200:
            threading.Thread(target=self._read, daemon=True).start()
        else:
            self.resp.read()
            self.ended.set()

    def _read(self):
        try:
            for line in self.resp:
                if line.startswith(b'data: '):
                    self.data.append(json.loads(line[6:]))
        except OSError:
            pass
        self.ended.set()

    def close(self):
        self.conn.close()


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>sleepy</title></head><body>
<p id="v">none</p><script>
const start=Date.now(), seen=[];let ticks=0,k=0;setInterval(()=>ticks++,100);
const say=()=>navigator.sendBeacon('/seen',JSON.stringify({v:document.getElementById('v').textContent,
  seen,hidden:document.hidden,clock:Date.now()-start,ticks,k:++k}));  // k: beacons can land out of order
document.addEventListener('visibilitychange',()=>{seen.push('visibility:'+document.visibilityState);say()});
addEventListener('pagehide',e=>{seen.push('pagehide:'+e.persisted);say()});
addEventListener('pageshow',e=>{if(e.persisted){seen.push('pageshow:'+e.persisted);say()}});
document.addEventListener('freeze',()=>{seen.push('freeze');say()});
document.addEventListener('resume',()=>{seen.push('resume');say()});
function connect(){const es=new EventSource('/events');
  es.onopen=()=>{seen.push('open');say()};
  es.onmessage=e=>{document.getElementById('v').textContent=JSON.parse(e.data).v;say()};
  es.onerror=()=>{seen.push('error:'+es.readyState);say()}}  // no reconnect of its own: the browser retries
connect();
</script></body></html>"""


def make_adapter():
    world = {'v': 1, 'seen': [], 'events': 0}

    def events(adapter, request):
        world['events'] += 1
        return sleep.Live(lambda: {'v': world['v']}, every=0.1)

    def seen(adapter, request):
        world['seen'].append(request.json())
        return {'ok': True}

    tmp = tempfile.mkdtemp()
    (Path(tmp) / 'page').mkdir()  # empty: the page is the adapter's answer; the browser profile stays out of it
    adapter = Adapter(name='sleepy', page_dir=Path(tmp) / 'page', answers={
        '/': lambda a, r: Answer.of_text(PAGE, type='text/html; charset=utf-8'),
        '/events': events, ('POST', '/seen'): seen})
    return adapter, world, tmp


# without a browser: the lab's side of the sleep
adapter, world, tmp = make_adapter()
srv = server.serve(adapter, port=0)
port = srv.server_address[1]
base = f'http://127.0.0.1:{port}'
lab = srv.lab
try:
    s = json.loads(call(f'{base}/lab/sleep?t={T}')[1])
    check(s['asleep'] is False and s['n'] == 0, 'the lab starts awake')

    live = Stream(port)
    check(live.status == 200 and wait_for(lambda: live.data[-1:] == [{'v': 1}], 5), 'the live stream sends the state')
    world['v'] = 2
    check(wait_for(lambda: live.data[-1:] == [{'v': 2}], 5), 'and sends it again when it changes')
    check(lab.sleep.state()['live'] == 1, 'the lab holds one live stream')

    status, body, _ = call(f'{base}/lab/sleep?t={T}', data=json.dumps({'seconds': 300, 'kind': 'lock', 'real': 60}).encode(),
                           method='POST')
    s = json.loads(body)
    check(status == 200 and s['asleep'] and s['kind'] == 'lock' and s['seconds'] == 300, 'a fake 5-minute lock starts')
    check(live.ended.wait(5), 'the lock cuts the live stream')
    check(wait_for(lambda: lab.sleep.state()['live'] == 0, 5), 'and the lab holds none')
    retry, asked = [], world['events']  # the browser's own retry while the network is down
    threading.Thread(target=lambda: retry.append(Stream(port)), daemon=True).start()
    time.sleep(1)
    check(not retry and world['events'] == asked,
          f"a retry of the live stream while locked is held, unanswered ({world['events'] - asked} asked)")
    world['v'] = 3  # the world goes on while the phone sleeps
    check(call(f'{base}/?t={T}')[0] == 200, 'the rest of the page is still answered (a frozen page asks nothing)')

    s = json.loads(call(f'{base}/lab/wake?t={T}', data=b'{}', method='POST')[1])
    check(s['asleep'] is False, 'wake ends the sleep')
    check(wait_for(lambda: retry and retry[0].status == 200 and retry[0].data[:1] == [{'v': 3}], 5),
          'on return the page reconnects and gets the current state (v 3, set while it slept)')
    back = retry[0] if retry else Stream(port)
    live.close()

    status, body, _ = call(f'{base}/lab/sleep?t={T}', data=json.dumps({'seconds': 300, 'kind': 'tab'}).encode(), method='POST')
    check(status == 200 and json.loads(body)['kind'] == 'tab', 'a left tab starts')
    world['v'] = 4
    check(not back.ended.wait(0.5) and wait_for(lambda: back.data[-1:] == [{'v': 4}], 5),
          'a left tab keeps the live stream (it still gets changes)')
    call(f'{base}/lab/wake?t={T}', data=b'{}', method='POST')
    back.close()

    call(f'{base}/lab/sleep?t={T}', data=json.dumps({'seconds': 300, 'real': 0.3}).encode(), method='POST')
    check(lab.sleep.state()['asleep'] and wait_for(lambda: not lab.sleep.state()['asleep'], 3),
          'a sleep ends by itself after its real time')
    n = lab.sleep.state()['n']
    check(n >= 6, f'each start and wake counts a change (n {n}), so the page sees each')

    for bad in ({'seconds': 300, 'kind': 'nap'}, {'seconds': -1}, {'seconds': 'x'}, [1]):
        status = call(f'{base}/lab/sleep?t={T}', data=json.dumps(bad).encode(), method='POST')[0]
        check(status == 400, f'a bad sleep {json.dumps(bad)} gets 400')
    check(call(f'{base}/lab/sleep?t=wrong')[0] == 403, 'the sleep refuses a wrong token')

    status, frame, headers = call(f'{base}/lab?t={T}')
    check('data-sleep="tab"' in frame and 'data-sleep="lock"' in frame and 'id="wake"' in frame
          and '<option value="300" selected>5 min</option>' in frame, 'the frame has leave tab, lock phone, wake and a time')
    check('<span class="lbl">Simulate</span>' in frame and '>Leave tab</button>' in frame
          and '>Lock phone</button>' in frame and '<label class="for">for <select id="nap"' in frame,
          'the sleep buttons sit in a labelled Simulate group, the time reads "for [5 min]"')
    check('id="status"' in frame and "'Tab hidden'" in frame and "'Phone locked'" in frame
          and 'tab left' not in frame, 'the status reads "Tab hidden · N s left", not the doubled wording')
    check("'Size'" in frame and 'class="seg"' in frame and 'tabular-nums' in frame,
          'the widths go in a labelled Size control; numbers keep a fixed width')
    cookies = headers.get_all('Set-Cookie') or []
    check(any(c.startswith(f'{sleep.FRAME_COOKIE}=1') for c in cookies), 'the frame marks its page with a cookie')
    jar = f'{server.COOKIE}={T}; {sleep.FRAME_COOKIE}=1'
    page = call(f'{base}/', cookie=jar)[1]
    # B15: the lab's base script comes first, then sleep.js loaded through it (so a prefix in front of the lab is kept)
    sl = 'labUrl("/lab/sleep.js")'
    check(sl in page and page.index(sl) < page.index('<meta'), 'a page opened from the frame gets sleep.js first')
    check(sl in call(f'{base}/', cookie=jar, dest='iframe')[1],
          'so does a page the browser says is in a frame')
    check('sleep.js' not in call(f'{base}/?t={T}')[1], 'a page opened by itself is served as it is')
    check('sleep.js' not in call(f'{base}/', cookie=jar, dest='document')[1],
          'even with the frame cookie, when the browser says it opens the page by itself')
    check('sleep.js' not in call(f'{base}/lab', cookie=jar)[1].split('</nav>')[0], 'the frame itself does not get it')
    status, js, headers = call(f'{base}/lab/sleep.js?t={T}')
    check(status == 200 and 'javascript' in headers.get('Content-Type') and 'labSleep' in js, '/lab/sleep.js is served')

    check(sleep.inject(b'<p>x</p>') == b'<script src="/lab/sleep.js"></script><p>x</p>'
          and sleep.inject(b'<!DOCTYPE html><p>') == b'<!DOCTYPE html><script src="/lab/sleep.js"></script><p>',
          'a page with no head still gets it first')

    # the chat's agent: the command line
    cli = [sys.executable, '-m', 'lab.sleep', base]
    out = subprocess.run(cli + ['--seconds', '300', '--kind', 'lock', '--real', '30'], capture_output=True, text=True,
                         cwd=ROOT, timeout=30)
    check(out.returncode == 0 and json.loads(out.stdout)['kind'] == 'lock' and lab.sleep.cuts(),
          'python3 -m lab.sleep URL starts a lock')
    out = subprocess.run(cli + ['--wake'], capture_output=True, text=True, cwd=ROOT, timeout=30)
    check(out.returncode == 0 and not lab.sleep.state()['asleep'], 'and --wake ends it')
    out = subprocess.run(cli + ['--state', '--token', 'wrong'], capture_output=True, text=True, cwd=ROOT, timeout=30)
    check(out.returncode == 1 and '403' in out.stderr, 'a wrong token is said, exit 1')
finally:
    srv.stop()
    shutil.rmtree(tmp, ignore_errors=True)

# in a browser: the page itself goes to sleep and comes back
chromium = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
if not chromium:
    print('skip the browser check: no chromium here')
else:
    adapter, world, tmp = make_adapter()
    srv = server.serve(adapter, port=0)
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    lab = srv.lab
    # the page's newest beacon by its own count: two sent at once (open, then the state) can be answered out of order
    last = lambda: max(list(world['seen']), key=lambda b: b.get('k', 0), default={})  # noqa: E731
    browser = subprocess.Popen([chromium, '--headless', '--no-sandbox', '--disable-gpu', f'--user-data-dir={tmp}/profile',
                                f'{base}/lab?t={T}'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not wait_for(lambda: last().get('v') == '1', 30):
            print('skip the browser check: chromium did not show the page in 30s')
        else:
            check(wait_for(lambda: lab.sleep.state()['live'] == 1, 5), 'in chromium the page holds a live stream')
            opened = world['events']
            time.sleep(1)  # the page's script has looked at the sleep once
            call(f'{base}/lab/sleep?t={T}', data=json.dumps({'seconds': 300, 'kind': 'lock', 'real': 60}).encode(),
                 method='POST')
            check(wait_for(lambda: 'error:0' in last().get('seen', []), 5), 'the page goes to sleep')
            seen = last()['seen']
            check(seen == ['open', 'visibility:hidden', 'pagehide:true', 'freeze', 'error:0'],
                  f'it sees hidden, pagehide (persisted), freeze, then its live stream cut (error, retrying): {seen}')
            check(last()['hidden'] is True, 'document.hidden is true')
            check(wait_for(lambda: lab.sleep.state()['live'] == 0, 5), 'the lab holds no live stream')
            world['v'] = 7
            time.sleep(1.5)
            check(world['events'] == opened, "it does not reconnect while asleep (the browser's retry is held)")
            check(last()['v'] == '1', 'and still shows the old state')
            call(f'{base}/lab/wake?t={T}', data=b'{}', method='POST')
            # what the wake races, one step at a time: the browser's held retry is answered (the lab holds one live
            # stream again), then the page gets the state and says so in a beacon
            check(wait_for(lambda: lab.sleep.state()['live'] == 1 and world['events'] > opened, 30),
                  'on return the page reconnects (the lab holds its live stream again)')
            check(wait_for(lambda: last().get('v') == '7', 10), 'and shows the current state')
            check(wait_for(lambda: 'visibility:visible' in last()['seen'], 5), 'and comes back')
            woke = [s for s in last()['seen'][5:] if s != 'open']
            check(woke == ['resume', 'pageshow:true', 'visibility:visible'] and 'open' in last()['seen'][5:],
                  f"it sees resume, pageshow (persisted), visible; its stream opens again: {last()['seen'][5:]}")
            check(world['events'] > opened and lab.sleep.state()['live'] == 1, 'a new live stream is open')
            check(last()['clock'] >= 300_000, f"its clock jumped by the 5 minutes slept ({last()['clock'] / 1000:.0f} s)")
            check(last()['hidden'] is False, 'document.hidden is false again')

            time.sleep(1)
            call(f'{base}/lab/sleep?t={T}', data=json.dumps({'seconds': 2, 'kind': 'tab'}).encode(), method='POST')
            check(wait_for(lambda: last()['seen'][-1] == 'visibility:hidden', 5), 'in chromium a left tab hides the page')
            before = last()['ticks']
            check(wait_for(lambda: last()['seen'][-1] == 'visibility:visible', 10), 'and it comes back by itself')
            ticks = last()['ticks'] - before
            check(ticks <= 5, f'a 100 ms timer set before leaving the tab ran at most once a second ({ticks} in 2 s)')
            check(lab.sleep.state()['live'] == 1, 'a left tab kept the live stream')
    finally:
        browser.terminate()
        try:
            browser.wait(10)
        except subprocess.TimeoutExpired:
            browser.kill()
        srv.stop()
        shutil.rmtree(tmp, ignore_errors=True)

print(f'{len(FAILED)} failed' if FAILED else 'all ok')
sys.exit(1 if FAILED else 0)
