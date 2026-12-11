"""F15: several chats in the lab chat's sidebar (lab/chats.py): two chats keep separate lines and worktrees, and
switching chats switches the served page. A fake agent edits the page; the project is a throwaway git checkout."""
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
sys.path.insert(0, str(ROOT / 'tests'))

from lab import chats as CS  # noqa: E402
from lab import server  # noqa: E402
from lab.adapter import Adapter  # noqa: E402
from test_shots import Pipe, browser  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
T = server.TOKEN
FAILED = []


def check(ok, what, detail=None):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail is not None:
            print(f'     {detail}')


# What the lab chat page shows: the chat rows, which one is marked open, the frame's page source and the chat lines.
SEEN_JS = """JSON.stringify((function () {
  var rows = [].slice.call(document.querySelectorAll('#chatrows button')), d = document.getElementById('f').contentDocument;
  return {rows: rows.length, open: rows.findIndex(function (b) { return b.classList.contains('on'); }),
          frame: d ? new XMLSerializer().serializeToString(d) : '',  /* the fake agent's comment is after </html> */
          lines: document.getElementById('lines').innerText};
})())"""
ROW_JS = "document.querySelectorAll('#chatrows button')[%d].click()"
# Logs each POST the page sends and how it ended: now and then the browser fails one with "Failed to fetch" (a
# kept-alive connection closed under it), which the list sends again; the log says so when a check fails.
LOG_POSTS_JS = """window.labPosts = []; (function (sent) { post = function (u, b) {
  labPosts.push(u + ' ' + JSON.stringify(b));
  return sent(u, b).then(function (r) { labPosts.push(r.status); return r; },
                         function (e) { labPosts.push('failed: ' + e); throw e; }); }; })(post)"""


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


