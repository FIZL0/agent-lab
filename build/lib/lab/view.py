#!/usr/bin/env python3
"""The lab view: the chat's agent sees the person's screen live, in a headless browser of its own.

    python3 -m lab.view URL screen                                         print what the person's frame shows
    python3 -m lab.view URL shot [--tap SEL]... [--out F.png]              a screenshot of that screen
    python3 -m lab.view URL record --tap SEL [--seconds 1.5] [--out DIR]   a frame-by-frame recording of a tap

URL is the lab chat's address (http://127.0.0.1:8791, with or without /lab...?t=<token>). The agent uses this to see
what the person sees, before and after it edits the page; the person's frame reloads by itself after an edit.
A variation's agent is given its variation's address instead (.../lab/chat/variation/<name>/?t=<token>): the view
opens that variation's page, with the person's screen (width, height, scroll), not the frame's page.

- The person's screen: the lab chat page (lab/view.js) tells the lab what its frame shows: the layout (phone, tablet,
  wide) and width, the page's address (so a #task-ID link is kept) and scroll, light or dark, and the elements
  clicked since the page loaded. The view opens the same page at the same width, height, scroll and colour scheme.
  State the page keeps only in its script (a sheet opened by a click) is not in the address: `--replay` clicks the
  person's clicks again after the load, or `--tap` opens it.
- `shot`: a PNG exactly as wide as the person's frame. `--tap SEL` (again for more) taps elements first, `--wait S`
  waits after them. `--swipe X1,Y1,X2,Y2[,MS]` drags across the screen (px; in 200 ms, or MS), after the taps. Taps are mouse clicks, as in the person's lab frame (a desktop page, not a phone's touch).
- `record`: taps SEL and keeps every frame the browser paints for `--seconds` (a screencast), plus the page's own
  frame times, so a stutter shows as a long frame: it prints the frames' files, the longest frames (the page's main
  thread busy) and the frames just before and after the longest one to look at.

The view browser is a page of its own: it gets the lab's fake answers as the frame does, and changes the example
state the same way, but the frame's sleep (lab/sleep.py) does not reach it.

Routes (for the lab chat, behind the lab's token): POST /lab/view/screen (the frame's report), GET /lab/view/screen,
GET /lab/view.js.
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

if __package__ in (None, ''):  # `python3 lab/view.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

from lab.adapter import Adapter, Answer, Request  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / 'view.js'
BROWSERS = ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable', 'chrome')
WAIT = 20.0  # s at most for the browser to start or a page to load
SETTLE = 0.5  # s after the load for the page's first fetches to draw
LONG = 50.0  # ms: a frame longer than this is a dropped frame the eye can see (60 Hz is 16.7 ms)
DEFAULT_SCREEN = {'layout': 'phone', 'width': 390, 'height': 844, 'path': '/', 'scroll': [0, 0], 'dark': False,
                  'title': '', 'clicks': []}


# --- the person's screen, as the lab chat page reports it -------------------------------------------------------

class Screen:
    """The last report of the person's frame, and when it came."""

    def __init__(self):
        self.lock = threading.Lock()
        self.said: dict = {}
        self.at = 0.0

    def set(self, said: dict) -> dict:
        got = dict(DEFAULT_SCREEN)
        for k in DEFAULT_SCREEN:
            if k in said:
                got[k] = said[k]
        try:
            got['width'], got['height'] = int(got['width']), int(got['height'])
            got['scroll'] = [int(v) for v in list(got['scroll'])[:2]] + [0] * (2 - len(list(got['scroll'])[:2]))
        except (TypeError, ValueError):
            raise ValueError('width, height and scroll are numbers')
        if not (100 <= got['width'] <= 4000) or not (100 <= got['height'] <= 4000):
            raise ValueError('width and height are 100 to 4000 px')
        got['path'] = str(got['path']) if str(got['path']).startswith('/') else '/'
        got['clicks'] = [str(c) for c in got['clicks'] or []][-20:]
        got['dark'] = bool(got['dark'])
        with self.lock:
            self.said, self.at = got, time.time()
        return self.get()

    def get(self) -> dict:
        with self.lock:
            if not self.said:
                return {**DEFAULT_SCREEN, 'seen': False}
            return {**self.said, 'seen': True, 'age': round(time.time() - self.at, 1)}


