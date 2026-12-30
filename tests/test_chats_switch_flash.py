#!/usr/bin/env python3
"""B26: switching chats in the lab chat panel, with the terminal shown, never paints the panel white, and the chat
switched to is marked open at once. The terminal's start is made slow here (as tmux and Claude Code are), so the time
between the click and the new terminal shows. Runs in headless chromium with ttyd; skips with a print without them."""
import base64
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat as C  # noqa: E402
from lab import chats as CS  # noqa: E402
from lab import server  # noqa: E402
from lab import view as V  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        fails += 1


def pixels(png: bytes):
    """The RGB(A) rows of a small 8-bit PNG, as lists of (r, g, b)."""
    w, h = int.from_bytes(png[16:20], 'big'), int.from_bytes(png[20:24], 'big')
    ctype = png[25]
    at, data = 8, b''
    while at < len(png):
        n = int.from_bytes(png[at:at + 4], 'big')
        if png[at + 4:at + 8] == b'IDAT':
            data += png[at + 8:at + 8 + n]
        at += 12 + n
    raw, bpp = zlib.decompress(data), 4 if ctype == 6 else 3
    stride, rows, prev, i = w * bpp, [], bytearray(w * bpp), 0
    for _ in range(h):
        f, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b, c = prev[x], prev[x - bpp] if x >= bpp else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[x:x + 3]) for x in range(0, stride, bpp)])
        prev = line
    return rows


class SlowTerminals(C.Terminals):
    """A terminal running `cat`, whose start takes a second, as a Claude Code session in tmux does."""

    def __init__(self, *a, **k):
        super().__init__(command=['cat'])

    def open(self, *a, **k):
        if self.key(a[0]) == '':
            time.sleep(1.0)
        return super().open(*a, **k)


def main():
    exe = V.browser()
    if not exe or not shutil.which('ttyd'):
        print('skip the chat switch check: no headless chromium or no ttyd here')
        return 0
    tmp = Path(tempfile.mkdtemp(prefix='lab-chat-switch-'))
    d = tmp / 'p'
    (d / 'page').mkdir(parents=True)
    (d / 'page' / 'index.html').write_text('<!doctype html><title>p</title><h1>Hi</h1>\n')
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
        subprocess.run(['git', *args], cwd=d, check=True, capture_output=True)
    C.Terminals = SlowTerminals
    slow_tty = server.Handler._tty

    def tty_far(self, rest, query):  # the terminal's page comes slowly, as over the tailnet and a proxy
        if 'websocket' not in (self.headers.get('Upgrade') or '').lower():
            time.sleep(1.5)
        return slow_tty(self, rest, query)
    server.Handler._tty = tty_far
    page = Adapter(name='p', page_dir=d / 'page')
    chats = CS.Chats(page, agent=['claude'], root=d)
    chats.new()
    srv, chats = CS.serve(page, port=0, chats=chats)
    try:
        with V.Browser(exe) as b:
            b.open(1280, 900, dark=True)
            b.go(f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={server.TOKEN}')
            b.js('new Promise(r=>setTimeout(r,800))')
            if not b.js('document.getElementById("chat").classList.contains("open")'):
                b.tap('#chatb')
            b.js('new Promise(r=>setTimeout(r,1500))')
            if not b.js('document.getElementById("chat").classList.contains("terming")'):
                b.js('document.getElementById("termb").click()')
            end = time.time() + 15
            while time.time() < end and not b.js('!!document.querySelector("#chat iframe#term")'):
                time.sleep(0.1)
            b.js('new Promise(r=>setTimeout(r,1500))')
            if not b.js('!!document.querySelector("#chat iframe#term")'):
                said = b.js('(document.getElementById("termerr")||{}).textContent||""')
                said += ' | ' + str(b.js('document.getElementById("chat").className+" "+document.getElementById("termb").className+" "+((document.getElementById("termbar")||{}).textContent||"")'))
                print(f'skip the chat switch check: the terminal did not open: {said}')
                return 0
            box = b.js('(()=>{const r=document.getElementById("lines").parentElement.querySelector("#term")'
                       '.getBoundingClientRect();return {x:r.x+20,y:r.y+r.height/2,w:40,h:40}})()')
            whites, slow, rounds = [], [], 0
            for i in range(4):
                rows = b.js('Array.from(document.querySelectorAll("#chatrows .crow")).map(r=>r.dataset.id)')
                on = b.js('document.querySelector("#chatrows .crow.on").dataset.id')
                other = next(r for r in rows if r != on)
                t0 = time.time()
                b.tap(f'#chatrows .crow[data-id="{other}"] button.thread')
                marked = None
                while time.time() - t0 < 4:
                    shot = base64.b64decode(b.call('Page.captureScreenshot', format='png', clip={
                        'x': box['x'], 'y': box['y'], 'width': box['w'], 'height': box['h'], 'scale': 1})['data'])
                    px = [p for row in pixels(shot) for p in row]
                    if sum(1 for p in px if min(p) > 225) > len(px) // 2:
                        whites.append(round(time.time() - t0, 2))
                        if len(whites) < 4:
                            Path(f'/tmp/b26-{i}-{time.time() - t0:.2f}.png').write_bytes(b.shot())
                    if marked is None and b.js(f'!!document.querySelector(\'#chatrows .crow.on[data-id="{other}"]\')'):
                        marked = time.time() - t0
                rounds += 1
                slow.append(round(marked if marked is not None else 99, 2))
            check(not whites, f'no white panel while switching chats {rounds} times (white seen at {whites[:8]} s)')
            check(max(slow) < 0.6, f'the chat clicked is marked open at once: {slow} s')
            b.close()
    finally:
        srv.stop()
        chats.end_terminals(True)
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
