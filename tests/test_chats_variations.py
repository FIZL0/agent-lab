"""F22: the chat list (lab/chats.py) serves the open chat's variations: the routes answer for the open chat, each chat
keeps its own, and a chat opened again shows the take it showed. A fake agent writes the variation's name into the
page; the project is a throwaway git checkout of the hello example."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chats as CS  # noqa: E402
from lab import server  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
T = server.TOKEN
FAILED = []
# the fake agent: a variation writes its name into the page; a plain ask writes the words asked
AGENT = [sys.executable, '-c',
         'import re, sys; m = re.search(r"This is variation (\\w+)", sys.argv[-1]); '
         'n = m.group(1) if m else "plain"; '
         'open("page/index.html", "a").write(f"<!-- variation {n} -->\\n"); print(f"made {n}")']


def check(ok, what, detail=None):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail is not None:
            print(f'     {detail}')


def call(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8')


def git(*args, cwd):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def until(test, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if test():
            return True
        time.sleep(0.05)
    return test()


if shutil.which('git') is None:
    print('skip test_chats_variations: no git here')
    sys.exit(0)

tmp = Path(tempfile.mkdtemp(prefix='lab-chats-variations-'))
os.environ['XDG_CACHE_HOME'] = str(tmp / 'cache')
try:
    proj = tmp / 'hello'
    shutil.copytree(HELLO / 'page', proj / 'page')
    shutil.copy(HELLO / 'hello.json', proj / 'hello.json')
    git('init', '-q', cwd=proj)
    git('config', 'user.name', 't', cwd=proj)
    git('config', 'user.email', 't@t', cwd=proj)
    git('add', '-A', cwd=proj)
    git('commit', '-qm', 'base', cwd=proj)
    hello = Adapter(name='hello', page_dir=proj / 'page', example=proj / 'hello.json',
                    answers={'/hello': lambda a, r: a.example()})
    srv, chats = CS.serve(hello, port=0, chats=CS.Chats(hello, agent=AGENT))
    try:
        base, q = f'http://127.0.0.1:{srv.server_address[1]}', f'?t={T}'

        def state():
            return json.loads(call(f'{base}/lab/chat/variations{q}')[1])

        status, page = call(f'{base}/lab/chat{q}')
        check(status == 200 and 'id="chats"' in page and "bar.id='vary'" in page and 'Keep this one' in page,
              'the chat list page carries the variations toggles')
        status, got = call(f'{base}/lab/chat/variations{q}')
        check(status == 200 and json.loads(got)['items'] == [], 'GET /lab/chat/variations answers: none at first')

        first = chats.open
        status, got = call(f'{base}/lab/chat/say{q}', {'text': 'how could we make the heading look better'})
        check(status == 200 and json.loads(got).get('variations') is True,
              'the open chat takes a look-better ask as one for variations')
        check(until(lambda: len(state()['items']) == 3 and not state()['busy']), 'three variations are made',
              state())
        st = state()
        check([v['name'] for v in st['items']] == ['A', 'B', 'C'] and all(v['state'] == 'ready' for v in st['items']),
              'named A, B, C and ready', st)
        check(len(first.variations.items) == 3, "they are the open chat's variations")

        status, got = call(f'{base}/lab/chat/variations/show{q}', {'name': 'B'})
        check(status == 200 and json.loads(got)['ok'], 'POST /lab/chat/variations/show answers')
        served = call(f'{base}/{q}')[1]
        check('<!-- variation B -->' in served and '<!-- variation A -->' not in served, "the lab serves B's page")
        status, got = call(f'{base}/lab/chat/variation/A/{q}')
        check(status == 200 and '<!-- variation A -->' in got, "GET /lab/chat/variation/A/ serves A's page (Compare)")
        status, got = call(f'{base}/lab/chat/variation/A/hello{q}')
        check(status == 200 and json.loads(got) == hello.example(), "and A's page still gets the adapter's answers")

        # a new chat: no variations of its own, the project checkout served
        second = json.loads(call(f'{base}/lab/chats/new{q}', {})[1])['id']
        check(state()['items'] == [] and state()['showing'] == 'original', 'a new chat has no variations')
        check('<!-- variation' not in call(f'{base}/{q}')[1], "the new chat's page has none of the other chat's")
        check(json.loads(call(f'{base}/lab/chat/variations/show{q}', {'name': 'B'})[1])['ok'] is False,
              "the new chat cannot show the other chat's B")
        status, got = call(f'{base}/lab/chat/variations/more{q}', {})
        check(status == 200 and until(lambda: any('No variations yet' in ln['text'] for ln in chats.open.lines), 5),
              'More in a chat with no variations says so, in that chat')
        check(chats.get(second).variations.items == [] and len(first.variations.items) == 3,
              'More in the new chat made nothing, and left the first chat alone')

        # the first chat again: its variations, and the take it showed
        check(call(f'{base}/lab/chats/open{q}', {'id': first.id})[0] == 200, 'opening the first chat again')
        st = state()
        check(len(st['items']) == 3 and st['showing'] == 'B', 'its variations are back, B still shown', st)
        check('<!-- variation B -->' in call(f'{base}/{q}')[1], "the lab serves B's page again")

        status, got = call(f'{base}/lab/chat/variations/keep{q}', {'name': 'B'})
        check(status == 200 and json.loads(got)['ok'], 'POST /lab/chat/variations/keep answers', got)
        check(state()['items'] == [] and '<!-- variation B -->' in (first.worktree / 'page' / 'index.html').read_text(),
              "B's edits are the first chat's change now, and the variations are dropped")
        check(chats.get(second).worktree is None, 'the second chat was never touched')
    finally:
        srv.stop()
        for c in chats.chats:
            c.variations.join(10)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

if FAILED:
    print(f'{len(FAILED)} failed')
    sys.exit(1)
print('all ok')