def screen_line(s: dict) -> str:
    """The person's screen in one line, for the agent's prompt."""
    if not s.get('seen'):
        return "The person's frame has not reported its screen yet."
    line = (f"The person's frame shows {s['path']} at the {s.get('layout') or '?'} layout, {s['width']}x{s['height']} px, "
            f"{'dark' if s.get('dark') else 'light'}, scrolled to {s['scroll'][1]} px")
    if s.get('clicks'):
        line += '; clicked since it loaded: ' + ', '.join(f'`{c}`' for c in s['clicks'][-5:])
    return line + '.'


def prompt_part(url: str, s: dict, root: Path) -> str:
    """What the chat's prompt says about the view: the person's screen and the commands that show it."""
    return (f'\n{screen_line(s)}\nTo see it yourself (from this folder, as is: no cd): `python3 -m lab.view {url} shot` takes a '
            f'screenshot of that screen (`--tap SEL` taps first; `--replay` repeats the clicks above, for what they '
            f'opened); `python3 -m lab.view {url} record --tap SEL` '
            f'records the tap frame by frame and lists the long frames (a stutter); look at the files it prints. '
            f"After your edit the person's frame reloads by itself; take a shot again to check.")


class ViewAdapter(Adapter):
    """An adapter with the view's routes in front of it, and view.js put into the lab chat page; the rest goes to it."""

    def __init__(self, inner: Adapter, screen: Screen | None = None):
        self.inner = inner
        self.screen = screen or Screen()

    @property
    def name(self):
        return self.inner.name

    @property
    def page_dir(self):
        return self.inner.page_dir

    def watch(self):
        return self.inner.watch()

    def example(self):
        return self.inner.example()

    def hold(self) -> bool:
        """The lab's reload waits while the inner adapter says so."""
        hold = getattr(self.inner, 'hold', None)
        return bool(hold and hold())

    def answer(self, request: Request) -> Answer | None:
        method, path = request.method.upper(), request.path
        if path == '/lab/view.js' and method == 'GET':
            return Answer(200, 'application/javascript; charset=utf-8', SCRIPT.read_bytes())
        if path == '/lab/view/screen':
            if method == 'GET':
                return Answer.of_json(self.screen.get())
            if method == 'POST':
                try:
                    said = request.json()
                    if not isinstance(said, dict):
                        raise ValueError('send a JSON object')
                    return Answer.of_json(self.screen.set(said))
                except ValueError as e:
                    return Answer.of_json({'error': str(e)}, 400)
            return Answer.of_json({'error': 'GET or POST'}, 405)
        got = self.inner.answer(request)
        if path == '/lab/chat' and method == 'GET' and isinstance(got, Answer) and got.type.startswith('text/html'):
            got = Answer(got.status, got.type, add_script(got.body))
        return got


def add_script(html: bytes) -> bytes:
    """The lab chat page with view.js last in its body."""
    tag = b'<script src="/lab/view.js"></script>'
    at = html.rfind(b'</body>')
    return html[:at] + tag + html[at:] if at >= 0 else html + tag


# --- the headless browser ----------------------------------------------------------------------------------------

def browser() -> str | None:
    """The headless chromium this machine has, or None."""
    for name in BROWSERS:
        if path := shutil.which(name):
            return path
    return None


def png_size(data: bytes):
    """(width, height) from a PNG's header, or None when it is not a PNG."""
    if len(data) < 24 or data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR':
        return None
    return struct.unpack('>II', data[16:24])


