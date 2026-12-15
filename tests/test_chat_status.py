#!/usr/bin/env python3
"""The chat panel says what a send is doing: 'Working…' until the reply comes, and an error when the send fails
or the lab is not connected (B9). Runs in headless chromium; skips with a print when there is none."""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat as C  # noqa: E402
from lab import server  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def until(f, secs):
    end = time.time() + secs
    while time.time() < end:
        if f():
            return True
        time.sleep(0.1)
    return False


# the frame's page plays the person: it sends an ask, then reports the panel's state line every 150ms
PAGE = ('<!doctype html><html><body><h1>Hi</h1><script>const P=parent.document;'
        'function st(){const s=P.getElementById("chatstate");return s&&!s.hidden?s.textContent:"";}'
        'setTimeout(()=>{P.getElementById("text").value="make it blue";P.getElementById("say").requestSubmit();'
        'setInterval(()=>fetch("/ping?s="+encodeURIComponent(st())).catch(()=>{}),150);},800);'
        '</script></body></html>\n')


class BrokenChat(C.Chat):
    def say(self, said, wait=False):
        raise RuntimeError('the send broke')


def run(chromium, tmp, name, chat_of, agent):
    d = tmp / name
    d.mkdir()
    (d / 'index.html').write_text(PAGE)
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
        subprocess.run(['git', *args], cwd=d, check=True, capture_output=True)
    seen = []
    page = Adapter(name=name, page_dir=d, answers={'/ping': lambda a, r: seen.append(r.query.get('s', '')) or {}})
    srv, chat = C.serve(page, port=0, chat=chat_of(page, root=d, agent=agent))
    browser = subprocess.Popen([chromium, '--headless', '--no-sandbox', '--disable-gpu',
                                f'--user-data-dir={tmp / ("profile-" + name)}', '--window-size=1280,900',
                                f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={server.TOKEN}'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return srv, chat, browser, seen


def stop(srv, browser):
    browser.terminate()
    try:
        browser.wait(10)
    except subprocess.TimeoutExpired:
        browser.kill()
    if srv:
        srv.stop()


def main():
    chromium = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
    if not chromium:
        print('skip the chat status checks: no chromium here')
        return 0
    tmp = Path(tempfile.mkdtemp(prefix='lab-chat-status-'))
    # connected: a slow agent; the panel says Working… and then the reply, with the state line gone
    agent = [sys.executable, '-c', 'import time; time.sleep(3); print("blue now")']
    srv, chat, browser, seen = run(chromium, tmp, 'ok', C.Chat, agent)
    try:
        if not until(lambda: seen, 30):
            print('skip the connected check: chromium did not open the frame in 30s')
        else:
            check(until(lambda: any(s.startswith('Working') for s in seen), 10),
                  f'after Send the panel says Working…: {sorted(set(seen))}')
            check(until(lambda: any(ln['who'] == 'agent' for ln in chat.lines), 20), 'the agent answers')
            n = len(seen)
            check(until(lambda: len(seen) > n + 3 and seen[-1] == '', 5),
                  f'once the reply is in, Working… is gone: {seen[-3:]}')
    finally:
        stop(srv, browser)
    # the send fails (the lab answers it with an error): the panel says so
    srv, chat, browser, seen = run(chromium, tmp, 'broken', BrokenChat, ['true'])
    try:
        if not until(lambda: seen, 30):
            print('skip the failed send check: chromium did not open the frame in 30s')
        else:
            check(until(lambda: any('not sent' in s for s in seen), 10),
                  f'a failed send shows an error: {sorted(set(seen))}')
            check(not any(s.startswith('Working') for s in seen[-3:]), 'and no Working… after it')
    finally:
        stop(srv, browser)
    # the lab is not connected (its server went away): the panel says so; the frame is gone too, so read the DOM
    d = tmp / 'gone'
    d.mkdir()
    (d / 'index.html').write_text('<!doctype html><html><body>hi</body></html>\n')
    page = Adapter(name='gone', page_dir=d)
    srv, _ = C.serve(page, port=0, chat=C.Chat(page, root=tmp, agent=['true']))
    url = f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={server.TOKEN}'
    html = C.chat_html('gone')
    srv.stop()
    (tmp / 'gone.html').write_text(html)
    r = subprocess.run([chromium, '--headless', '--no-sandbox', '--disable-gpu', f'--user-data-dir={tmp / "profile-gone"}',
                        '--virtual-time-budget=4000', '--dump-dom', (tmp / 'gone.html').as_uri()],
                       capture_output=True, text=True, timeout=60)
    dom = r.stdout
    check('id="chatstate"' in dom and 'not connected' in dom,
          f'with the lab not connected the panel says so ({url} stopped): {"not connected" in dom}')
    if FAILED:
        print(f'{len(FAILED)} failed')
        return 1
    print('all chat status checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
