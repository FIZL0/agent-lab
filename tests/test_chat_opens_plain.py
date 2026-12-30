#!/usr/bin/env python3
"""B25: every chat in the lab chat panel opens in the chat view (messages, the box, Chat/Changes tabs), never as the
raw terminal by itself, even where Claude Code can run in a terminal; the terminal shows only after the Terminal
button. Runs in headless chromium with ttyd; skips with a print without them."""
import shutil
import subprocess
import sys
import tempfile
import time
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


class CatTerminals(C.Terminals):
    def __init__(self, *a, **k):
        super().__init__(command=['cat'])


def main():
    exe = V.browser()
    if not exe or not shutil.which('ttyd'):
        print('skip the chat-view check: no headless chromium or no ttyd here')
        return 0
    tmp = Path(tempfile.mkdtemp(prefix='lab-chat-plain-'))
    d = tmp / 'p'
    (d / 'page').mkdir(parents=True)
    (d / 'page' / 'index.html').write_text('<!doctype html><title>p</title><h1>Hi</h1>\n')
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
        subprocess.run(['git', *args], cwd=d, check=True, capture_output=True)
    C.Terminals = CatTerminals
    page = Adapter(name='p', page_dir=d / 'page')
    chats = CS.Chats(page, agent=['claude'], root=d)
    chats.new()
    srv, chats = CS.serve(page, port=0, chats=chats)
    url = f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={server.TOKEN}'
    terming = 'document.getElementById("chat").classList.contains("terming")'
    try:
        with V.Browser(exe) as b:
            b.open(1280, 900, dark=True)

            def load():
                b.go(url)
                b.js('new Promise(r=>setTimeout(r,800))')
                if not b.js('document.getElementById("chat").classList.contains("open")'):
                    b.tap('#chatb')
                b.js('new Promise(r=>setTimeout(r,3000))')
            load()
            check(not b.js(terming), 'the first chat opens in the chat view, not the terminal')
            b.js('document.getElementById("chatnew").click()')
            b.js('new Promise(r=>setTimeout(r,3000))')
            check(not b.js(terming), 'a new chat opens in the chat view, not the terminal')
            if b.js(terming):
                b.js('document.getElementById("termb").click()')
            b.js('document.getElementById("termb").click()')
            end = time.time() + 10
            while time.time() < end and not b.js(terming):
                time.sleep(0.1)
            check(b.js(terming), 'the Terminal button still shows the terminal')
            load()
            check(not b.js(terming), 'after a reload (the terminal was last shown) the chat opens in the chat view')
            b.close()
    finally:
        srv.stop()
        chats.end_terminals(True)
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