class Browser:
    """A headless chromium driven over --remote-debugging-pipe (JSON messages ended by a NUL byte on fds 3 and 4),
    with one page. Use it as a context manager."""

    def __init__(self, exe: str | None = None, dark: bool = False):
        exe = exe or browser()
        if not exe:
            raise RuntimeError('no headless chromium here (looked for ' + ', '.join(BROWSERS) + ')')
        self.profile = tempfile.mkdtemp(prefix='lab-view-profile-')
        to_r, self._to_w = os.pipe()  # we write, chromium reads on fd 3
        self._from_r, from_w = os.pipe()  # chromium writes on fd 4, we read

        def fds():  # in the child: the pipe ends on 3 and 4, by way of high numbers so neither clobbers the other
            r, w = fcntl.fcntl(to_r, fcntl.F_DUPFD, 10), fcntl.fcntl(from_w, fcntl.F_DUPFD, 10)
            os.dup2(r, 3)
            os.dup2(w, 4)

        args = [exe, '--headless', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
                f'--user-data-dir={self.profile}', '--remote-debugging-pipe', 'about:blank']
        if dark:
            args.insert(1, '--force-dark-mode')
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, pass_fds=(3, 4), preexec_fn=fds)
        os.close(to_r)
        os.close(from_w)
        os.set_blocking(self._from_r, False)
        self._buf, self._id, self.events, self.session = b'', 0, [], None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _read(self, deadline: float) -> dict | None:
        """The next message, or None at the deadline."""
        while b'\0' not in self._buf:
            if time.monotonic() > deadline:
                return None
            try:
                chunk = os.read(self._from_r, 1 << 20)
            except BlockingIOError:
                time.sleep(0.005)
                continue
            if not chunk:
                raise EOFError('chromium closed its pipe')
            self._buf += chunk
        msg, self._buf = self._buf.split(b'\0', 1)
        return json.loads(msg)

    def send(self, method: str, session: bool = True, **params) -> int:
        self._id += 1
        msg = {'id': self._id, 'method': method, 'params': params}
        if session and self.session:
            msg['sessionId'] = self.session
        os.write(self._to_w, json.dumps(msg).encode() + b'\0')
        return self._id

    def call(self, method: str, session: bool = True, **params) -> dict:
        want = self.send(method, session, **params)
        deadline = time.monotonic() + WAIT
        while True:
            got = self._read(deadline)
            if got is None:
                raise TimeoutError(f'chromium did not answer {method} in time')
            if got.get('id') == want:
                if 'error' in got:
                    raise RuntimeError(f'{method}: {got["error"]}')
                return got.get('result', {})
            self._take(got)

    def _take(self, got: dict) -> None:
        """Keep an event; a screencast frame is acknowledged at once, or the browser sends no next one."""
        if 'method' in got:
            self.events.append(got)
            if got['method'] == 'Page.screencastFrame':
                self.send('Page.screencastFrameAck', sessionId=got['params']['sessionId'])

    def pump(self, seconds: float) -> None:
        """Take in the browser's events for this long (screencast frames are acknowledged as they come)."""
        deadline = time.monotonic() + seconds
        while True:
            got = self._read(deadline)
            if got is None:
                return
            self._take(got)

    def wait_event(self, method: str, seconds: float = WAIT) -> bool:
        deadline = time.monotonic() + seconds
        while True:
            for i, e in enumerate(self.events):
                if e.get('method') == method:
                    del self.events[i]
                    return True
            got = self._read(deadline)
            if got is None:
                return False
            self._take(got)

    def open(self, width: int, height: int, dark: bool = False) -> None:
        target = self.call('Target.createTarget', session=False, url='about:blank')['targetId']
        self.session = self.call('Target.attachToTarget', session=False, targetId=target, flatten=True)['sessionId']
        self.call('Emulation.setDeviceMetricsOverride', width=width, height=height, deviceScaleFactor=1, mobile=False)
        self.call('Emulation.setEmulatedMedia', features=[{'name': 'prefers-color-scheme',
                                                           'value': 'dark' if dark else 'light'}])
        self.call('Page.enable')

    def go(self, url: str) -> None:
        self.events = [e for e in self.events if e.get('method') != 'Page.loadEventFired']
        self.call('Page.navigate', url=url)
        if not self.wait_event('Page.loadEventFired'):
            raise TimeoutError(f'the page did not load in {WAIT:.0f} s: {url}')

    def js(self, expression: str):
        """The value of a JavaScript expression in the page (promises awaited)."""
        got = self.call('Runtime.evaluate', expression=expression, returnByValue=True, awaitPromise=True)
        if 'exceptionDetails' in got:
            raise RuntimeError(f'the page failed: {got["exceptionDetails"].get("exception", {}).get("description") or got["exceptionDetails"].get("text")}')
        return got.get('result', {}).get('value')

    def tap(self, selector: str) -> dict:
        """Tap the element as a person does (mouse down and up at its middle, scrolled into view); its box."""
        box = self.js('(function(){const e=document.querySelector(%s);if(!e)return null;'
                      'e.scrollIntoView({block:"nearest",inline:"nearest"});const r=e.getBoundingClientRect();'
                      'return {x:r.x+r.width/2,y:r.y+r.height/2,w:r.width,h:r.height}})()' % json.dumps(selector))
        if not box:
            raise LookupError(f'nothing on the page matches {selector!r}')
        for kind in ('mouseMoved', 'mousePressed', 'mouseReleased'):
            extra = {} if kind == 'mouseMoved' else {'button': 'left', 'clickCount': 1}
            self.call('Input.dispatchMouseEvent', type=kind, x=box['x'], y=box['y'], **extra)
        return box

    def swipe(self, x1: float, y1: float, x2: float, y2: float, ms: float = 200, finger: bool = False) -> None:
        """Drag from one point of the screen to another in about `ms` ms: with the mouse held, or a real touch."""
        steps = max(2, round(ms / 16))
        if finger:
            self.call('Input.dispatchTouchEvent', type='touchStart', touchPoints=[{'x': x1, 'y': y1}])
            for i in range(1, steps + 1):
                self.pump(0.016)
                self.call('Input.dispatchTouchEvent', type='touchMove', touchPoints=[
                    {'x': x1 + (x2 - x1) * i / steps, 'y': y1 + (y2 - y1) * i / steps}])
            self.call('Input.dispatchTouchEvent', type='touchEnd', touchPoints=[])
            return
        self.call('Input.dispatchMouseEvent', type='mouseMoved', x=x1, y=y1)
        self.call('Input.dispatchMouseEvent', type='mousePressed', x=x1, y=y1, button='left', buttons=1, clickCount=1)
        for i in range(1, steps + 1):
            self.pump(0.016)
            self.call('Input.dispatchMouseEvent', type='mouseMoved', x=x1 + (x2 - x1) * i / steps,
                      y=y1 + (y2 - y1) * i / steps, button='left', buttons=1)
        self.call('Input.dispatchMouseEvent', type='mouseReleased', x=x2, y=y2, button='left', clickCount=1)

    def shot(self) -> bytes:
        return base64.b64decode(self.call('Page.captureScreenshot', format='png')['data'])

    def close(self) -> None:
        try:
            self.send('Browser.close', session=False)
        except OSError:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
        for fd in (self._to_w, self._from_r):
            try:
                os.close(fd)
            except OSError:
                pass
        shutil.rmtree(self.profile, ignore_errors=True)


