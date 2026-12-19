#!/usr/bin/env python3
"""Fake going to the background: the page leaves the tab, or the phone locks, for a chosen time, then comes back.

    python3 -m lab.sleep URL [--seconds 300] [--kind lock|tab] [--real S] [--token T]   start a sleep
    python3 -m lab.sleep URL --wake                                                     come back now
    python3 -m lab.sleep URL --state                                                    print the sleep

URL is the lab's address (http://127.0.0.1:8790). The chat's agent uses this, the frame's buttons use /lab/sleep.

Two kinds (see lab/sleep.js for what the page sees):
- `tab`: left the tab. The page is hidden and its timers slowed; its live connections stay.
- `lock`: locked the phone (or left a Home Screen app), as iOS Safari does it. The page is hidden, gets pagehide and
  freeze, its timers stop, and its live connections are cut: the page's script closes its WebSockets, a second later
  the lab closes the live streams it holds, and it holds a new live stream (an EventSource's own retry, or any
  text/event-stream answer) unanswered until the wake, as a network that is down.

`seconds` is how long the page sleeps as it sees it: on the wake its clock jumps by that much. The sleep ends by
itself after `real` seconds (by default `seconds`), or at once with wake.

Live streams: an adapter answers with `Live(fn)` for a stream the lab holds open, sending `fn()` again whenever it
changes (a ping every 15 s when it does not); `fn()` gives the event text, or any JSON value sent as one `data:` event.

Routes (behind the lab's token): GET /lab/sleep (the sleep as JSON), POST /lab/sleep {"seconds", "kind", "real"},
POST /lab/wake, GET /lab/sleep.js (the page's part).
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

if __package__ in (None, ''):  # `python3 lab/sleep.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lab.adapter import Answer  # noqa: E402

KINDS = {'tab': 'left the tab', 'lock': 'locked the phone'}
TIMES = {'10 s': 10, '1 min': 60, '5 min': 300, '30 min': 1800}  # the frame's choices
SCRIPT = Path(__file__).resolve().parent / 'sleep.js'
FRAME_COOKIE = 'lab_frame'  # set by /lab: a page opened from the frame gets sleep.js
PING = 15.0
CUT_AFTER = 1.0  # s from a lock to the lab cutting its live streams


class Sleep:
    """The lab's one sleep: asleep or not, its kind and times, and the live streams it cuts. `n` counts changes."""

    def __init__(self):
        self.lock = threading.Lock()
        self.n = 0
        self.asleep = False
        self.kind = ''
        self.seconds = 0.0
        self.until = 0.0  # time.monotonic() of the wake by itself
        self.streams: set[threading.Event] = set()

    def _due(self) -> None:  # with the lock held: a sleep whose time is up ends
        if self.asleep and time.monotonic() >= self.until:
            self.asleep, self.kind = False, ''
            self.n += 1

    def start(self, seconds: float, kind: str = 'lock', real: float | None = None) -> dict:
        if kind not in KINDS:
            raise ValueError(f'kind is one of {", ".join(KINDS)}, not {kind!r}')
        seconds = float(seconds)
        real = seconds if real is None else float(real)
        if not (0 < seconds <= 86400) or not (0 <= real <= 86400):
            raise ValueError('seconds is more than 0 and at most a day; real is 0 to a day')
        with self.lock:
            self.asleep, self.kind, self.seconds = True, kind, seconds
            self.until = time.monotonic() + real
            self.n += 1
            n = self.n
        if kind == 'lock':  # after the page has seen it go hidden (it looks every half second), as on a phone
            t = threading.Timer(CUT_AFTER, self._cut, (n,))
            t.daemon = True
            t.start()
        return self.state()

    def _cut(self, n: int) -> None:
        with self.lock:
            self._due()
            cut = list(self.streams) if self.n == n and self.asleep else []
        for ev in cut:
            ev.set()

    def wake(self) -> dict:
        with self.lock:
            if self.asleep:
                self.asleep, self.kind = False, ''
                self.n += 1
        return self.state()

    def state(self) -> dict:
        with self.lock:
            self._due()
            left = max(0.0, self.until - time.monotonic()) if self.asleep else 0.0
            return {'asleep': self.asleep, 'kind': self.kind, 'seconds': self.seconds if self.asleep else 0,
                    'left': round(left, 1), 'n': self.n, 'live': len(self.streams)}

    def cuts(self) -> bool:
        """True while the live connections are down (a lock sleep)."""
        s = self.state()
        return s['asleep'] and s['kind'] == 'lock'

    def wait_awake(self, stopped: threading.Event | None = None) -> None:
        """Wait out a lock sleep (a live stream's retry while the network is down), or until the lab stops."""
        while self.cuts() and not (stopped and stopped.is_set()):
            time.sleep(0.05)

    def hold(self) -> threading.Event:
        """A live stream starts: the event a lock sleep sets to cut it."""
        ev = threading.Event()
        with self.lock:
            self.streams.add(ev)
        return ev

    def drop(self, ev: threading.Event) -> None:
        with self.lock:
            self.streams.discard(ev)