def until(test, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if test():
            return True
        time.sleep(0.05)
    return test()


if shutil.which('git') is None:
    print('skip test_chats: no git here')
    sys.exit(0)

tmp = Path(tempfile.mkdtemp(prefix='lab-chats-'))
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
    # the fake agent writes the words it was asked into the page, so each chat's worktree has its own page
    agent = [sys.executable, '-c',
             'import sys; ask = sys.argv[1].split("They ask: ")[1].split("\\n")[0]; '
             'open("page/index.html", "a").write("\\n<!-- " + ask + " -->\\n"); print("wrote " + ask)']
    chats = CS.Chats(hello, agent=agent)
    srv, chats = CS.serve(hello, port=0, chats=chats)
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        status, page = call(f'{base}/lab/chat?t={T}')
        check(status == 200 and 'id="chats"' in page and 'title="New chat"' in page and 'id="lines"' in page,
              'the lab chat page has the chat list, with New chat, above the chat lines')
        check(page.index('id="chats"') < page.index('id="lines"') and page.count('<aside id="chat"') == 1,
              'the list sits in the one chat sidebar, which is the lab chat as it was')
        q = f'?t={T}'
        listing = json.loads(call(f'{base}/lab/chats{q}')[1])
        check(len(listing) == 1 and listing[0]['open'] and listing[0]['name'] == 'New chat',
              'the lab starts with one open chat, named New chat')
        first = listing[0]['id']

        call(f'{base}/lab/chat/say{q}', {'text': 'make it red'})
        one = chats.get(first)
        check(until(lambda: one.lines and one.lines[-1]['who'] == 'agent'), "the first chat's agent answers")
        check(one.worktree is not None and one.branch.startswith('lab/'), 'the first chat works in a lab worktree')
        check(until(lambda: 'make it red' in call(f'{base}/{q}')[1]), "the lab serves the first chat's worktree")

        got = json.loads(call(f'{base}/lab/chats/new{q}', {})[1])
        second = got['id']
        check(second != first, 'New chat makes another chat')
        listing = json.loads(call(f'{base}/lab/chats{q}')[1])
        check([c['open'] for c in listing] == [False, True], 'the new chat is the open one')
        check(listing[0]['name'] == 'make it red', 'a chat is named by the first thing said in it')
        check(json.loads(call(f'{base}/lab/chat/lines{q}')[1]) == [], 'the new chat has no lines of its own yet')
        check('make it red' not in call(f'{base}/{q}')[1],
              'a chat with no worktree yet shows the project checkout, not the other chat\'s change')

        call(f'{base}/lab/chat/say{q}', {'text': 'make it blue'})
        two = chats.get(second)
        check(until(lambda: two.lines and two.lines[-1]['who'] == 'agent'), "the second chat's agent answers")
        check(two.worktree is not None and two.worktree != one.worktree and two.branch != one.branch,
              'the two chats have separate worktrees on separate branches')
        check(until(lambda: 'make it blue' in call(f'{base}/{q}')[1]), "the lab serves the second chat's worktree")
        check('make it red' not in call(f'{base}/{q}')[1], "the second chat's page has not the first chat's change")
        status, said = call(f'{base}/hello{q}')
        check(status == 200 and json.loads(said) == json.loads((proj / 'hello.json').read_text()),
              "the open chat's page still gets the adapter's example answers")
        texts = [ln['text'] for ln in json.loads(call(f'{base}/lab/chat/lines{q}')[1])]
        check('make it blue' in texts and 'make it red' not in texts, 'the open chat shows only its own lines')

        check(call(f'{base}/lab/chats/open{q}', {'id': first})[0] == 200, 'opening the first chat again')
        served = call(f'{base}/{q}')[1]
        check('make it red' in served and 'make it blue' not in served, 'switching chats switches the served page')
        texts = [ln['text'] for ln in json.loads(call(f'{base}/lab/chat/lines{q}')[1])]
        check('make it red' in texts and 'make it blue' not in texts, "switching chats switches the lines shown")

        # an agent at work in a chat that is not open does not take the page over
        before = chats.adapter.page_dir
        three = chats.new()
        chats.switch(first)
        three.say('make it green', wait=True)
        check(three.worktree is not None and chats.adapter.page_dir == before,
              'a chat that is not open makes its worktree without switching the served page')
        check('make it green' in (three.worktree / 'page' / 'index.html').read_text(),
              'its edit waits in its own worktree')

        check(call(f'{base}/lab/chats/open{q}', {'id': 'nope'})[0] == 404, 'opening a chat that is not there: 404')
        check(call(f'{base}/lab/chats/open{q}')[0] == 405, 'the list changes only by POST')
        check(call(f'{base}/lab/chats/open{q}', {'id': first})[0] == 200 and
              call(f'{base}/lab/chat/keep{q}', {})[0] == 200 and
              'make it red' in git('log', '-1', '--format=%s', cwd=one.worktree),
              "Keep it keeps the open chat's change on its own branch")

        # --- in a headless browser: clicking a chat row and + Chat switches the page in the frame and the lines
        exe = browser()
        if not exe:
            print('no headless chromium here: the click check in the browser is skipped')
        else:
            with tempfile.TemporaryDirectory(prefix='lab-chats-profile-', ignore_cleanup_errors=True) as profile:
                pipe = Pipe(exe, profile)
                try:
                    pipe.open(1280)
                    pipe.call('Page.navigate', url=f'{base}/lab/chat{q}')
                    pipe.wait_event('Page.loadEventFired')

                    def seen():
                        got = pipe.call('Runtime.evaluate', returnByValue=True, expression=SEEN_JS)['result']
                        return json.loads(got.get('value') or '{}')

                    def click(js):
                        pipe.call('Runtime.evaluate', expression=js)

                    def shows(rows, frame_has, frame_lacks, lines_has, lines_lacks):
                        def ok():
                            s = seen()
                            return (s.get('rows') == rows and all(w in s.get('frame', '') for w in frame_has) and
                                    not any(w in s.get('frame', '') for w in frame_lacks) and
                                    all(w in s.get('lines', '') for w in lines_has) and
                                    not any(w in s.get('lines', '') for w in lines_lacks))
                        return until(ok, 15)

                    check(shows(3, ['make it red'], ['make it blue'], ['make it red'], ['make it blue']),
                          'browser: three chats listed, the open one\'s page and lines shown', seen())
                    click(LOG_POSTS_JS)

                    def posts():
                        return pipe.call('Runtime.evaluate', returnByValue=True,
                                         expression='JSON.stringify(window.labPosts)')['result'].get('value')

                    click(ROW_JS % 1)
                    check(shows(3, ['make it blue'], ['make it red'], ['make it blue'], ['make it red']),
                          'browser: clicking the second chat shows its page and its lines', (seen(), posts()))
                    click("document.getElementById('chatnew').click()")
                    check(shows(4, ['Hello'], ['make it red', 'make it blue'], [], ['make it red', 'make it blue']),
                          'browser: + Chat adds a chat and shows the project page with no lines', (seen(), posts()))
                    check(seen().get('open') == 3, 'browser: the new chat is the one marked open', seen())
                    click(ROW_JS % 0)
                    check(shows(4, ['make it red'], ['make it blue'], ['make it red'], ['make it blue']),
                          'browser: clicking the first chat brings its page and lines back', (seen(), posts()))
                    failed = sum('failed' in str(x) for x in json.loads(posts() or '[]'))
                    print(f'note: {failed} POST(s) failed in the browser and were sent again' if failed else
                          'note: no POST failed in the browser')
                finally:
                    pipe.close()
    finally:
        srv.stop()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

if FAILED:
    print(f'{len(FAILED)} failed')
    sys.exit(1)
print('all ok')