# --- the view: open the person's screen, shoot it, record a tap ---------------------------------------------------

def lab_base(url: str, token: str | None = None) -> tuple[str, str]:
    """(the lab's base address, its token) from any lab address: http://host:port[/lab/chat][?t=T]."""
    u = urlsplit(url if '://' in url else 'http://' + url)
    t = dict(parse_qsl(u.query)).get('t')
    return f'{u.scheme}://{u.netloc}', token or t or 'lab'


def get_screen(base: str, token: str) -> dict:
    with urllib.request.urlopen(f'{base}/lab/view/screen?t={quote(token, safe="")}', timeout=10) as r:
        return json.loads(r.read())


def page_prefix(url: str) -> str:
    """Where the page is served from in this lab address: '/lab/chat/variation/<name>' for a variation's own page
    (each variation's agent is given that address), '' for the page the person's frame shows."""
    u = urlsplit(url if '://' in url else 'http://' + url)
    m = re.match(r'(/lab/chat/variation/[^/]+)', u.path)
    return m.group(1) if m else ''


def page_url(base: str, token: str, path: str, prefix: str = '') -> str:
    """The page's address in the lab with the token in its query (the person's own token taken out)."""
    u = urlsplit(path if path.startswith('/') else '/' + path)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != 't'] + [('t', token)]
    return base + prefix + urlunsplit(('', '', u.path, urlencode(q), u.fragment))


# The page's own frame times, kept from now on: the gap between two animation frames is how long a frame took.
FRAMES_JS = ('(function(){window.__labFrames=[];const f=t=>{__labFrames.push(t);requestAnimationFrame(f)};'
             'requestAnimationFrame(f);return performance.now()})()')