class Live(Answer):
    """A live stream the lab holds open: `fn()` is sent at the start and again whenever it changes."""

    def __init__(self, fn, every: float = 0.3):
        super().__init__(200, 'text/event-stream; charset=utf-8', b'')
        self.fn = fn
        self.every = every

    def text(self) -> str:
        got = self.fn()
        if isinstance(got, bytes):
            got = got.decode('utf-8')
        if not isinstance(got, str):
            got = 'data: ' + json.dumps(got) + '\n\n'
        return got


def stream(handler, live: Live, sleep: Sleep, headers=()) -> None:
    """Hold this live stream on the handler's connection until the page goes, the lab stops, or a lock sleep cuts it."""
    handler.close_connection = True
    handler.send_response(200)
    handler.send_header('Content-Type', live.type)
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Connection', 'close')
    for k, v in headers:
        handler.send_header(k, v)
    handler.end_headers()
    if handler.command == 'HEAD':
        return
    cut = sleep.hold()
    stopped = getattr(handler.server, 'stopped', None)
    try:
        last, said = None, time.monotonic()
        while not cut.is_set() and not (stopped and stopped.is_set()):
            text = live.text()
            if text != last:
                handler.wfile.write(text.encode('utf-8'))
                last, said = text, time.monotonic()
            elif time.monotonic() - said >= PING:
                handler.wfile.write(b': ping\n\n')
                said = time.monotonic()
            handler.wfile.flush()
            cut.wait(live.every)
    except OSError:  # the page went
        pass
    finally:
        sleep.drop(cut)


def framed(headers) -> bool:
    """True when the request comes from a page opened in the /lab frame: the frame's cookie, and not a page the
    browser says it opens by itself (Sec-Fetch-Dest other than iframe)."""
    dest = headers.get('Sec-Fetch-Dest')
    if dest and dest != 'iframe':
        return False
    for part in (headers.get('Cookie') or '').split(';'):
        k, _, v = part.strip().partition('=')
        if k == FRAME_COOKIE and v == '1':
            return True
    return False


def frame_cookie() -> str:
    return f'{FRAME_COOKIE}=1; Path=/; SameSite=Strict'


def inject(html: bytes) -> bytes:
    """The page with sleep.js put first in its head, so it runs before the page's own scripts."""
    tag = b'<script src="/lab/sleep.js"></script>'
    low = html[:4096].lower()
    at = low.find(b'<head')
    if at >= 0:
        end = low.find(b'>', at)
        if end >= 0:
            return html[:end + 1] + tag + html[end + 1:]
    at = low.find(b'<!doctype')
    if at >= 0:
        end = low.find(b'>', at)
        if end >= 0:
            return html[:end + 1] + tag + html[end + 1:]
    return tag + html


def route(sleep: Sleep, method: str, path: str, body: bytes) -> Answer | None:
    """The answer to a /lab/sleep route, or None when the path is not one."""
    if path == '/lab/sleep.js' and method == 'GET':
        return Answer(200, 'application/javascript; charset=utf-8', SCRIPT.read_bytes())
    if path == '/lab/sleep':
        if method == 'GET':
            return Answer.of_json(sleep.state())
        if method == 'POST':
            try:
                ask = json.loads(body) if body else {}
                if not isinstance(ask, dict):
                    raise ValueError('send a JSON object')
                return Answer.of_json(sleep.start(ask.get('seconds', 300), ask.get('kind', 'lock'), ask.get('real')))
            except (ValueError, TypeError) as e:
                return Answer.of_json({'error': str(e)}, 400)
    if path == '/lab/wake' and method == 'POST':
        return Answer.of_json(sleep.wake())
    return None


FRAME_BUTTONS = ('<span id="sleep" class="grp" role="group" aria-label="Simulate"><span class="lbl">Simulate</span>'
                 '<button data-sleep="tab">Leave tab</button><button data-sleep="lock">Lock phone</button>'
                 '<label class="for">for <select id="nap" title="how long">'
                 + ''.join(f'<option value="{v}"{" selected" if v == 300 else ""}>{k}</option>' for k, v in TIMES.items())
                 + '</select></label><button id="wake" hidden>Wake</button></span>'
                 '<span id="status"><span id="slept"></span></span>')

