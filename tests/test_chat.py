"""F9: the lab chat (lab/chat.py): a tap goes into the chat with the element and the width; say sends it to an agent
(a fake one here) working in a lab worktree of the project, whose edit reloads the page; Keep it commits on the lab
branch, saves a patch, and files a task only through the adapter's hook (agent-runner's: `run plan add`).
Ported from agent-runner's tests/test_lab_chat.py."""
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
from lab.adapter import Adapter, load  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
T = server.TOKEN
FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def call(url, body=None, raw=None):
    """(status, body text) of a GET, or of a POST when body (JSON) or raw (bytes) is given."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8')


def git(*args, cwd):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def repo(at: Path) -> Path:
    """A git checkout of what is at `at`, committed."""
    git('init', '-q', cwd=at)
    git('config', 'user.name', 't', cwd=at)
    git('config', 'user.email', 't@t', cwd=at)
    git('add', '-A', cwd=at)
    git('commit', '-qm', 'base', cwd=at)
    return at


def until(test, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if test():
            return True
        time.sleep(0.05)
    return test()


check(C.tap_line({'path': 'nav > button.on', 'text': ' Needs\n you ', 'rect': {'x': 1, 'y': 2, 'w': 30, 'h': 20},
                  'width': 390}) == 'Tapped nav > button.on "Needs you" at 1,2 30x20, page width 390px',
      'a tap line says where and the width')
check(C.plain_tap({'label': 'Send', 'part': 'Needs you', 'layout': 'phone', 'width': 390}) ==
      'Tapped: "Send" on the Phone layout of Needs you', 'a tap in plain words: what, which layout, which part')
check(C.plain_tap({'label': 'Needs you', 'part': 'Needs you', 'layout': 'phone'}) == 'Tapped: Phone layout of Needs you',
      'a tap on the part itself names it once')
check(C.plain_tap({'label': 'Go', 'width': 1200}) == 'Tapped: "Go" on the Wide layout',
      'with no layout said, the nearest lab width names it')
check(C.plain_tap({}) == 'Tapped: the page', 'a tap with nothing known still reads as words')
check('>' not in C.plain_tap({'label': 'x', 'part': 'y', 'layout': 'tablet', 'path': 'nav > b'}),
      'the plain line has no selector in it')

# --- the look: agent-runner's tokens from its install, dark over light, under the sidebar's own selector
from lab import chat_style as S  # noqa: E402
fake_ar = Path(tempfile.mkdtemp(prefix='lab-ar-'))
(fake_ar / 'page').mkdir()
(fake_ar / 'page' / '010-shared.css').write_text(
    ':root{\n  --bg:#fafafa; --accent:#c96442; --sans:"Inter",sans-serif;\n}\n'
    '@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#111}}\n'
    ':root[data-theme="dark"]{\n  --bg:#262624; --accent:#d97757; color-scheme:dark}\n')
css = fake_ar / 'page' / '010-shared.css'
rule = S.tokens(css)
check(rule.startswith('#chat,#chatb{') and '--sans:"Inter",sans-serif' in rule, "the tokens come from the file")
check(rule.index('--bg:#fafafa') < rule.index('--bg:#262624') and '--bg:#111' not in rule,
      'its dark theme goes over its light one (always dark)')
check(S.tokens(fake_ar / 'none') == S.tokens(None) == '#chat,#chatb{' + S.FALLBACK + '}',
      'with no file, the stand-in tokens')
check('--accent:#d97757' in C.chat_html('x', style=css), 'the chat page carries those tokens')


class Styled:
    def __init__(self, hook):
        self.chat_style = hook


check(S.style_file(Styled(lambda: css)) == css and S.style_file(object()) is None and
      S.style_file(Styled(lambda: 1 / 0)) is None, "the file is the adapter's chat_style(), none when it has none or fails")
real = S.style_file(load(ROOT / 'adapters' / 'agent_runner'))
if real is None:
    print("skip the agent-runner tokens check: no agent-runner install or checkout here")
else:
    check('--surface:' in S.tokens(real) and '--serif:' in S.tokens(real) and S.FALLBACK not in S.tokens(real),
          f"agent-runner's adapter gives its own tokens, from {real}")
shutil.rmtree(fake_ar, ignore_errors=True)

tmp = Path(tempfile.mkdtemp(prefix='lab-chat-'))
os.environ['XDG_CACHE_HOME'] = str(tmp / 'cache')  # the default place for lab worktrees and patches
try:
    # --- the hello project in a git checkout of its own: a core adapter with no chat hooks
    proj = tmp / 'hello'
    shutil.copytree(HELLO / 'page', proj / 'page')
    shutil.copy(HELLO / 'hello.json', proj / 'hello.json')
    repo(proj)
    hello = Adapter(name='hello', page_dir=proj / 'page', example=proj / 'hello.json',
                    answers={'/hello': lambda a, r: a.example()})
    agent = [sys.executable, '-c', 'open("page/index.html", "a").write("\\n<!-- lab -->\\n"); print("made it blue")']
    chat = C.Chat(hello, agent=agent)
    srv, chat = C.serve(hello, port=0, chat=chat)
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        check(call(f'{base}/lab/chat')[0] == 200, 'the default token is no secret: the chat page opens without it (B10)')
        status, page = call(f'{base}/lab/chat?t={T}')
        check(status == 200, '/lab/chat serves the chat page')
        for bit in ('id="f"', 'id="chat"', 'id="keepall"', 'id="tabchanges"', 'data-w="phone"', f'src="/?t={T}"',
                    'id="mic"', 'SpeechRecognition', "id='chatb'", 'window.innerWidth>=760', '#chat,#chatb{'):
            check(bit in page, f'the chat page has {bit}')
        check('/*CHAT_TOKENS*/' not in page, 'the tokens are put in')
        check('<body><div id="lab"><nav>' in page and '</main></div><script>' in page,
              'the frame is wrapped beside the chat pane')
        status, said = call(f'{base}/lab/chat/tap?t={T}', {'path': 'main > h1#hi', 'text': 'Hello', 'label': 'Hello',
                                                          'part': 'Greeting', 'layout': 'phone',
                                                          'rect': {'x': 0, 'y': 40, 'w': 390, 'h': 24}, 'width': 390})
        said = json.loads(said)
        check(said['line'] == 'Tapped: "Hello" on the Phone layout of Greeting', 'the tap answers in plain words')
        lines = json.loads(call(f'{base}/lab/chat/lines?t={T}')[1])
        check(lines[-1]['who'] == 'tap' and lines[-1]['text'] == said['line'] and
              'h1#hi' not in json.dumps(lines), 'the chat shows the plain line, no selector')
        check('main > h1#hi' in chat.prompt('x') and 'page width 390px' in chat.prompt('x') and
              'Phone layout of Greeting' in chat.prompt('x') and 'only files under page/' in chat.prompt('x'),
              "the agent's prompt carries the selector detail, the plain words and the page folder")
        asked = chat.prompt('x', ['Tapped main > h1#greeting "Hello" at 0,40 390x24, page width 390px',
                                  'Picked the title: selector `body > h1`, 390x24 px at 0,0 on a 390 px wide page'])
        check('h1#greeting -> page/index.html:12' in asked and 'body > h1 -> page/index.html:12' in asked,
              "the prompt names each tapped element's source file and line (by id, else by tag)")
        check("The page's files:\n  page/index.html (" in asked, "the prompt carries a short map of the page's files")
        check('without searching' in asked and 'screenshot only when' in asked,
              'the prompt says to edit at once and take a screenshot only when needed')
        check('main > h1#hi -> not found' in chat.prompt('x'), 'a selector with no source line says so')
        check(chat.url == f'{base}/lab?t={T}', 'the chat knows its lab URL')
        asked = chat.prompt('take a shot: python3 -m lab.view shot, then `python3 -m lab.view record --tap h1`')
        views = asked.split('python3 -m lab.view ')[1:]
        check(len(views) >= 2 and all(v.startswith(chat.url + ' ') for v in views),
              "a lab.view command the person's ask wrote with no page address gets the lab's address")
        sleep_tool = C.SLEEP
        C.SLEEP = tmp / 'no-sleep.py'
        check('lab.sleep' not in chat.prompt('x'), 'with no lab/sleep.py the prompt names no sleep tool')
        C.SLEEP = sleep_tool
        lab = f'{base} --token {T}'
        check(f'python3 -m lab.sleep {lab} --seconds 300 --kind lock|tab [--real S]' in chat.prompt('x') and
              f'python3 -m lab.sleep {lab} --wake' in chat.prompt('x'),
              'with lab/sleep.py the prompt tells the agent how to put the page to sleep and wake it')
        if not C.SLEEP.is_file():
            print('skip: lab/sleep.py is not here, so the sleep line is not run against it')
        else:  # run the prompt's own lines with the real lab/sleep.py, as the agent would
            said = chat.prompt('x')
            go = said.split('`python3 -m lab.sleep ', 1)[1].split('`', 1)[0].replace('lock|tab [--real S]', 'tab --real 30')
            wake = said.rsplit('`python3 -m lab.sleep ', 1)[1].split('`', 1)[0]
            ran = subprocess.run([sys.executable, '-m', 'lab.sleep', *go.split()], cwd=ROOT, capture_output=True, text=True)
            check(ran.returncode == 0 and json.loads(ran.stdout).get('asleep') is True,
                  f'the sleep line puts the page to sleep with the real lab/sleep.py ({ran.stderr.strip()})')
            state = json.loads(call(f'{base}/lab/sleep?t={T}')[1])
            check(state.get('asleep') is True and state.get('kind') == 'tab', 'the lab says the page is asleep')
            ran = subprocess.run([sys.executable, '-m', 'lab.sleep', *wake.split()], cwd=ROOT, capture_output=True, text=True)
            check(ran.returncode == 0 and json.loads(ran.stdout).get('asleep') is False,
                  f'the wake line wakes the page with the real lab/sleep.py ({ran.stderr.strip()})')
        check(call(f'{base}/lab/chat/say?t={T}')[0] == 405, 'say wants a POST')
        check(call(f'{base}/lab/chat/say?t={T}', raw=b'{nope')[0] == 400, 'say wants JSON')

        first = call(f'{base}/lab/print?t={T}')[1]
        check(call(f'{base}/lab/chat/say?t={T}', {'text': 'make the heading blue'})[0] == 200, 'say is taken')
        check(until(lambda: chat.lines[-1]['who'] == 'agent'), 'the agent answers')
        check(chat.lines[-1]['text'] == 'made it blue', "the agent's answer is in the chat")
        wt = chat.worktree
        check(wt is not None and git('rev-parse', '--abbrev-ref', 'HEAD', cwd=wt).strip().startswith('lab/'),
              'the agent worked in a lab worktree on a lab/* branch')
        place = tmp / 'cache' / 'agent-lab'
        check(wt is not None and place in wt.parents and '.git' not in wt.parts,
              'made in the cache folder, outside the project and not under any .git (agents refuse to edit there)')
        check(until(lambda: call(f'{base}/lab/print?t={T}')[1] != first),
              "the agent's edit in the lab worktree reloads the page")
        check('<!-- lab -->' in call(f'{base}/?t={T}')[1], "the page served is the lab worktree's")
        check(json.loads(call(f'{base}/hello?t={T}')[1]) == hello.example(), 'the adapter still answers the page')
        check('<!-- lab -->' not in (proj / 'page' / 'index.html').read_text(), "the project's own checkout is as it was")
        check(git('status', '--porcelain', cwd=proj) == '', "and its git status is clean")

        status, kept = call(f'{base}/lab/chat/keep?t={T}', {})
        kept = json.loads(kept)
        check(status == 200 and kept['ok'] and kept['files'] == ['page/index.html'], 'Keep it keeps the changed file')
        check(not kept['filed'] and 'patch saved' in kept['said'], 'with no adapter hook it files no task, says where')
        patch = Path(kept['patch'])
        check(patch.is_file() and '<!-- lab -->' in patch.read_text() and patch.parent == wt.parent,
              'and saves the patch')
        check(git('log', '-1', '--format=%s', cwd=wt).strip() == 'lab: make the heading blue',
              'committed on the lab branch, named by the ask')
        check(git('log', '-1', '--format=%s', cwd=proj).strip() == 'lab: make the heading blue',
              "F39b: with no adapter hook the change is committed to the project's checked-out branch")
        check(chat.changed() == [], 'nothing is left uncommitted')
        status, again = call(f'{base}/lab/chat/keep?t={T}', {})
        check(json.loads(again)['ok'] is False, 'nothing left to keep')
    finally:
        srv.stop()

    # --- agent-runner's adapter on a stand-in checkout: its brief, its page in the lab worktree, `run plan add`
    AR = type(load(ROOT / 'adapters' / 'agent_runner'))
    co = tmp / 'agent-runner'
    (co / 'agent_runner' / 'page').mkdir(parents=True)
    (co / 'agent_runner' / 'page' / 'a.css').write_text('body{}\n')
    (co / 'agent_runner' / 'web_page.html').write_text('<html>/*PAGE_PARTS:css*/\n</html>\n')
    (co / '.gitignore').write_text('.runner/\n')
    (co / 'run').write_text('#!/usr/bin/env python3\nimport sys\nprint("Added F999:", " ".join(sys.argv[1:]))\n')
    (co / 'run').chmod(0o755)
    repo(co)
    ar = AR(checkout=co)
    agent = [sys.executable, '-c', 'open("agent_runner/page/a.css", "a").write("/* lab */\\n"); print("done")']
    chat = C.Chat(ar, agent=agent)
    check('agent_runner/web_page.html' in chat.prompt('x') and 'docs/STYLE.md' in chat.prompt('x'),
          "agent-runner's prompt names its page files and its style guide")
    chat.say('make it blue', wait=True)
    check(chat.lines[-1]['text'] == 'done', 'the agent ran')
    tl = chat.lines[-1].get('timing', '')
    check(tl.startswith('⏱ agent started ') and 'first event' in tl and 'agent done' in tl and tl.endswith('s')
          and ' edit ' in tl, f'F49a: the turn says its timing in seconds: {tl!r}')
    check('⏱' in chat.log().read_text(encoding='utf-8'), 'F49a: the timing is in the turn log too')
    chat.heard(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Edit', 'input': {}}]}}),
               {'plain': []}, True)
    check(any(w == 'Edit' for w, _ in chat.clock), 'F49a: a tool call is timed by its name')
    check(chat.worktree is not None and (co / '.runner' / 'lab') in chat.worktree.parents,
          "agent-runner's lab worktree is under .runner/lab")
    check(Path(ar.page_dir) == chat.worktree / 'agent_runner' / 'page' and '/* lab */' in ar.page_html(),
          'its page is shown from the lab worktree')
    kept = chat.keep()
    check(kept['ok'] and kept['filed'] and kept['said'].startswith('Added F999'), 'Keep it files a task with run plan add')
    check('make it blue' in kept['said'] and '--files agent_runner/page/a.css' in kept['said'] and
          '--pri normal' in kept['said'] and kept['patch'] in kept['said'], 'named by the ask, with its file and patch')
    check(Path(kept['patch']).parent == co / '.runner' / 'lab', 'the patch is under .runner/lab')
    (co / 'agent_runner' / 'page' / 'a.css').write_text('changed in the checkout\n')  # not the lab's: not kept
    (chat.worktree / 'agent_runner' / 'page' / 'a.css').write_text('again\n')
    ar.plan = [sys.executable, '-c', 'import sys; print("no plan here"); sys.exit(3)']
    kept = chat.keep('again')
    check(kept['ok'] and not kept['filed'] and 'filing the task failed: no plan here' in chat.lines[-1]['text'],
          'a failed filing is said in the chat (kept, not filed)')
    again = C.Chat(ar, worktree=chat.worktree, agent=agent)
    check(again.branch == chat.branch and again.branch.startswith('lab/'), 'a chat given a worktree knows its branch')
    check(Path(kept['patch']).is_file() and git('log', '-1', '--format=%s', cwd=chat.worktree).strip() == 'lab: again',
          'with the commit and patch kept')
    # --- in chromium: the chat page's own script taps an element in the frame, Send goes to the agent, the page reloads
    chromium = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
    if not chromium:
        print('skip the browser tap check: no chromium here')
    else:
        web = tmp / 'web'
        (web / 'page').mkdir(parents=True)
        # once loaded, the page plays the person: a click with tap off, then tap on and a click on the heading's word,
        # then an ask typed and sent (element.click() and requestSubmit() fire the same events a person's do)
        (web / 'page' / 'index.html').write_text(
            '<!doctype html><html><body><main><h1 id="hi">Hello <b class="w big">there</b></h1></main><script>'
            'fetch("/ping?open="+parent.document.getElementById("chat").classList.contains("open"));'
            'if(!sessionStorage.played){sessionStorage.played=1;setTimeout(()=>{const P=parent.document;'
            'document.querySelector("#hi b").click();'
            'setTimeout(()=>{P.getElementById("text").value="make it blue";'
            'P.getElementById("say").requestSubmit();},300);},800);}'
            '</script></body></html>\n')
        repo(web)
        pinged = []
        page = Adapter(name='web', page_dir=web / 'page',
                       answers={'/ping': lambda a, r: pinged.append(r.query.get('open')) or {}})
        told = tmp / 'prompt.txt'  # the fake agent writes down the prompt it was given
        agent = [sys.executable, '-c', 'import sys; open(sys.argv[1], "w").write(sys.argv[-1]); '
                 'open("page/index.html", "a").write("<!-- lab -->\\n"); print("blue now")', str(told)]
        srv, chat = C.serve(page, port=0, chat=C.Chat(page, agent=agent))
        browser = subprocess.Popen([chromium, '--headless', '--no-sandbox', '--disable-gpu',
                                    f'--user-data-dir={tmp / "profile"}', '--window-size=1280,900',
                                    f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={T}'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if not until(lambda: pinged, 30):
                print('skip the browser tap check: chromium did not open the frame in 30s')
            else:
                check(pinged[0] == 'true', f'on a wide window the chat sidebar is open at first: {pinged[:1]}')
                check(until(lambda: any(ln['who'] == 'agent' for ln in chat.lines), 20),
                      'in chromium the chat page sent the ask to the agent')
                taps = [ln['text'] for ln in chat.lines if ln['who'] == 'tap']
                check(not taps, f'a click on the page is no tap: the chat has no Tap mode (Pick took its place): {taps}')
                said = [ln['text'] for ln in chat.lines if ln['who'] == 'person']
                check(said == ['make it blue'], 'what was typed went to the chat')
                n = len(pinged)
                check(until(lambda: len(pinged) > n, 10), "in chromium the frame reloads with the agent's edit")
        finally:
            browser.terminate()
            try:
                browser.wait(10)
            except subprocess.TimeoutExpired:
                browser.kill()
            srv.stop()
        # --- on a narrow window (a phone) the sidebar is closed at first
        (tmp / 'narrow').mkdir()
        (tmp / 'narrow' / 'index.html').write_text(
            '<!doctype html><html><body><script>fetch("/ping?open="+'
            'parent.document.getElementById("chat").classList.contains("open"));</script></body></html>\n')
        narrow = []
        page = Adapter(name='narrow', page_dir=tmp / 'narrow',
                       answers={'/ping': lambda a, r: narrow.append(r.query.get('open')) or {}})
        srv, _ = C.serve(page, port=0, chat=C.Chat(page, root=tmp, agent=['true']))
        browser = subprocess.Popen([chromium, '--headless', '--no-sandbox', '--disable-gpu',
                                    f'--user-data-dir={tmp / "profile2"}', '--window-size=390,844',
                                    f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={T}'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if not until(lambda: narrow, 30):
                print('skip the narrow sidebar check: chromium did not open the frame in 30s')
            else:
                check(narrow[0] == 'false', f'on a narrow window the chat sidebar is closed at first: {narrow[:1]}')
        finally:
            browser.terminate()
            try:
                browser.wait(10)
            except subprocess.TimeoutExpired:
                browser.kill()
            srv.stop()

    # --- `python3 -m lab.chat` has the variations on: the toggles bar, and their routes
    proc = subprocess.Popen([sys.executable, '-m', 'lab.chat', '--adapter', str(HELLO), '--port', '0', '--agent', 'true'],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        line = proc.stdout.readline().strip()  # its first line is the URL (the process ends on a failure)
        url = line[len('lab chat: '):] if line.startswith('lab chat: ') else ''
        status, page = call(url) if url else (0, line)
        check(status == 200 and "bar.id='vary'" in page, f'python3 -m lab.chat carries the toggles bar: {line!r}')
        if url:
            status, state = call(url.replace('/lab/chat?', '/lab/chat/variations?'))
            check(status == 200 and '"busy"' in state, f'python3 -m lab.chat answers /lab/chat/variations: {state[:80]!r}')
    finally:
        proc.terminate()
        proc.wait(10)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# F27a: side chat basics
H = (ROOT / 'lab' / 'chat.html').read_text(encoding='utf-8')
check("ev.key==='Enter'&&!ev.shiftKey" in H and 'requestSubmit' in H, 'Enter sends, Shift+Enter keeps a new line')
check('<p id="chatstate"' not in H and "appendChild(state)" in H, 'no empty bar above the message box: the status sits in the lines')
check("'Agent: '" not in H, "agent replies carry no 'Agent:' prefix")
check('#lines .agent{font-family:var(--sans)' in H, 'agent replies are bubbles in the sans font')
node = shutil.which('node')
if not node:
    print('skip markdown render check: node is missing')
else:
    import re as _re
    js = _re.search(r'const E_=.*?const md=s=>explainHTML\(explainBlocks\(s\)\);', H, _re.S).group(0)
    src = js + (';process.stdout.write(md("# Hi\\n**bold**, *it* and `x<y`\\n\\n- one\\n- two\\n\\n'
                '| a | b |\\n|---|---|\\n| 1 | 2 |\\n\\n[link](https://x.org)\\n\\n```\\n<b>\\n```"))')
    out = subprocess.run([node, '-e', src], capture_output=True, text=True).stdout
    check('<h3>Hi</h3>' in out and '<b>bold</b>' in out and '<i>it</i>' in out and '<code>x&lt;y</code>' in out
          and '<ul><li>one</li><li>two</li></ul>' in out and '<th>a</th>' in out and '<td>2</td>' in out
          and 'href="https://x.org"' in out and '<pre><code>&lt;b&gt;</code></pre>' in out,
          'agent replies render as markdown, with HTML escaped: ' + out)

# F27b: pictures pasted into the message box go with the message; each chat keeps its draft
import base64 as _b64
_tmp = Path(tempfile.mkdtemp())
try:
    (_tmp / 'pg').mkdir()
    (_tmp / 'pg' / 'index.html').write_text('<p>hi</p>\n')
    _page = Adapter(name='pics', page_dir=_tmp / 'pg')
    _chat = C.Chat(_page, root=_tmp, agent=['echo'])
    _chat.place = lambda: _tmp / 'place'
    _chat.worktree = _tmp  # no lab worktree needed for this turn
    _png = _b64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')
    _ans = C.ChatAdapter(_page, _chat).answer(C.Request('POST', '/lab/chat/say', body=json.dumps(
        {'text': 'make it like this', 'pictures': ['data:image/png;base64,' + _b64.b64encode(_png).decode(),
                                                   'data:text/html;base64,PGI+']}).encode()))
    check(_ans.status == 200, 'a message with a picture is taken')
    _saved = list((_tmp / 'place' / 'pictures').glob('*.png')) if (_tmp / 'place' / 'pictures').is_dir() else []
    check(len(_saved) == 1 and _saved[0].read_bytes() == _png, f'the pasted picture is saved, a non-picture is not: {_saved}')
    until(lambda: any(x['who'] == 'agent' for x in _chat.lines))
    _agent = [x['text'] for x in _chat.lines if x['who'] == 'agent']
    check(bool(_agent) and str(_saved[0]) in _agent[0], "the agent's prompt names the saved picture's path")
    _person = [x for x in _chat.lines if x['who'] == 'person']
    check(_person and _person[0].get('pictures') == [_saved[0].name] and _person[0]['text'] == 'make it like this',
          f"the person's line carries the picture by name, not as text: {_person}")
    _got = C.ChatAdapter(_page, _chat).answer(C.Request('GET', '/lab/chat/picture/' + _saved[0].name))
    check(_got.status == 200 and _got.type == 'image/png' and _got.body == _png, 'the picture is served for the chat to show')
    check(C.ChatAdapter(_page, _chat).answer(C.Request('GET', '/lab/chat/picture/..%2Fx.png')).status == 404,
          'a picture route outside the pictures folder is refused')
    # F31: messages sent while the agent works are shown queued (no 'still at work' line), then all replies come
    _gate = _tmp / 'gate'
    _qc = C.Chat(_page, root=_tmp, agent=['sh', '-c', f'while [ ! -e {_gate} ]; do sleep 0.05; done; echo "reply: $0"'])
    _qc.place = lambda: _tmp / 'place'
    _qc.worktree = _tmp
    _qc.say('one')
    until(lambda: _qc.busy)
    _qc.say('two')
    _qc.say('three', pictures=['data:image/png;base64,' + _b64.b64encode(_png).decode()])
    _ql = [x for x in _qc.lines if x['who'] == 'person']
    check([x.get('queued', False) for x in _ql] == [False, True, True], f'messages sent while it works are queued: {_ql}')
    check(not any(x['who'] == 'lab' for x in _qc.lines), 'no "still at work" line after a queued message')
    _gate.write_text('')
    until(lambda: len([x for x in _qc.lines if x['who'] == 'agent']) >= 2 and not _qc.busy)
    check(len([x for x in _qc.lines if x['who'] == 'agent']) == 2 and not any(x.get('queued') for x in _qc.lines),
          f'both turns answer, and queued messages are queued no more: {_qc.lines}')
    # in headless chromium: a picture pasted into the box shows a chip, Send carries it; a typed draft comes back on reload
    _chromium = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
    if not _chromium:
        print('skip the browser paste check: chromium is missing')
    else:
        (_tmp / 'pp').mkdir()
        (_tmp / 'pp' / 'index.html').write_text(
            '<!doctype html><html><body><script>(async()=>{const P=parent,d=P.document,box=d.getElementById("text");'
            'if(P.sessionStorage.round){await new Promise(r=>setTimeout(r,1500));'
            'const im=d.querySelector("#lines .person .pics img");'
            'fetch("/ping?draft="+encodeURIComponent(box.value)+"&img="+(im&&im.complete&&im.naturalWidth||0)'
            '+"&lab="+d.querySelectorAll("#lines p.lab").length);return;}P.sessionStorage.round="1";'
            'const b=Uint8Array.from(atob("' + _b64.b64encode(_png).decode() + '"),c=>c.charCodeAt(0));'
            'const dt=new DataTransfer();dt.items.add(new File([b],"p.png",{type:"image/png"}));'
            'box.dispatchEvent(new ClipboardEvent("paste",{clipboardData:dt,bubbles:true,cancelable:true}));'
            'await new Promise(r=>setTimeout(r,500));const chips=d.querySelectorAll("#chips img").length;'
            'box.value="look";d.getElementById("say").requestSubmit();await new Promise(r=>setTimeout(r,300));'
            'box.value="half written";box.dispatchEvent(new Event("input"));'
            'await fetch("/ping?chips="+chips);P.location.reload();})();</script></body></html>\n')
        _pings = []
        _pp = Adapter(name='paste', page_dir=_tmp / 'pp', answers={'/ping': lambda a, r: _pings.append(dict(r.query)) or {}})
        _pc = C.Chat(_pp, root=_tmp, agent=['echo'])
        _pc.place = lambda: _tmp / 'place2'
        _pc.worktree = _tmp
        _srv, _ = C.serve(_pp, port=0, chat=_pc)
        _br = subprocess.Popen([_chromium, '--headless', '--no-sandbox', '--disable-gpu', f'--user-data-dir={_tmp / "prof"}',
                                '--window-size=1280,800', f'http://127.0.0.1:{_srv.server_address[1]}/lab/chat?t={T}'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if not until(lambda: len(_pings) >= 2, 40):
                print(f'skip the browser paste check: chromium did not finish in 40s: {_pings}')
            else:
                check(_pings[0].get('chips') == '1', f'a pasted picture shows as a chip: {_pings}')
                check(any(x.get('pictures') for x in _pc.lines if x['who'] == 'person'),
                      'Send carries the pasted picture to the lab')
                check(_pings[1].get('img') == '1', f'the sent picture shows inline in the chat: {_pings}')
                check(_pings[1].get('draft') == 'half written', f'the typed draft comes back after a reload: {_pings}')
        finally:
            _br.terminate()
            try:
                _br.wait(10)
            except subprocess.TimeoutExpired:
                _br.kill()
            _srv.stop()
finally:
    shutil.rmtree(_tmp, ignore_errors=True)
check("addEventListener('paste'" in H and "addEventListener('drop'" in H and 'id="chips"' in H,
      'the box takes pasted and dropped pictures, shown as chips')
check("pictures:sent" in H, 'the pictures are sent with the message')
check("localStorage.getItem(draftKey)" in H and "box.addEventListener('input',keepDraft)" in H,
      "the box's draft is kept per chat and given back on reload")

# F27c: opening a chat's terminal starts one ttyd and reuses it
_tt = Path(tempfile.mkdtemp())
try:
    (_tt / 'pg').mkdir()
    (_tt / 'pg' / 'index.html').write_text('<p>hi</p>\n')
    _tpage = Adapter(name='term', page_dir=_tt / 'pg')
    _tc = C.Chat(_tpage, root=_tt, agent=['echo'])
    _tc.worktree = _tt
    _tc.terminals = C.Terminals(command=['cat'])
    _calls = []
    _real_popen = C.subprocess.Popen
    C.subprocess.Popen = lambda *a, **k: _calls.append(a) or _real_popen(*a, **k)
    try:
        _ta = C.ChatAdapter(_tpage, _tc)
        _t1 = json.loads(_ta.answer(C.Request('POST', '/lab/chat/terminal', body=b'{}')).body)
        if not shutil.which('ttyd'):
            check(not _t1['ok'] and 'ttyd' in _t1['out'], f'without ttyd the terminal says so: {_t1}')
            print('skip the ttyd start check: ttyd is missing')
        else:
            _t2 = json.loads(_ta.answer(C.Request('POST', '/lab/chat/terminal', body=b'{}')).body)
            check(_t1['ok'] and _t1['url'] == f'http://127.0.0.1:{_t1["port"]}/', f'the terminal opens on 127.0.0.1: {_t1}')
            check(_t2.get('port') == _t1.get('port') and len(_calls) == 1, f'a second open reuses the one ttyd: {_t1} {_t2} {len(_calls)}')
            with urllib.request.urlopen(_t1['url'], timeout=5) as _r:
                check(_r.status == 200, 'the ttyd page answers')
    finally:
        C.subprocess.Popen = _real_popen
        _tc.terminals.close()
finally:
    shutil.rmtree(_tt, ignore_errors=True)
check('id="termb"' in H and "post('chat/terminal'" in H, 'the panel has a Terminal button that opens the ttyd frame')

# F27d: the change list: items, Keep one, Remove one, Keep all, Remove all
_ct = Path(tempfile.mkdtemp())
try:
    (_ct / 'pg').mkdir()
    (_ct / 'pg' / 'index.html').write_text('<p>hi</p>\n')
    (_ct / 'pg' / 'a.css').write_text('p{}\n')
    repo(_ct)
    _cpage = Adapter(name='changes', page_dir=_ct / 'pg')
    _cc = C.Chat(_cpage, root=_ct, agent=['echo'])
    _cc.worktree = _ct
    _ca = C.ChatAdapter(_cpage, _cc)

    def _post(p, b):
        return json.loads(_ca.answer(C.Request('POST', p, body=json.dumps(b).encode())).body)

    def _make():
        (_ct / 'pg' / 'index.html').write_text('<p>blue</p>\n')
        (_ct / 'pg' / 'new.css').write_text('h1{}\n')
        (_ct / 'pg' / 'a.css').unlink(missing_ok=True)

    _make()
    _it = _post('/lab/chat/items', {})
    _kinds = {i['path']: i['kind'] for i in _it}
    check(_kinds == {'pg/index.html': 'changed', 'pg/new.css': 'new', 'pg/a.css': 'removed'}, f'the list names each item: {_it}')
    check(all(i['name'].startswith(('New file: ', 'Changed file: ', 'Removed file: ')) for i in _it), 'each item in plain words')
    _sum = {i['path']: i['summary'] for i in _it}
    check(_sum == {'pg/index.html': 'Changed the hi text to blue', 'pg/new.css': 'Added a new file',
                   'pg/a.css': 'Removed this file'}, f'F33: each item says what changed: {_sum}')
    check(all(i['file'] and i['path'] in i['diff'] for i in _it) and
          any('+<p>blue</p>' in i['diff'] for i in _it), 'F33: each item carries its diff to open')
    check(C.change_summary('changed', '-<button>Tap</button>\n') == 'Removed the Tap button', 'F33: a removed button by name')
    _html = (Path(C.__file__).parent / 'chat.html').read_text()
    check('x.summary' in _html and '<details' not in _html and "createElement('details')" in _html,
          'F33: the Changes box shows the summary, the file small, and a diff to open')
    _k = _post('/lab/chat/keep', {'only': ['pg/new.css']})
    check(_k['ok'] and _k['files'] == ['pg/new.css'], f'Keep one keeps only that file: {_k}')
    check('pg/new.css' in git('show', '--name-only', 'HEAD', cwd=_ct) and
          {i['path'] for i in _cc.items()} == {'pg/index.html', 'pg/a.css'}, 'the others stay in the list, uncommitted')
    _r = _post('/lab/chat/remove', {'path': 'pg/index.html'})
    check(_r['removed'] == ['pg/index.html'] and (_ct / 'pg' / 'index.html').read_text() == '<p>hi</p>\n'
          and [i['path'] for i in _cc.items()] == ['pg/a.css'], 'Remove one puts that file back')
    _r = _post('/lab/chat/remove', {})
    check(_r['ok'] and (_ct / 'pg' / 'a.css').exists() and _cc.items() == [], 'Remove all puts every item back')
    _make()
    _k = _post('/lab/chat/keep', {})
    check(_k['ok'] and sorted(_k['files']) == ['pg/a.css', 'pg/index.html'] and _cc.items() == [], f'Keep all keeps every item: {_k}')
    (_ct / 'pg' / 'n2.css').write_text('x\n')
    _r = _post('/lab/chat/remove', {'path': 'pg/n2.css'})
    check(not (_ct / 'pg' / 'n2.css').exists(), 'Remove of a new file deletes it')
finally:
    shutil.rmtree(_ct, ignore_errors=True)
check('id="keepall"' in H and 'id="removeall"' in H and "post('chat/remove'" in H, 'the panel has the change list')

# F48: icon buttons with title tooltips and aria-labels, and a summary line for each changed file
import re  # noqa: E402
for _id, _lab in (('hidechanges', 'Hide changes'), ('keepall', 'Keep all'), ('removeall', 'Remove all')):
    _m = re.search(r'<button[^>]*id="' + _id + r'"[^>]*>(.*?)</button>', H)
    check(_m and 'class="ib"' in _m.group(0) and 'title="' in _m.group(0) and f'aria-label="{_lab}"' in _m.group(0)
          and _m.group(1).startswith('<svg') and not re.sub(r'<[^>]+>', '', _m.group(1)).strip(),
          f'F48: {_lab} is an icon button with a tooltip and an aria-label')
check("kb.innerHTML=ICON_KEEP;rb.innerHTML=ICON_REMOVE" in H and "kb.title=" in H and "rb.title=" in H
      and "setAttribute('aria-label','Keep '+x.name)" in H, 'F48: Keep and Remove of a file are icon buttons')
check("textContent='Keep'" not in H and "textContent='Remove all'" not in H, 'F48: no big text buttons left')
_node = shutil.which('node')
if not _node:
    print('skip: F48 changeSay check needs node')
else:
    _fn = re.search(r'function changeSay\(x\)\{.*?\n(?=const itemsEl)', H, re.S).group(0)
    _js = _fn + ('console.log(JSON.stringify(['
                 'changeSay({summary:"Changed 7 lines",diff:"@@ -3,4 +3,5 @@ async function loadHome() {\\n+  retry();\\n"}),'
                 'changeSay({summary:"Changed the Tap button to Go",diff:""}),'
                 'changeSay({note:"Added a retry to loadHome",summary:"Changed 2 lines"}),'
                 'changeSay({summary:"Changed 1 line",diff:"@@ -1 +1 @@\\n-a\\n+hello world\\n"})]))')
    _out = subprocess.run([_node, '-e', _js], capture_output=True, text=True).stdout.strip()
    check(_out == json.dumps(['Added to loadHome', 'Changed the Tap button to Go', 'Added a retry to loadHome',
                              'Changed to \u201chello world\u201d'], separators=(',', ':'), ensure_ascii=False),
          f'F48: each file says what the change was, not just a line count: {_out}')

# B16: the chat page works behind any path prefix (the run page's /lab): its addresses are relative to /lab/chat
import re as _re  # noqa: E402
from urllib.parse import urljoin as _urljoin  # noqa: E402
for _f in ('chat.html', 'chats.html', 'variations.js', 'inspect_pick.js'):
    _t = (ROOT / 'lab' / _f).read_text(encoding='utf-8')
    # F38: a bare '/lab/' is the try-out's marker (adapters/agent_lab rewrites it in an inner lab), not an address
    _abs = _re.findall(r"""['"`]/lab/[^'"`]+""", _t)
    check(not _abs, f'lab/{_f} has no absolute /lab/ address: {_abs[:5]}')