def open_screen(b: Browser, base: str, token: str, s: dict, replay: bool = False, taps=(), wait: float = 0.0,
                prefix: str = '', swipes=(), finger: bool = False) -> None:
    """Open the person's screen in this browser: same width, height, colour scheme, page address and scroll (under
    `prefix`: a variation's own page instead of the frame's)."""
    b.open(s['width'], s['height'], s.get('dark', False))
    b.go(page_url(base, token, s.get('path') or '/', prefix))
    b.pump(SETTLE)
    x, y = (list(s.get('scroll') or [0, 0]) + [0, 0])[:2]
    if x or y:
        b.js(f'scrollTo({int(x)},{int(y)})')
    for sel in (s.get('clicks') or []) if replay else []:
        b.tap(sel)
        b.pump(0.2)
    for sel in taps:
        b.tap(sel)
        b.pump(0.2)
    for ends in swipes:
        b.pump(0.6)  # a page in the page's own frame may still be loading
        b.swipe(*ends, finger=finger)
        b.pump(0.4)
    if wait:
        b.pump(wait)


def out_place(out: str | None, kind: str) -> Path:
    if out:
        return Path(out)
    return Path(tempfile.gettempdir()) / 'agent-lab-view' / f"{kind}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"


def shot(url: str, out: str | None = None, token: str | None = None, screen: dict | None = None,
         replay: bool = False, taps=(), wait: float = 0.0, exe: str | None = None, swipes=(),
         finger: bool = False) -> dict:
    """A screenshot of the person's screen: {'file', 'width', 'height', 'screen'}."""
    base, token = lab_base(url, token)
    s = screen or get_screen(base, token)
    file = out_place(out, 'shot')
    if file.suffix.lower() != '.png':
        file = file.with_suffix('.png')
    file.parent.mkdir(parents=True, exist_ok=True)
    with Browser(exe, s.get('dark', False)) as b:
        open_screen(b, base, token, s, replay, taps, wait, page_prefix(url), swipes, finger)
        data = b.shot()
    file.write_bytes(data)
    w, h = png_size(data) or (0, 0)
    return {'file': str(file), 'width': w, 'height': h, 'screen': s}


def record(url: str, tap: str, seconds: float = 1.5, out: str | None = None, token: str | None = None,
           screen: dict | None = None, replay: bool = False, taps=(), exe: str | None = None) -> dict:
    """Tap `tap` on the person's screen and keep every frame painted for `seconds`, with the page's frame times.

    Returns {'dir', 'frames': [{'file', 'ms'}], 'long': [{'at', 'ms'}], 'longest', 'look': [files], 'screen'};
    `ms` and `at` are ms from the tap."""
    base, token = lab_base(url, token)
    s = screen or get_screen(base, token)
    folder = out_place(out, 'record')
    folder.mkdir(parents=True, exist_ok=True)
    with Browser(exe, s.get('dark', False)) as b:
        open_screen(b, base, token, s, replay, taps, prefix=page_prefix(url))
        b.events = []
        b.call('Page.startScreencast', format='jpeg', quality=80, everyNthFrame=1,
               maxWidth=s['width'], maxHeight=s['height'])
        b.pump(0.3)  # the frame before the tap
        b.js(FRAMES_JS)
        b.pump(0.1)
        tap_ms = b.js('performance.now()')
        tap_wall = time.time()
        b.tap(tap)
        b.pump(seconds)
        times = b.js('window.__labFrames') or []
        b.call('Page.stopScreencast')
        b.pump(0.1)
        got = [e['params'] for e in b.events if e.get('method') == 'Page.screencastFrame']
    frames = []
    for i, f in enumerate(got):
        file = folder / f'frame-{i:03d}.jpg'
        file.write_bytes(base64.b64decode(f['data']))
        at = f.get('metadata', {}).get('timestamp') or tap_wall
        frames.append({'file': str(file), 'ms': round((at - tap_wall) * 1000)})
    gaps = [{'at': round(a - tap_ms), 'ms': round(b2 - a, 1)} for a, b2 in zip(times, times[1:])]
    long = [g for g in gaps if g['ms'] > LONG]
    longest = max(gaps, key=lambda g: g['ms']) if gaps else None
    look = []
    if longest and longest['ms'] > LONG and frames:  # the frame painted before the long frame and the first after it
        ends = longest['at'] + longest['ms']
        before = [f for f in frames if f['ms'] <= longest['at'] + 5]
        after = [f for f in frames if f['ms'] >= ends - 5]
        look = [x['file'] for x in (before[-1:] + after[:1])]
    said = {'dir': str(folder), 'tap': tap, 'seconds': seconds, 'frames': frames, 'page_frames': len(times),
            'long': long, 'longest': longest, 'look': look, 'screen': s}
    (folder / 'record.json').write_text(json.dumps(said, indent=1), encoding='utf-8')
    return said


