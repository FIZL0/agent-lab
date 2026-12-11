"""F9: the lab chat (lab/chat.py): a tap goes into the chat with the element and the width; say sends it to an agent
(a fake one here) working in a lab worktree of the project, whose edit reloads the page; Keep it commits on the lab
branch, saves a patch, and files a task only through the adapter's hook (agent-runner's: `run plan add`).
Ported from agent-runner's tests/test_lab_chat.py."""
import json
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

tmp = Path(tempfile.mkdtemp(prefix='lab-chat-'))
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
        check(call(f'{base}/lab/chat')[0] == 403, 'the chat page needs the token')
        status, page = call(f'{base}/lab/chat?t={T}')
        check(status == 200, '/lab/chat serves the chat page')
        for bit in ('id="f"', 'id="chat"', 'Keep it', '/lab/chat/tap', 'data-w="phone"', f'src="/?t={T}"'):
            check(bit in page, f'the chat page has {bit}')
        check('<body><div id="lab"><nav>' in page and '</main></div><script>' in page,
              'the frame is wrapped beside the chat pane')
        status, said = call(f'{base}/lab/chat/tap?t={T}', {'path': 'main > h1#hi', 'text': 'Hello',
                                                          'rect': {'x': 0, 'y': 40, 'w': 390, 'h': 24}, 'width': 390})
        said = json.loads(said)
        check('main > h1#hi' in said['line'] and '390px' in said['line'], 'the tap answers with element + width')
        lines = json.loads(call(f'{base}/lab/chat/lines?t={T}')[1])
        check(lines[-1]['who'] == 'tap' and 'width 390' in lines[-1]['text'], 'the tap is in the chat, with the width')
        check('main > h1#hi' in chat.prompt('x') and 'only files under page/' in chat.prompt('x'),
              "the agent's prompt carries the tapped element and the page folder")
        check(call(f'{base}/lab/chat/say?t={T}')[0] == 405, 'say wants a POST')
        check(call(f'{base}/lab/chat/say?t={T}', raw=b'{nope')[0] == 400, 'say wants JSON')

        first = call(f'{base}/lab/print?t={T}')[1]
        check(call(f'{base}/lab/chat/say?t={T}', {'text': 'make the heading blue'})[0] == 200, 'say is taken')
        check(until(lambda: chat.lines[-1]['who'] == 'agent'), 'the agent answers')
        check(chat.lines[-1]['text'] == 'made it blue', "the agent's answer is in the chat")
        wt = chat.worktree
        check(wt is not None and git('rev-parse', '--abbrev-ref', 'HEAD', cwd=wt).strip().startswith('lab/'),
              'the agent worked in a lab worktree on a lab/* branch')
        check(wt is not None and (proj / '.git' / 'lab') in wt.parents, "made under the project's .git/lab")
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
        check(patch.is_file() and '<!-- lab -->' in patch.read_text() and patch.parent == proj / '.git' / 'lab',
              'and saves the patch')
        check(git('log', '-1', '--format=%s', cwd=wt).strip() == 'lab: make the heading blue',
              'committed on the lab branch, named by the ask')
        check(git('log', '-1', '--format=%s', cwd=proj).strip() == 'base', "the project's branch has no new commit")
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
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print(f'{len(FAILED)} failed' if FAILED else 'all ok')
sys.exit(1 if FAILED else 0)
