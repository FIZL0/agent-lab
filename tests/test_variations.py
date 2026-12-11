"""F13: variations in the lab chat (lab/variations.py): an ask for a better look makes three variations, each in a lab
worktree of its own; toggling one swaps the page files the lab serves and reloads the frame; Keep this one applies only
the chosen variation to the chat's change; More makes more. A fake agent stands in for the real one."""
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

from lab import chat as C  # noqa: E402
from lab import server  # noqa: E402
from lab import variations as V  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
T = server.TOKEN
FAILED = []
# the fake agent: writes its variation's name into the page, so each variation's edit can be told apart
AGENT = [sys.executable, '-c',
         'import re, sys; n = re.search(r"This is variation (\\w+)", sys.argv[-1]).group(1); '
         'open("page/index.html", "a").write(f"<!-- variation {n} -->\\n"); '
         'open(f"page/{n}.css", "w").write("body{}\\n"); print(f"made {n}")']


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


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


def repo(at: Path) -> Path:
    git('init', '-q', cwd=at)
    git('config', 'user.name', 't', cwd=at)
    git('config', 'user.email', 't@t', cwd=at)
    git('add', '-A', cwd=at)
    git('commit', '-qm', 'base', cwd=at)
    return at


def until(test, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if test():
            return True
        time.sleep(0.05)
    return test()


check(V.wants_variations('how could we make the heading look better') and V.wants_variations('show me a few options')
      and not V.wants_variations('make the heading blue') and not V.wants_variations('how can we fix the bug'),
      'an ask for a better look wants variations; a plain one not')
check([V.name_of(i) for i in (0, 2, 25, 26)] == ['A', 'C', 'Z', 'AA'], 'variations are named A, B, C ...')
from lab import view as _view  # noqa: E402
check(_view.page_prefix('http://h:1/lab/chat/variation/B/?t=k') == '/lab/chat/variation/B'
      and _view.page_prefix('http://h:1/lab?t=k') == '' and _view.page_prefix('h:1') == ''
      and _view.page_url('http://h:1', 'k', '/x?a=1#two', '/lab/chat/variation/B') ==
      'http://h:1/lab/chat/variation/B/x?a=1&t=k#two',
      "B4: lab.view on a variation's address opens that variation's page, the person's path under it")

tmp = Path(tempfile.mkdtemp(prefix='lab-variations-'))
os.environ['XDG_CACHE_HOME'] = str(tmp / 'cache')
try:
    proj = tmp / 'hello'
    shutil.copytree(HELLO / 'page', proj / 'page')
    shutil.copy(HELLO / 'hello.json', proj / 'hello.json')
    repo(proj)
    hello = Adapter(name='hello', page_dir=proj / 'page', example=proj / 'hello.json',
                    answers={'/hello': lambda a, r: a.example()})
    srv, chat, vs = V.serve(hello, port=0, chat=C.Chat(hello, agent=AGENT))
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        status, page = call(f'{base}/lab/chat?t={T}')
        check(status == 200 and 'id="chat"' in page and "bar.id='vary'" in page and 'Keep this one' in page,
              'the chat page carries the variations toggles')
        check(json.loads(call(f'{base}/lab/chat/variations?t={T}')[1])['items'] == [], 'no variations at first')

        # an earlier plain change in the chat: every variation starts from it, and keeping one keeps it too
        chat.make_worktree()
        (chat.worktree / 'page' / 'index.html').write_text(
            (chat.worktree / 'page' / 'index.html').read_text() + '<!-- earlier -->\n')
        call(f'{base}/lab/chat/tap?t={T}', {'path': 'h1#greeting', 'label': 'Hello', 'layout': 'phone', 'width': 390})
        status, got = call(f'{base}/lab/chat/say?t={T}', {'text': 'how could we make the heading look better'})
        check(status == 200 and json.loads(got).get('variations') is True, 'the ask is taken as one for variations')
        check(until(lambda: len(vs.state()['items']) == 3 and not vs.state()['busy']), 'three variations are made')
        st = json.loads(call(f'{base}/lab/chat/variations?t={T}')[1])
        check([v['name'] for v in st['items']] == ['A', 'B', 'C'] and all(v['state'] == 'ready' for v in st['items']),
              f"named A, B, C and ready: {st['items']}")
        check(st['showing'] == 'original' and st['ask'] == 'how could we make the heading look better',
              'the frame still shows the original, and the state names the ask')
        wts = [Path(v['worktree']) for v in vs.items]
        check(len(set(wts)) == 3 and all(w != chat.worktree and w.is_dir() for w in wts),
              'each in a lab worktree of its own')
        for v in vs.items:
            text = (Path(v['worktree']) / 'page' / 'index.html').read_text()
            mine = f"<!-- variation {v['name']} -->"
            check(mine in text and text.count('<!-- variation') == 1 and '<!-- earlier -->' in text,
                  f"variation {v['name']} has its own edit only, on top of the chat's earlier change")
        said = [ln['text'] for ln in chat.lines if ln['who'] == 'agent']
        check(sorted(said) == ['Variation A: made A', 'Variation B: made B', 'Variation C: made C'],
              "each variation's answer is in the chat")
        check(any(ln['text'].startswith('Ready: A, B, C') for ln in chat.lines), 'the chat says when they are ready')
        check('h1#greeting' in vs.prompt(vs.items[0], 0, ['Tapped h1#greeting'], []) and
              'This is variation A' in vs.prompt(vs.items[0], 0, [], []), 'the prompt carries the taps and the name')
        check(chat.taps == [], 'the taps went with the variations')
        check('<!-- variation' not in (chat.worktree / 'page' / 'index.html').read_text(),
              "the chat's own page has none of them")

        # toggling: B's files are served and the frame's print changes (the /lab frame reloads on it)
        before = call(f'{base}/lab/print?t={T}')[1]
        check(json.loads(call(f'{base}/lab/chat/variations/show?t={T}', {'name': 'B'})[1])['ok'], 'show B')
        served = call(f'{base}/?t={T}')[1]
        check('<!-- variation B -->' in served and '<!-- variation A -->' not in served, "the lab serves B's page")
        check(call(f'{base}/B.css?t={T}')[0] == 200 and call(f'{base}/A.css?t={T}')[0] == 404,
              "and B's new files, not A's")
        check(until(lambda: call(f'{base}/lab/print?t={T}')[1] != before, 5), 'the frame reloads on the toggle')
        check(json.loads(call(f'{base}/hello?t={T}')[1]) == hello.example(), 'the adapter still answers the page')
        at_b = call(f'{base}/lab/print?t={T}')[1]
        call(f'{base}/lab/chat/variations/show?t={T}', {'name': 'C'})
        check('<!-- variation C -->' in call(f'{base}/?t={T}')[1], 'show C serves C')
        check(until(lambda: call(f'{base}/lab/print?t={T}')[1] != at_b, 5), 'and reloads again')
        call(f'{base}/lab/chat/variations/show?t={T}', {'name': 'original'})
        check('<!-- variation' not in call(f'{base}/?t={T}')[1] and '<!-- earlier -->' in call(f'{base}/?t={T}')[1],
              'Original serves the chat page without any variation')
        check(json.loads(call(f'{base}/lab/chat/variations/show?t={T}', {'name': 'Q'})[1])['ok'] is False,
              'no such variation: nothing changes')
        # compare: a variation beside the frame, its page's own requests answered by the adapter
        check('<!-- variation A -->' in call(f'{base}/lab/chat/variation/A/?t={T}')[1], 'Compare can show A beside')
        check(json.loads(call(f'{base}/lab/chat/variation/A/hello?t={T}')[1]) == hello.example(),
              "a variation's own requests beside the frame go to the adapter")
        check(call(f'{base}/lab/chat/variation/A/../../../hello.json?t={T}')[0] == 404 or
              'greeting' not in call(f'{base}/lab/chat/variation/A/../../../hello.json?t={T}')[1],
              'never a file outside the page folder')

        # more: three more takes on the same ask, told the earlier ones
        check(json.loads(call(f'{base}/lab/chat/variations/more?t={T}', {})[1])['ok'], 'More is taken')
        check(until(lambda: len(vs.state()['items']) == 6 and not vs.state()['busy']), 'More makes three more')
        check([v['name'] for v in vs.items[3:]] == ['D', 'E', 'F'], 'named D, E, F')
        check('A: made A' in vs.prompt(vs.items[3], 3, [], ['A: made A']), 'later takes hear of the earlier')
        # F23: each take of a set has a direction of its own, and More's set new ones, not the first set's again
        takes = [v['take'] for v in vs.items]
        check(len(set(takes)) == 6, f'six takes, six different directions: {takes}')
        prompts = [vs.prompt(v, i, [], []) for i, v in enumerate(vs.items)]
        check(all(f'Make {v["take"]};' in p for v, p in zip(vs.items, prompts)), "each prompt carries its take's direction")
        check(all(f'Make {w["take"]};' not in p for i, (v, p) in enumerate(zip(vs.items, prompts))
                  for j, w in enumerate(vs.items) if i != j), "and no other take's direction as its own")
        more = prompts[3:]
        check(all(f"{w['name']}: {w['take']}" in p for v, p in zip(vs.items[3:], more)
                  for w in vs.items[3:] if w is not v), "each of More's prompts names its siblings' directions")
        check(all(f"{v['name']}: {v['take']}" not in p for v, p in zip(vs.items[3:], more)),
              'but not its own as a sibling')
        check(all(t not in vs.items[3]['take'] for t in takes[:3]), "More's directions are not the first set's")

        # while one is still being made, nothing is kept and no second set starts
        with vs.lock:
            vs.items.append({'name': 'G', 'worktree': tmp / 'none', 'state': 'making', 'said': '', 'ask': ''})
        check(json.loads(call(f'{base}/lab/chat/variations/keep?t={T}', {'name': 'B'})[1])['ok'] is False,
              'Keep waits until every variation is made')
        check(json.loads(call(f'{base}/lab/chat/say?t={T}', {'text': 'some other looks?'})[1])['ok'] is False and
              'still at work' in chat.lines[-1]['text'] and len(vs.items) == 7, 'a second ask for variations waits too')
        with vs.lock:
            vs.items.pop()

        # keep B: only B's edit becomes the chat's change; the variations go
        call(f'{base}/lab/chat/variations/show?t={T}', {'name': 'B'})
        status, kept = call(f'{base}/lab/chat/variations/keep?t={T}', {'name': 'B'})
        kept = json.loads(kept)
        check(status == 200 and kept['ok'] and sorted(kept['files']) == ['page/B.css', 'page/index.html'],
              f"Keep this one keeps B's files: {kept}")
        mine = (chat.worktree / 'page' / 'index.html').read_text()
        check('<!-- variation B -->' in mine and '<!-- earlier -->' in mine and
              all(f'<!-- variation {n} -->' not in mine for n in 'ACDEF'), "only B's edit is in the chat's page")
        check(not (chat.worktree / 'page' / 'A.css').exists() and (chat.worktree / 'page' / 'B.css').is_file(),
              "and only B's new file")
        check(vs.state()['items'] == [] and vs.state()['showing'] == 'original' and not any(w.exists() for w in wts),
              'the variations and their worktrees are gone')
        check(Path(hello.page_dir) == chat.worktree / 'page' and '<!-- variation B -->' in call(f'{base}/?t={T}')[1],
              "the frame shows the chat's page, now with B")
        check(git('status', '--porcelain', cwd=proj) == '' and '<!-- variation' not in (proj / 'page' / 'index.html').read_text(),
              "the project's own checkout is as it was")
        check(git('log', '-1', '--format=%s', cwd=chat.worktree).strip() == 'base',
              'no snapshot commit landed on the lab branch')
        status, saved = call(f'{base}/lab/chat/keep?t={T}', {})
        saved = json.loads(saved)
        check(saved['ok'] and '<!-- variation B -->' in Path(saved['patch']).read_text(), 'Keep it then saves B as usual')

        # a plain ask while a variation is shown goes to the chat's own page
        call(f'{base}/lab/chat/say?t={T}', {'text': 'show me some options'})
        check(until(lambda: len(vs.state()['items']) == 3 and not vs.state()['busy']), 'another set of three')
        call(f'{base}/lab/chat/variations/show?t={T}', {'name': 'A'})
        status, got = call(f'{base}/lab/chat/variations/keep?t={T}', {'name': 'original'})
        check(json.loads(got)['ok'] and vs.state()['items'] == [] and chat.changed() == [],
              'keeping the original drops them and changes nothing')
    finally:
        srv.stop()

    # --- B3: the agent runs in a variation's worktree (a copy of the project, no lab in it) and can still run
    # `python3 -m lab.view`, as in the chat's own turns: its environment has the lab on PYTHONPATH
    os.environ.pop('PYTHONPATH', None)
    seer = [sys.executable, '-c', 'import lab.view; print("lab.view found")']
    vs = V.Variations(C.Chat(hello, agent=seer), count=1)
    vs.make('show me a few options', wait=True)
    check([(v['state'], v['said']) for v in vs.items] == [('ready', 'lab.view found')],
          f"the agent can import lab.view from a variation's worktree: {[v['said'][-80:] for v in vs.items]}")

    # --- B4: a variation's agent runs the lab.view command its prompt gives it, and sees its own variation's page,
    # not the chat's original one (the person's frame)
    from lab import view  # noqa: E402
    if not view.browser():
        print("skip the variation's own view check: no headless chromium here")
    else:
        # the stand-in agent: a tall coloured block of its own on the page, then a shot by the prompt's command
        painter = [sys.executable, '-c',
                   'import re, subprocess, sys; p = sys.argv[-1]; '
                   'n = re.search(r"This is variation (\\w+)", p).group(1); '
                   'u = re.search(r"python3 -m lab\\.view (\\S+) shot", p).group(1); '
                   'c = {"A": "red", "B": "blue"}.get(n, "green"); '
                   'open("page/index.html", "a").write(f"<div style=\\"height:600px;background:{c}\\">{n}</div>\\n"); '
                   'r = subprocess.run([sys.executable, "-m", "lab.view", u, "shot", "--out", "shot.png"], '
                   'capture_output=True, text=True); print(u, r.returncode, (r.stdout + r.stderr).strip()[-200:])']
        seen = tmp / 'seen'  # a project of its own: its chat's branch cannot meet the chats' above
        shutil.copytree(HELLO / 'page', seen / 'page')
        shutil.copy(HELLO / 'hello.json', seen / 'hello.json')
        repo(seen)
        own = Adapter(name='hello', page_dir=seen / 'page', example=seen / 'hello.json',
                      answers={'/hello': lambda a, r: a.example()})
        srv, chat, vs = V.serve(own, port=0, chat=C.Chat(own, agent=painter), count=2)
        try:
            base = f'http://127.0.0.1:{srv.server_address[1]}'
            call(f'{base}/lab/view/screen?t={T}', {'layout': 'phone', 'width': 390, 'height': 700, 'path': '/'})
            vs.make('show me a few options', wait=True)
            original = view.shot(chat.url, str(tmp / 'original.png'))
            first = Path(original['file']).read_bytes()
            for v in vs.items:
                shot = Path(v['worktree']) / 'shot.png'
                check(v['state'] == 'ready' and shot.is_file() and shot.read_bytes() != first,
                      f"variation {v['name']}'s screenshot shows its own page, not the original: {v['said'][-160:]}")
            check(all(v['said'].startswith(f"{base}/lab/chat/variation/{v['name']}/?t={T} ") for v in vs.items),
                  f"each variation's prompt gives lab.view its own page's address: {[v['said'][:70] for v in vs.items]}")
            told = vs.prompt(vs.items[0], 0, [], [])
            check(chat.url and chat.url not in told and 'reloads by itself' not in told
                  and "your variation's own page" in told,
                  "a variation's prompt never points it at the person's frame, nor says that frame shows its edit")
            shots = [(Path(v['worktree']) / 'shot.png') for v in vs.items]
            check(len(shots) == 2 and all(s.is_file() for s in shots) and shots[0].read_bytes() != shots[1].read_bytes(),
                  "the two variations' screenshots differ from each other")
            check(vs.state()['showing'] == V.ORIGINAL and not chat.changed(),
                  "the person's frame still shows the original, its page unchanged")
        finally:
            srv.stop()
            vs.drop()

    # --- B6: a page that loads its files by absolute paths (/style.css): a variation's page gets the variation's
    # file, not the original's, so its agent's lab.view shot and Compare show the variation's edit
    styled = tmp / 'styled'
    (styled / 'page').mkdir(parents=True)
    (styled / 'page' / 'index.html').write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="/style.css"></head>'
        '<body><h1>Hi</h1><style>h1{background:url(/dot.png)}</style></body></html>\n')
    (styled / 'page' / 'style.css').write_text('body{background:#ffffff;height:2000px}\n')
    repo(styled)
    recolour = [sys.executable, '-c', 'open("page/style.css", "w").write("body{background:#ff0000;height:2000px}\\n"); '
                                      'print("red")']
    plain = Adapter(name='styled', page_dir=styled / 'page', answers={})
    srv, chat, vs = V.serve(plain, port=0, chat=C.Chat(plain, agent=recolour), count=1)
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        vs.make('show me a few options', wait=True)
        check([v['state'] for v in vs.items] == ['ready'], 'B6: the variation is made')
        page = call(f'{base}/lab/chat/variation/A/?t={T}')[1]
        check('href="/lab/chat/variation/A/style.css"' in page and 'url(/lab/chat/variation/A/dot.png)' in page,
              f"B6: a variation's page loads its absolute-path files from the variation: {page[:160]!r}")
        check('#ff0000' in call(f'{base}/lab/chat/variation/A/style.css?t={T}')[1]
              and '#ffffff' in call(f'{base}/style.css?t={T}')[1],
              "B6: there it gets the variation's /style.css; the frame keeps the original's")
        check('href="/style.css"' in call(f'{base}/?t={T}')[1], "B6: the person's frame page is served as it is")
        got = V.under_variation(b'<img srcset="/a.png 1x, /b.png 2x" data-src="/c.png" src="//cdn/x.png">'
                                b'<script type="module">import x from "/x.js"; import("/y.js"); '
                                b'fetch("/lab/view/screen")</script>', 'A').decode()
        check('srcset="/lab/chat/variation/A/a.png 1x, /lab/chat/variation/A/b.png 2x"' in got
              and 'from "/lab/chat/variation/A/x.js"' in got and 'import("/lab/chat/variation/A/y.js")' in got
              and 'src="//cdn/x.png"' in got and 'fetch("/lab/view/screen")' in got,
              f'B6: srcset and module imports too; never //host nor /lab/ routes: {got}')
        from lab import view  # noqa: E402
        if not view.browser():
            print("skip B6's screenshot check: no headless chromium here")
        else:
            first = Path(view.shot(chat.url, str(tmp / 'styled-original.png'))['file']).read_bytes()
            mine = Path(view.shot(vs.view_url('A'), str(tmp / 'styled-A.png'))['file']).read_bytes()
            check(first != mine, "B6: the variation's lab.view shot differs from the original's")
    finally:
        srv.stop()
        vs.drop()

    # --- B7: a variation started before the person's frame reports its screen: every lab.view command in its prompt
    # names the variation's own page address, also one the person's ask wrote without it (as in T19's real run,
    # where variation A said the command it was given errors without a page address)
    import re  # noqa: E402
    quiet = tmp / 'quiet'
    shutil.copytree(HELLO / 'page', quiet / 'page')
    repo(quiet)
    early = Adapter(name='quiet', page_dir=quiet / 'page', answers={})
    srv, chat, vs = V.serve(early, port=0, chat=C.Chat(early, agent=[sys.executable, '-c', 'print("ok")']), count=1)
    try:
        ask = ('Show me a few variations of the heading. After your edit, take a screenshot of my screen with '
               'python3 -m lab.view shot --out shot.png and look at it; `python3 -m lab.view record --tap h1` too.')
        check(not chat.view.screen.get()['seen'], 'B7: no screen reported yet')
        vs.make(ask, wait=True)
        told = vs.prompt(vs.items[0], 0, [], [])
        own = vs.view_url('A')
        after = re.findall(r'python3 -m lab\.view (\S+)', told)
        check(own in told and after and all(a == own for a in after),
              f"B7: every lab.view command in the variation's prompt names its own page address: {after}")
        check('python3 -m lab.view shot --out shot.png' not in told and f'lab.view {own} shot --out shot.png' in told,
              "B7: the ask's own lab.view command gets the variation's address")
    finally:
        srv.stop()
        vs.drop()

    # --- in chromium: the chat page's toggle swaps the frame's page
    chromium = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
    if not chromium:
        print('skip the browser toggle check: no chromium here')
    else:
        web = tmp / 'web'
        (web / 'page').mkdir(parents=True)
        # once loaded (the variation's mark comes after </html>), the page says which variation it is, then plays the
        # person and taps the B toggle once
        (web / 'page' / 'index.html').write_text(
            '<!doctype html><html><body><h1>Hi</h1><script>onload=()=>{'
            'const m=[...new XMLSerializer().serializeToString(document).matchAll(/variation (\\w)/g)].map(x=>x[1]);'
            'fetch("/ping?is="+(m.length?m[m.length-1]:"original"));'
            'const P=parent.document;(function tryB(){if(sessionStorage.tapped)return;'
            'const b=[...P.querySelectorAll("#vary button")].find(x=>x.textContent==="B"&&!x.disabled);'
            'if(b){sessionStorage.tapped=1;b.click();}else setTimeout(tryB,200);})();'
            # shown as B, it taps Compare once: the original opens in a second frame beside
            'if(m[m.length-1]==="B"&&!sessionStorage.compared){sessionStorage.compared=1;'
            '[...P.querySelectorAll("#vary button")].find(x=>x.textContent==="Compare").click();}};'
            '</script></body></html>\n')
        repo(web)
        pinged = []
        page = Adapter(name='web', page_dir=web / 'page',
                       answers={'/ping': lambda a, r: pinged.append(r.query.get('is')) or {}})
        srv, chat, vs = V.serve(page, port=0, chat=C.Chat(page, agent=AGENT))
        vs.make('how could it look better', wait=True)
        browser = subprocess.Popen([chromium, '--headless', '--no-sandbox', '--disable-gpu',
                                    f'--user-data-dir={tmp / "profile"}', '--window-size=1280,900',
                                    f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={T}'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if not until(lambda: pinged, 30):
                print('skip the browser toggle check: chromium did not open the frame in 30s')
            else:
                check(pinged[0] == 'original', f'the frame opens on the original: {pinged[:1]}')
                check(until(lambda: 'B' in pinged, 20), f'tapping the B toggle reloads the frame with B: {pinged}')
                check(vs.state()['showing'] == 'B', 'and the lab shows B')
                at = pinged.index('B') if 'B' in pinged else len(pinged)
                check(until(lambda: 'original' in pinged[at:], 20),
                      f'Compare opens the original beside B, its requests answered by the adapter: {pinged}')
        finally:
            browser.terminate()
            try:
                browser.wait(10)
            except subprocess.TimeoutExpired:
                browser.kill()
            srv.stop()

    # --- `python3 -m lab.variations` serves the chat with its variations (since F20, `python3 -m lab --chat` starts
    # the chat list, which has no variations yet: F22)
    proc = subprocess.Popen([sys.executable, '-m', 'lab.variations', '--adapter', str(HELLO), '--port', '0'],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        line = proc.stdout.readline().strip()  # its first line is the URL (the process ends on a failure)
        url = line[len('lab chat: '):] if line.startswith('lab chat: ') else ''
        status, page = call(url) if url else (0, line)
        check(status == 200 and "bar.id='vary'" in page, f'python3 -m lab.variations has the variations: {line!r}')
        # B2: and the agent's view of the person's screen (lab/view.py): the page carries view.js, /lab/view answers
        check('/lab/view.js' in page, 'python3 -m lab.variations: the chat page carries the view script')
        at = url.split('/lab/chat?')[0] if url else ''
        status, got = call(f'{at}/lab/view/screen?t={T}') if at else (0, '')
        check(status == 200 and got.startswith('{'), f'python3 -m lab.variations: /lab/view/screen answers: {status}')
        status, got = call(f'{at}/lab/view/screen?t={T}', {'layout': 'phone', 'width': 390}) if at else (0, '')
        check(status == 200, f'python3 -m lab.variations: the page can report its screen: {status} {got[:80]}')
    finally:
        proc.terminate()
        proc.wait(10)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f'{len(FAILED)} failed' if FAILED else 'all ok')
sys.exit(1 if FAILED else 0)
