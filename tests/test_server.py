"""F7: lab/server.py serves examples/hello's page through its adapter, with the /lab frame, the token, the reload
print, and no change to the project from a page's POST. Ported from agent-runner's tests/test_lab.py."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import server  # noqa: E402
from lab.adapter import Adapter, Answer, load  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def call(url, data=None, method=None, cookie=None):
    """(status, body text, Set-Cookie header) of a request."""
    req = urllib.request.Request(url, data=data, method=method)
    if cookie:
        req.add_header('Cookie', cookie)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode('utf-8'), r.headers.get('Set-Cookie') or ''
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8'), e.headers.get('Set-Cookie') or ''


def tree_print(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(folder.rglob('*')):
        if p.is_file() and '__pycache__' not in p.parts:
            h.update(str(p.relative_to(folder)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


T = server.TOKEN
before = tree_print(HELLO)
hello = load(HELLO)
srv = server.serve(hello, port=0)
try:
    base = f'http://127.0.0.1:{srv.server_address[1]}'

    status, page, cookie = call(f'{base}/?t={T}')
    check(status == 200 and page == (HELLO / 'page' / 'index.html').read_text(encoding='utf-8'),
          '/ serves the adapter\'s page (index.html)')
    check(cookie.startswith(f'{server.COOKIE}='), 'a right ?t sets the token cookie')
    jar = cookie.split(';')[0]

    status, body, _ = call(f'{base}/hello?t={T}')
    check(status == 200 and json.loads(body) == hello.example(), '/hello is answered by the adapter: its example data')
    status, body, _ = call(f'{base}/hello', cookie=jar)
    check(status == 200 and json.loads(body)['greeting'] == 'Hello from the lab',
          "the page's own requests get in with the cookie, no ?t")

    check(call(f'{base}/?t=wrong')[0] == 403, 'a wrong ?t gets 403')
    # B10: the default token 'lab' is no secret, so a link with no ?t (the run page's Lab link, ':8851') gets in
    check(call(f'{base}/hello')[0] == 200, 'with the default token, no token and no cookie gets in (B10)')
    r = urllib.request.Request(f'{base}/', headers={'Sec-Fetch-Dest': 'document'})
    with urllib.request.urlopen(r, timeout=10) as got:
        check(got.status == 200 and urlsplit(got.url).path == '/lab' and 'id="f"' in got.read().decode(),
              'a bare / opened as a page (the run page\'s link) lands on the /lab frame (B10)')
    # B14: over plain http on a tailnet address the browser sends no Sec-Fetch-* headers (not a secure context)
    nav = {'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8', 'Referer': 'http://runhost:8770/'}
    with urllib.request.urlopen(urllib.request.Request(f'{base}/', headers=nav), timeout=10) as got:
        check(got.status == 200 and urlsplit(got.url).path == '/lab' and 'id="f"' in got.read().decode(),
              'a bare / opened from the Tools page over plain http (no Sec-Fetch-Dest) lands on the /lab frame (B14)')
    inside = dict(nav, Referer=f'{base}/lab?t={T}')
    with urllib.request.urlopen(urllib.request.Request(f'{base}/', headers=inside), timeout=10) as got:
        check(urlsplit(got.url).path == '/' and 'id="greeting"' in got.read().decode(),
              'a bare / opened from a page of the lab itself (same host Referer) still serves the project\'s page (B14)')
    check(call(f'{base}/')[0] == 200 and 'id="greeting"' in call(f'{base}/')[1],
          '/ in the frame (not a top page) still serves the project\'s page')
    check(call(f'{base}/nope?t={T}')[0] == 404, 'a request the adapter has no answer for gets 404')
    check(call(f'{base}/../adapter.py?t={T}')[0] == 404 and call(f'{base}/%2e%2e/adapter.py?t={T}')[0] == 404,
          'no file outside the page folder is served')

    status, body, _ = call(f'{base}/hello?t={T}', data=b'{"greeting": "changed"}', method='POST')
    check(status == 404, 'a POST the adapter has no answer for gets 404')
    check(tree_print(HELLO) == before, 'the POST changed nothing in the project (examples/hello is as it was)')
    check(json.loads(call(f'{base}/hello?t={T}')[1])['greeting'] == 'Hello from the lab', 'and the page sees no change')

    status, frame, _ = call(f'{base}/lab?t={T}')
    check(status == 200, '/lab serves the frame')
    for w, px in (('phone', 390), ('tablet', 820), ('wide', 1280)):
        check(f'data-w="{w}">{w} {px}<' in frame, f'the width switch has {w} {px}')
    check(f'src="/?t={T}"' in frame, 'the frame shows / with the token')
    check(bool(call(f'{base}/lab/print', cookie=jar)[1]), 'the page print is served')
finally:
    srv.stop()

# a POST the adapter does answer: the answer comes back, the project's files stay as they are
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    shutil.copytree(HELLO / 'page', tmp / 'page')
    shutil.copy(HELLO / 'hello.json', tmp / 'hello.json')

    def save(adapter, request):
        data = adapter.example()
        data.update(request.json())
        return Answer.of_json(data, 201)

    copy = Adapter(name='copy', page_dir=tmp / 'page', example=tmp / 'hello.json',
                   answers={'/hello': lambda a, r: a.example(), ('POST', '/hello'): save, '/a b': 'spaced'})
    (tmp / 'page' / 'my file.css').write_text('h1{}', encoding='utf-8')
    (tmp / 'secret.txt').write_text('outside', encoding='utf-8')
    files = tree_print(tmp)
    srv = server.serve(copy, port=0)
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        status, body, _ = call(f'{base}/my%20file.css?t={T}')
        check(status == 200 and body == 'h1{}', 'a page file whose name needs %-encoding is served')
        check(json.loads(call(f'{base}/a%20b?t={T}')[1]) == 'spaced', 'the adapter gets the decoded path')
        check(all(call(f'{base}/{p}?t={T}')[0] == 404 for p in ('%2e%2e/secret.txt', '..%2fsecret.txt', '%00')),
              'an encoded way out of the page folder gets 404')
        req = urllib.request.Request(f'{base}/hello?t={T}', data=b'x', method='POST')
        req.add_header('Content-Length', 'nope')
        try:
            urllib.request.urlopen(req, timeout=10)
            bad = 200
        except urllib.error.HTTPError as e:
            bad = e.code
        except OSError:
            bad = None
        check(bad == 400, 'a Content-Length that is not a number gets 400')
        status, body, _ = call(f'{base}/hello?t={T}', data=b'{"greeting": "changed"}', method='POST')
        check(status == 201 and json.loads(body)['greeting'] == 'changed', "a POST gets the adapter's fake answer")
        check(json.loads(call(f'{base}/hello?t={T}')[1])['greeting'] == 'Hello from the lab' and tree_print(tmp) == files,
              'and changes nothing in the project')

        # reload: a page file changes, and the print the frame looks at changes within about a second
        first = call(f'{base}/lab/print?t={T}')[1]
        (tmp / 'page' / 'index.html').write_text('<!doctype html><h1>changed</h1>', encoding='utf-8')
        start = time.monotonic()
        now = first
        while time.monotonic() - start < 5 and now == first:
            time.sleep(0.05)
            now = call(f'{base}/lab/print?t={T}')[1]
        took = time.monotonic() - start
        check(now != first, f'a page file change is seen (after {took:.2f}s)')
        check(took < 1.0 + server.LOOK, 'within about a second')
        check('changed' in call(f'{base}/?t={T}')[1], 'and / serves the changed page')
    finally:
        srv.stop()

    srv = server.serve(copy, port=0, token='s3cret')
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        check(call(f'{base}/?t=s3cret')[0] == 200 and call(f'{base}/?t={T}')[0] == 403,
              'a lab started with another token takes that one only')
        check(call(f'{base}/hello')[0] == 403, 'with its own token, no token and no cookie gets 403')
        check(call(f'{base}/hello', cookie=f'{server.COOKIE}=wrong')[0] == 403, 'a wrong cookie gets 403')
    finally:
        srv.stop()

# in a browser: the page, opened with ?t, fills in from the adapter's answer (its fetch carries the cookie)
chromium = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
if not chromium:
    print('skip the browser check: no chromium here')
else:
    srv = server.serve(hello, port=0)
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        with tempfile.TemporaryDirectory() as prof:
            try:
                out = subprocess.run([chromium, '--headless', '--no-sandbox', '--disable-gpu', f'--user-data-dir={prof}',
                                      '--virtual-time-budget=3000', '--dump-dom', f'{base}/?t={T}'],
                                     capture_output=True, text=True, timeout=60).stdout
            except subprocess.TimeoutExpired:
                out = None
        if out is None:
            print('skip the browser check: chromium did not end in 60s')
        else:
            check('Hello from the lab</h1>' in out and '<li>three</li>' in out,
                  'in chromium the page shows the greeting and items the adapter answered')
    finally:
        srv.stop()

    # the /lab frame reloads the page by itself: after a page file changes, the page asks /hello again
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        shutil.copytree(HELLO / 'page', tmp / 'page')
        asked = []

        def counted(adapter, request):
            asked.append(time.monotonic())
            return adapter.example()

        copy = Adapter(name='copy', page_dir=tmp / 'page', example=HELLO / 'hello.json', answers={'/hello': counted})
        srv = server.serve(copy, port=0)
        browser = subprocess.Popen([chromium, '--headless', '--no-sandbox', '--disable-gpu',
                                    f'--user-data-dir={tmp / "profile"}',
                                    f'http://127.0.0.1:{srv.server_address[1]}/lab?t={T}'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and not asked:
                time.sleep(0.05)
            if not asked:
                print('skip the browser reload check: chromium did not open the frame in 30s')
            else:
                time.sleep(1.5)  # the frame has taken its first print
                n = len(asked)
                (tmp / 'page' / 'index.html').write_text(
                    (tmp / 'page' / 'index.html').read_text(encoding='utf-8') + '\n<!-- edited -->', encoding='utf-8')
                changed = time.monotonic()
                while time.monotonic() - changed < 5 and len(asked) == n:
                    time.sleep(0.05)
                took = time.monotonic() - changed
                check(len(asked) > n, f'in chromium the frame reloads the page after a file change (after {took:.2f}s)')
                check(took < 2.5, 'within about a second (2.5s allowed for a busy machine)')
        finally:
            browser.terminate()
            try:
                browser.wait(10)
            except subprocess.TimeoutExpired:
                browser.kill()
            srv.stop()

# B11: a lab started with `python3 -m lab` serves the lab code it started with; once its own code changes (a fix
# merged into its checkout) it starts again on the new code, on the same port.
import socket  # noqa: E402
with tempfile.TemporaryDirectory() as tmp:
    shutil.copytree(ROOT / 'lab', Path(tmp) / 'lab', ignore=shutil.ignore_patterns('__pycache__'))
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, '-m', 'lab', '--adapter', str(HELLO), '--port', str(port)], cwd=tmp,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        proc.stdout.readline()
        url = f'http://127.0.0.1:{port}/hello?t=bad'
        status, body, _ = call(url)
        check(status == 403 and body == 'wrong token', 'the started lab answers a wrong token')
        code = Path(tmp) / 'lab' / 'server.py'
        text = code.read_text(encoding='utf-8')
        code.write_text(text.replace("'wrong token')", "'wrong token (new code)')"), encoding='utf-8')
        body, end = '', time.monotonic() + 15
        while time.monotonic() < end and body != 'wrong token (new code)':
            time.sleep(0.2)
            try:
                status, body, _ = call(url)
            except OSError:
                pass
        check(body == 'wrong token (new code)', 'after its own code changed, the lab serves the new code (B11)')
    finally:
        proc.kill()
        proc.wait(10)

print(f'{len(FAILED)} failed' if FAILED else 'all ok')
sys.exit(1 if FAILED else 0)