# The frame's bar, grouped: Size (a segmented control), Simulate, then a muted status on the right. The width
# buttons and the reload note come from lab/server.py; FRAME_JS moves them into their groups when the frame loads.
FRAME_CSS = ('nav{gap:10px 14px;padding:6px 10px}nav>b.name{font-weight:600}'
             '.grp{display:inline-flex;align-items:center;gap:6px;white-space:nowrap;flex-wrap:wrap}'
             '.lbl{font-size:12px;opacity:.65;text-transform:uppercase;letter-spacing:.04em}'
             'nav button{height:28px;box-sizing:border-box;padding:0 10px;line-height:26px;white-space:nowrap;cursor:pointer}'
             'nav button:disabled{opacity:.4;cursor:default}'
             '#size .seg{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden}'
             '#size .seg button{border:0;border-radius:0;border-left:1px solid var(--line)}'
             '#size .seg button:first-child{border-left:0}'
             '#size .seg button.on{background:var(--accent);color:#fff}'
             '#size .seg button small{opacity:.7;margin-left:4px;font-variant-numeric:tabular-nums}'
             '#sleep button.on{background:var(--accent);border-color:var(--accent);color:#fff}'
             '.for{display:inline-flex;align-items:center;gap:4px}'
             '#nap{font:inherit;height:28px;box-sizing:border-box;padding:0 6px;color:inherit;background:none;'
             'border:1px solid var(--line);border-radius:6px}'
             '#nap option{background:var(--bar)}'
             '#status{margin-left:auto;display:inline-flex;gap:12px;align-items:center;font-size:12px;opacity:.75;'
             'white-space:nowrap;font-variant-numeric:tabular-nums}'
             '#slept:not(:empty){color:var(--accent);opacity:1}')

FRAME_JS = """
(function(){const nav=document.querySelector('nav'),ws=[...nav.querySelectorAll('button[data-w]')];
 const t=nav.firstChild;if(t&&t.nodeType===3&&t.textContent.trim()){const b=document.createElement('b');
  b.className='name';b.textContent=t.textContent.trim();nav.replaceChild(b,t);}
 const g=document.createElement('span');g.id='size';g.className='grp';g.setAttribute('role','group');
 g.setAttribute('aria-label','Size');g.innerHTML='<span class="lbl">Size</span><span class="seg"></span>';
 ws.forEach(b=>{const m=b.textContent.match(/^(\\S+) (\\d+)$/);if(m)b.innerHTML=m[1]+'<small>'+m[2]+'</small>';
  g.lastChild.appendChild(b);});
 nav.insertBefore(g,document.getElementById('sleep'));
 const said=document.getElementById('said');if(said)document.getElementById('status').appendChild(said);})();
async function sleepSay(s){const w=document.getElementById('wake'),t=document.getElementById('slept');
 w.hidden=!s.asleep;t.textContent=s.asleep?(s.kind==='lock'?'Phone locked':'Tab hidden')+' \\u00b7 '
  +String(Math.ceil(s.left)).padStart(2,'\\u2007')+' s left':'';
 document.querySelectorAll('[data-sleep]').forEach(b=>{const on=s.asleep&&b.dataset.sleep===s.kind;
  b.classList.toggle('on',on);b.disabled=s.asleep&&!on;});
 document.getElementById('nap').disabled=!!s.asleep;}
async function sleepPost(path,body){try{sleepSay(await (await fetch(path,{method:'POST',body:JSON.stringify(body||{})})).json())}catch(e){}}
document.querySelectorAll('[data-sleep]').forEach(b=>b.onclick=()=>sleepPost('/lab/sleep',
 {kind:b.dataset.sleep,seconds:+document.getElementById('nap').value}));
document.getElementById('wake').onclick=()=>sleepPost('/lab/wake');
async function sleepLook(){try{sleepSay(await (await fetch('/lab/sleep')).json())}catch(e){}setTimeout(sleepLook,1000);}
sleepLook();
"""


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('url', help="the lab's address, e.g. http://127.0.0.1:8790")
    ap.add_argument('--seconds', type=float, default=300, help='how long the page sleeps as it sees it (default 300)')
    ap.add_argument('--kind', choices=list(KINDS), default='lock')
    ap.add_argument('--real', type=float, help='end the sleep by itself after this many real seconds (default: seconds)')
    ap.add_argument('--wake', action='store_true', help='come back now')
    ap.add_argument('--state', action='store_true', help='print the sleep')
    ap.add_argument('--token', default='lab')
    a = ap.parse_args(argv)
    base = a.url.rstrip('/')
    t = quote(a.token, safe='')
    if a.state:
        req = urllib.request.Request(f'{base}/lab/sleep?t={t}')
    elif a.wake:
        req = urllib.request.Request(f'{base}/lab/wake?t={t}', data=b'{}', method='POST')
    else:
        body = {'seconds': a.seconds, 'kind': a.kind}
        if a.real is not None:
            body['real'] = a.real
        req = urllib.request.Request(f'{base}/lab/sleep?t={t}', data=json.dumps(body).encode(), method='POST')
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            print(r.read().decode('utf-8'))
        return 0
    except urllib.error.HTTPError as e:
        print(f'lab said {e.code}: {e.read().decode("utf-8", "replace")}', file=sys.stderr)
        return 1
    except OSError as e:
        print(f'no lab at {base}: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