def record_lines(r: dict) -> str:
    """The recording in a few lines for the agent."""
    lines = [f"{len(r['frames'])} frames painted in {r['seconds']} s after tapping {r['tap']}, in {r['dir']}"]
    if r['longest']:
        lines.append(f"longest frame: {r['longest']['ms']} ms, {r['longest']['at']} ms after the tap "
                     f"({len(r['long'])} frames over {LONG:.0f} ms of {r['page_frames']})")
    if r['long']:
        lines.append('long frames (ms after the tap: length): ' +
                     ', '.join(f"{g['at']}: {g['ms']}" for g in r['long'][:12]))
    else:
        lines.append(f'no frame over {LONG:.0f} ms: smooth')
    if r['look']:
        lines.append('look at: ' + ' '.join(r['look']))
    lines.append(f"all frames: {r['dir']}/frame-*.jpg (ms after the tap in {r['dir']}/record.json)")
    return '\n'.join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('url', help="the lab chat's address, e.g. http://127.0.0.1:8791")
    ap.add_argument('what', choices=['screen', 'shot', 'record'])
    ap.add_argument('--token', help="the lab's token (default: the URL's ?t=, else lab)")
    ap.add_argument('--tap', action='append', default=[], help='an element to tap (a CSS selector); again for more')
    ap.add_argument('--swipe', action='append', default=[], metavar='X1,Y1,X2,Y2[,MS]',
                    help='drag from one point to another in MS ms (200), after the taps (shot); again for more')
    ap.add_argument('--finger', action='store_true', help='swipe with a real touch, not the mouse')
    ap.add_argument('--replay', action='store_true', help="click the person's clicks again after the load")
    ap.add_argument('--wait', type=float, default=0.0, help='seconds to wait after the taps (shot)')
    ap.add_argument('--seconds', type=float, default=1.5, help='how long to record after the tap (record)')
    ap.add_argument('--out', help='the PNG (shot) or folder (record) to write; a temporary one by default')
    a = ap.parse_args(argv)
    base, token = lab_base(a.url, a.token)
    try:
        swipes = [tuple(float(n) for n in w.split(',')) for w in a.swipe]
    except ValueError:
        swipes = [()]
    if any(len(w) not in (4, 5) for w in swipes):
        ap.error('--swipe takes X1,Y1,X2,Y2 and, if you like, how many ms it lasts')
    try:
        s = get_screen(base, token)
    except urllib.error.HTTPError as e:
        print(f'lab said {e.code}: {e.read().decode("utf-8", "replace")} (is it the lab chat?)', file=sys.stderr)
        return 1
    except OSError as e:
        print(f'no lab at {base}: {e}', file=sys.stderr)
        return 1
    if a.what == 'screen':
        print(json.dumps(s, indent=1))
        return 0
    try:
        if a.what == 'shot':
            got = shot(a.url, a.out, token, s, a.replay, a.tap, a.wait, swipes=swipes, finger=a.finger)  # a.url: a variation's page keeps its prefix
            print(f"{got['file']} ({got['width']}x{got['height']}, {s['path']})")
        else:
            if not a.tap:
                print('record needs --tap SEL: the element whose tap is recorded', file=sys.stderr)
                return 2
            print(record_lines(record(a.url, a.tap[-1], a.seconds, a.out, token, s, a.replay, a.tap[:-1])))
        return 0
    except (RuntimeError, LookupError, TimeoutError, EOFError, OSError) as e:
        print(f'the view failed: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
