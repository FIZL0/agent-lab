"""The inspect picker of the lab chat: point at a part of the page, click it, and it goes in the chat as a chip.

- In the browser (lab/inspect_pick.js): the chat's Pick button; while it is on, hovering the page in the lab frame
  outlines the element under the pointer with its size (as the browser's inspect element does), a click picks it,
  and Esc or Pick again stops.
- Here: the pick becomes a chip line in the chat in the person's words ("the Needs you card"), and the agent's next
  prompt gets the element's selector, its size, its main computed styles and the path of a crop screenshot of it.
- The crop is taken by a headless chromium (when this machine has one) that opens the page from the lab at the
  frame's width, finds the element by its selector and shoots just its box. With no chromium the chip still lands,
  and the prompt says no crop was taken.
"""
from __future__ import annotations

import base64
import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

JS = Path(__file__).resolve().parent / 'inspect_pick.js'
BROWSERS = ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable', 'chrome')
WAIT = 20  # s at most for chromium to start or answer
HEIGHT = 900
PAD = 8  # px of page around the element in its crop
MAX_CROP = 2000  # px: a crop is cut to this height (a whole long page is not a crop)

# a class word, a role or a tag, and what the person calls that kind of element
NOUNS = ('card', 'button', 'chip', 'badge', 'banner', 'toast', 'dialog', 'menu', 'tab', 'panel', 'sheet', 'bar',
         'list', 'row', 'item', 'link', 'field', 'icon', 'title', 'heading')
TAGS = {'button': 'button', 'a': 'link', 'input': 'field', 'textarea': 'field', 'select': 'menu', 'img': 'picture',
        'svg': 'icon', 'nav': 'bar', 'header': 'header', 'footer': 'footer', 'ul': 'list', 'ol': 'list', 'li': 'item',
        'table': 'table', 'tr': 'row', 'td': 'cell', 'form': 'form', 'section': 'section', 'article': 'card',
        'aside': 'panel', 'dialog': 'dialog', 'p': 'text', 'span': 'text', 'label': 'label', 'main': 'page',
        **{f'h{n}': 'heading' for n in range(1, 7)}}


def browser():
    """The headless browser this machine has, or None."""
    for name in BROWSERS:
        if path := shutil.which(name):
            return path
    return None


def kind(p: dict) -> str:
    """What the person calls the picked element: a class word (card, button...), else its role, else its tag."""
    for c in p.get('classes') or []:  # whole words of the class: 'run-card' is a card, 'tablet' no tab
        words = re.sub(r'([a-z])([A-Z])', r'\1 \2', str(c)).lower().replace('-', ' ').replace('_', ' ').split()
        for noun in NOUNS:
            if noun in words or noun + 's' in words:
                return noun
    role = str(p.get('role') or '').lower()
    if role in NOUNS or role in ('dialog', 'link'):
        return role
    return TAGS.get(str(p.get('tag') or '').lower(), 'part')


def chip_name(p: dict) -> str:
    """The chip's words: 'the Needs you card', 'the Send button', 'the heading'."""
    label = ' '.join(str(p.get('label') or '').split())
    if len(label) > 40:
        label = label[:39].rstrip() + '…'
    noun = kind(p)
    if not label:
        return f'the {noun}'
    if label.lower().endswith(noun):
        return f'the {label}'
    return f'the {label} {noun}'


def styles_line(styles) -> str:
    """The computed styles as one CSS-like line, in the order the page sent them."""
    if not isinstance(styles, dict):
        return ''
    return '; '.join(f'{k}: {" ".join(str(v).split())}' for k, v in styles.items() if str(v).strip())


def detail(p: dict, name: str, crop: str = '', why: str = '') -> str:
    """What the agent gets for a pick: the chip, the selector, the box, the styles and the crop."""
    r = p.get('rect') or {}
    lines = [f'Picked {name}: selector `{p.get("selector") or "?"}`, '
             f'{r.get("w", 0)}x{r.get("h", 0)} px at {r.get("x", 0)},{r.get("y", 0)} '
             f'on a {p.get("width", "?")} px wide page']
    if s := styles_line(p.get('styles')):
        lines.append(f'  styles: {s}')
    lines.append(f'  crop screenshot: {crop} (open it to see the element)' if crop else
                 f'  no crop screenshot{": " + why if why else ""}')
    return '\n'.join(lines)