_page = '/runner/lab/chat'
check(_urljoin(_page, 'chat/say') == '/runner/lab/chat/say' and _urljoin(_page, 'chats') == '/runner/lab/chats',
      'relative addresses stay under the prefix the chat page is served at')

# B21: a terminal opened before any Say has no conversation to continue: it starts a new claude session
_fb = Path(tempfile.mkdtemp())
try:
    (_fb / 'claude').write_text('#!/bin/sh\nif [ "$1" = --continue ]; then echo "No conversation found to continue"; exit 1; fi\n'
                                'echo "new session $*"\n')
    (_fb / 'claude').chmod(0o755)
    _r = subprocess.run(C.TERMINAL, capture_output=True, text=True, timeout=20,
                        env={**os.environ, 'PATH': f'{_fb}:{os.environ["PATH"]}'})
    check('new session' in _r.stdout and '--continue' not in _r.stdout.split('new session')[-1],
          f'with nothing to continue the terminal starts a new claude session: {_r.stdout!r}')
finally:
    shutil.rmtree(_fb, ignore_errors=True)

# B22: the terminal resumes the chat's Say turns by their session id: `claude --continue` lists no `claude -p`
# sessions (No conversation found), so it fell back to a new session
_sb = Path(tempfile.mkdtemp())
try:
    (_sb / 'pg').mkdir()
    (_sb / 'pg' / 'index.html').write_text('<p>hi</p>\n')
    _log = _sb / 'argv.log'
    (_sb / 'claude').write_text('#!/bin/sh\necho "$*" >> ' + str(_log) + '\n'
                                'if [ "$1" = --continue ]; then echo "No conversation found to continue"; exit 1; fi\n'
                                'echo "session $*"\n')
    (_sb / 'claude').chmod(0o755)
    _sp = Adapter(name='sess', page_dir=_sb / 'pg')
    _sc = C.Chat(_sp, root=_sb, agent=[str(_sb / 'claude'), '-p'])
    _sc.worktree = _sb
    _sc.say('one', wait=True)
    _sc.say('two', wait=True)
    _said = _log.read_text()
    _sid = getattr(_sc, 'session', '')
    check(bool(_sid) and f'--session-id {_sid}' in _said and f'--resume {_sid}' in _said
          and _said.index('--session-id') < _said.index('--resume'),
          f'the Say turns are one claude session: {_said!r}')
    _cmd = _sc.terminal_command() if hasattr(_sc, 'terminal_command') else C.TERMINAL
    _r = subprocess.run(_cmd, capture_output=True, text=True, timeout=20, cwd=_sb,
                        env={**os.environ, 'PATH': f'{_sb}:{os.environ["PATH"]}'})
    check(bool(_sid) and f'--resume {_sid}' in _r.stdout,
          f'the terminal resumes the Say turns by session id: {_r.stdout!r}')
    # F49c: a small ask runs on the fast model at low effort; a bigger one, or with the setting off, keeps the default
    _lines = [ln for ln in _said.splitlines() if ln.startswith('-p ')]
    check(len(_lines) == 2 and all('--model haiku --effort low' in ln for ln in _lines), f'small asks run on the fast model at low effort: {_lines!r}')
    _log.write_text('')
    _sc.say('Redesign the whole page with a new header, a footer and three columns of cards', wait=True)
    check('--model' not in _log.read_text() and '--effort' not in _log.read_text(),
          f'a bigger ask keeps the default model: {_log.read_text()!r}')
    _sc.fast = False
    _log.write_text('')
    _sc.say('two', wait=True)
    check('--model' not in _log.read_text(), f'with fast off, a small ask keeps the default model: {_log.read_text()!r}')
    _sc.fast = True
    check(_sc.size_args(['Say Hi'], attached=True) == [], 'an ask with a picture or file keeps the default model')
    check(_sc.size_args(['a', 'b']) == [], 'several asks in one turn keep the default model')
    check(C.Chat(_sp, root=_sb, agent=['echo']).size_args(['hi']) == [], 'a non-claude agent gets no model flags')
    check(C.Chat(_sp, root=_sb, agent=['claude', '-p', '--model', 'opus']).size_args(['hi']) == [],
          'an agent that names its own model keeps it')
    check(C.small_ask('Change the title to Hello') and not C.small_ask('one\ntwo') and not C.small_ask(''),
          'small_ask: one short line is small')
finally:
    shutil.rmtree(_sb, ignore_errors=True)

# F50: both briefs say this is a lab, with and without an adapter's chat_brief()
_lb = Path(tempfile.mkdtemp())
try:
    (_lb / 'page').mkdir()
    (_lb / 'page' / 'index.html').write_text('<h1>Hi</h1>')
    _lc = C.Chat(Adapter(name='labline', page_dir=_lb / 'page'), root=_lb, agent=['echo'])
    _lc.worktree = _lb
    for _name, _ad in (('default', None), ('adapter', type('A', (), {'chat_brief': lambda self: 'Adapter brief.'})())):
        if _ad is not None:
            _lc.adapter = _ad
        _p, _t = _lc.prompt('how would a menu work?', []), _lc.terminal_brief()
        check(C.LAB_PURPOSE.strip() in _p and C.LAB_PURPOSE.strip() in _t, f'{_name}: both briefs carry the lab line')
        if _ad is not None:
            check(_p.startswith('Adapter brief.') and _t.startswith('Adapter brief.'), 'the lab line is appended to chat_brief()')
finally:
    shutil.rmtree(_lb, ignore_errors=True)

print(f'{len(FAILED)} failed' if FAILED else 'all ok')
sys.exit(1 if FAILED else 0)