def page_url(lab_url: str) -> str:
    """The page's own URL (/ with the token) from the lab's /lab URL."""
    u = urlsplit(lab_url)
    return urlunsplit((u.scheme, u.netloc, '/', u.query, ''))


class Pipe:
    """A headless chromium driven over --remote-debugging-pipe (JSON messages ended by NUL on fds 3 and 4)."""

    def __init__(self, exe: str, profile: str, size=(1280, HEIGHT)):
        to_r, self._to_w = os.pipe()
        self._from_r, from_w = os.pipe()

        def fds():  # in the child: the pipe ends on 3 and 4, by way of high numbers so neither clobbers the other
            r, w = fcntl.fcntl(to_r, fcntl.F_DUPFD, 10), fcntl.fcntl(from_w, fcntl.F_DUPFD, 10)
            os.dup2(r, 3)
            os.dup2(w, 4)

        self.proc = subprocess.Popen(
            [exe, '--headless', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
             f'--window-size={size[0]},{size[1]}', f'--user-data-dir={profile}', '--remote-debugging-pipe',
             'about:blank'],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            pass_fds=(3, 4), preexec_fn=fds)
        os.close(to_r)
        os.close(from_w)
        os.set_blocking(self._from_r, False)
        self._buf, self._id, self.events, self.session = b'', 0, [], None

    def _read(self, deadline: float) -> dict:
        while b'\0' not in self._buf:
            if time.monotonic() > deadline:
                raise TimeoutError('chromium did not answer in time')
            try:
                chunk = os.read(self._from_r, 65536)
            except BlockingIOError:
                time.sleep(0.02)
                continue
            if not chunk:
                raise EOFError('chromium closed its pipe')
            self._buf += chunk
        msg, self._buf = self._buf.split(b'\0', 1)
        return json.loads(msg)

    def call(self, method: str, session: bool = True, **params) -> dict:
        self._id += 1
        msg = {'id': self._id, 'method': method, 'params': params}
        if session and self.session:
            msg['sessionId'] = self.session
        os.write(self._to_w, json.dumps(msg).encode() + b'\0')
        deadline = time.monotonic() + WAIT
        while True:
            got = self._read(deadline)
            if got.get('id') == self._id:
                if 'error' in got:
                    raise RuntimeError(f'{method}: {got["error"]}')
                return got.get('result', {})
            self.events.append(got)

    def wait_event(self, method: str) -> None:
        deadline = time.monotonic() + WAIT
        while True:
            if any(e.get('method') == method for e in self.events):
                self.events = [e for e in self.events if e.get('method') != method]
                return
            self.events.append(self._read(deadline))

    def settle(self, seconds: float = 0.5) -> None:
        """Let a just-loaded page settle before clicking or posting: headless chromium cancels a page's own fetches
        (net::ERR_ABORTED) now and then in the first ~200 ms after the load event. Events that come meanwhile are
        kept for wait_event."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                chunk = os.read(self._from_r, 65536)
            except BlockingIOError:
                time.sleep(0.02)
                continue
            if not chunk:
                raise EOFError('chromium closed its pipe')
            self._buf += chunk
        while b'\0' in self._buf:
            msg, self._buf = self._buf.split(b'\0', 1)
            self.events.append(json.loads(msg))

    def load(self, url: str) -> None:
        """Open url in the page, wait for its load event, then settle."""
        self.call('Page.navigate', url=url)
        self.wait_event('Page.loadEventFired')
        self.settle()

    def open(self, width: int | None = None, height: int = HEIGHT) -> None:
        """A page target to drive; at this width when given (else the window's)."""
        target = self.call('Target.createTarget', session=False, url='about:blank')['targetId']
        self.session = self.call('Target.attachToTarget', session=False, targetId=target, flatten=True)['sessionId']
        if width:
            self.call('Emulation.setDeviceMetricsOverride', width=width, height=height, deviceScaleFactor=1,
                      mobile=False)
        self.call('Page.enable')

    def value(self, expression: str):
        """What a JS expression gives in the page."""
        got = self.call('Runtime.evaluate', expression=expression, returnByValue=True, awaitPromise=True)
        return got.get('result', {}).get('value')

    def close(self) -> None:
        try:
            self.call('Browser.close', session=False)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
        os.close(self._to_w)
        os.close(self._from_r)


# in the crop's page: the element's box in page coordinates, by its selector, else None
BOX_JS = """(function (sel) {
  var e = null; try { e = document.querySelector(sel); } catch (x) {}
  if (!e) return null;
  var r = e.getBoundingClientRect();
  return {x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height};
})(%s)"""


def crop(url: str, p: dict, out: Path, exe: str | None = None) -> str:
    """Shoot the picked element's box from the page at url at the frame's width into out (a PNG); '' when done,
    else why not."""
    exe = exe or browser()
    if not exe:
        return 'no headless chromium on this machine'
    try:
        width = max(200, min(4000, int(float(p.get('width') or 390))))
    except (TypeError, ValueError):
        width = 390
    with tempfile.TemporaryDirectory(prefix='lab-pick-', ignore_cleanup_errors=True) as profile:
        pipe = Pipe(exe, profile)
        try:
            pipe.open(width)
            pipe.call('Emulation.setEmulatedMedia', features=[
                {'name': 'prefers-color-scheme', 'value': str(p.get('scheme') or 'light')}])
            pipe.call('Page.navigate', url=url)
            pipe.wait_event('Page.loadEventFired')
            time.sleep(0.5)  # for the page's first fetches to draw
            box = pipe.value(BOX_JS % json.dumps(str(p.get('selector') or '')))
            if not box:  # not found by its selector here: the box the person saw, with their scroll
                r, s = p.get('rect') or {}, p.get('scroll') or {}
                box = {'x': r.get('x', 0) + s.get('x', 0), 'y': r.get('y', 0) + s.get('y', 0),
                       'w': r.get('w', 0), 'h': r.get('h', 0)}
            x, y = max(0, float(box['x']) - PAD), max(0, float(box['y']) - PAD)
            w, h = float(box['w']) + 2 * PAD, min(MAX_CROP, float(box['h']) + 2 * PAD)
            if box['w'] <= 0 or box['h'] <= 0:
                return 'the element has no size on the page'
            shot = pipe.call('Page.captureScreenshot', format='png', captureBeyondViewport=True,
                             clip={'x': x, 'y': y, 'width': w, 'height': h, 'scale': 1})
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(base64.b64decode(shot['data']))
            return ''
        except Exception as e:  # the chip lands all the same; the prompt says why there is no crop
            return f'the crop failed: {type(e).__name__}: {e}'
        finally:
            pipe.close()


def pick(chat, p: dict, shoot=crop) -> dict:
    """A pick from the page: the chip goes in the chat, the selector, styles and crop go to the agent's next turn.
    With `term` in it the person types in the terminal: nothing is kept for a turn, and `say` is the line the page
    puts in Claude Code's prompt, naming a file with the rest."""
    name = chip_name(p)
    stamp = time.strftime('%Y%m%d-%H%M%S') + f'-{int(time.time() * 1000) % 1000:03d}'
    out = Path(chat.place()) / 'picks' / f'pick-{stamp}.png'
    if p.get('term'):
        why = shoot(page_url(chat.url), p, out) if chat.url else 'the lab URL is not known'
        shot = str(out) if not why and out.is_file() else ''
        note = out.with_suffix('.txt')
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(detail(p, name, shot, why) + '\n', encoding='utf-8')
        clean = ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', name).split())  # the page's words: no keys for a terminal
        return {'chip': name, 'selector': str(p.get('selector') or ''), 'crop': shot, 'why': why,
                'say': f'[Picked {clean}: {note}] '}
    # the chip shows at once; until the crop is taken, a turn sent meanwhile gets its coming path
    first = detail(p, name, f'{out} (still being taken)')
    with chat.lock:
        chat.taps.append(first)
    chat.add('pick', name)
    why = shoot(page_url(chat.url), p, out) if chat.url else 'the lab URL is not known'
    shot = str(out) if not why and out.is_file() else ''
    with chat.lock:
        for i, t in enumerate(chat.taps):
            if t is first:
                chat.taps[i] = detail(p, name, shot, why)
                break
    return {'chip': name, 'selector': str(p.get('selector') or ''), 'crop': shot, 'why': why}


def script() -> str:
    """The picker's style and script, for the chat page."""
    return JS.read_text(encoding='utf-8')
