"""T14: a real `claude -p` turn sees the person's screen with `python3 -m lab.view`, from what the chat's prompt says.

    LAB_REAL_AGENT=1 python3 tests/test_view_real_agent.py

It costs a real model turn (a minute or more), so it runs only with LAB_REAL_AGENT=1, and skips with a print when
`claude` or a headless chromium is missing. tests/test_view.py checks the same path with a stand-in agent.

The page shows a word it fetches from the lab's fake answers, made up for this run: it is in no file the agent can
read, only on the rendered screen. The agent is asked for that word. It passes when the agent ran lab.view (the lab
saw GET /lab/view/screen, which only lab.view asks for), its answer has the word, and it changed no file.
"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat, view  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

FAILED = []
PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>word</title><style>body{font:20px system-ui;margin:16px}h1{font-size:40px}</style></head><body>
<h1 id="word">loading</h1><p>The heading shows today's word.</p>
<script>fetch('/word').then(r=>r.json()).then(j=>{document.getElementById('word').textContent=j.word;});</script>
</body></html>"""


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def main() -> None:
    # always: the real agent may run lab.view without asking (claude -p cannot ask), from its lab worktree as is
    check('--allowedTools=Bash(python3 -m lab.view:*)' in chat.AGENT and chat.AGENT[-1].startswith('--allowedTools='),
          "the agent's command allows lab.view, each rule in one --allowedTools= argument", chat.AGENT)
    r = subprocess.run([sys.executable, '-m', 'lab.view', '--help'], cwd=tempfile.gettempdir(), env=chat.agent_env(),
                       capture_output=True, text=True, timeout=60)
    check(r.returncode == 0, "`python3 -m lab.view` runs from another folder with the agent's environment", r.stderr)
    if os.environ.get('LAB_REAL_AGENT') != '1':
        print('LAB_REAL_AGENT is not 1: the real claude -p turn skipped (it costs a model turn)')
        return
    exe = view.browser()
    if not shutil.which('claude') or not exe:
        print('no claude or no headless chromium here: the real claude -p turn skipped')
        return
    word = 'zz' + secrets.token_hex(3)  # in no file: only on the rendered page
    with tempfile.TemporaryDirectory(prefix='lab-view-agent-', ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        root = tmp / 'proj'
        page = root / 'page'
        page.mkdir(parents=True)
        (page / 'index.html').write_text(PAGE, encoding='utf-8')
        for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=lab', '-c', 'user.email=lab@example.invalid',
                                                     'commit', '-q', '-m', 'page']):
            subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
        adapter = Adapter(page_dir=page, answers={'/word': {'word': word}}, name='word')
        adapter.chat_dir = lambda _root: tmp / 'labs'
        c = chat.Chat(adapter, root=root)  # the real agent: chat.AGENT
        srv, c = chat.serve(adapter, chat=c)
        asked = []  # GET /lab/view/screen: only lab.view asks for the person's screen
        inner = c.view.answer

        def answer(request):
            if request.method == 'GET' and request.path == '/lab/view/screen':
                asked.append(time.time())
            return inner(request)
        c.view.answer = answer
        try:
            req = urllib.request.Request(f'{c.base}/lab/view/screen?t={c.token}', method='POST', data=json.dumps(
                {'layout': 'phone', 'width': 390, 'height': 844, 'path': '/'}).encode())
            urllib.request.urlopen(req, timeout=10).read()
            t0 = time.time()
            c.say('What word does the big heading on my screen show right now? Look at my screen to find out; '
                  'the word is not in the files. Do not change any file. Answer with the word.', wait=True)
            took = time.time() - t0
            said = [ln['text'] for ln in c.lines if ln['who'] in ('agent', 'lab')]
            print(f'the agent took {took:.0f} s and said: ' + ' | '.join(said))
            check(bool(asked), 'the agent ran lab.view (the lab saw GET /lab/view/screen)', said)
            check(any(word in s for s in said), f'the agent read the word on the screen ({word})', said)
            check(c.changed() == [], 'the agent changed no file', c.changed())
        finally:
            srv.stop()
            if c.worktree is not None:
                subprocess.run(['git', 'worktree', 'remove', '--force', str(c.worktree)], cwd=root,
                               capture_output=True)


if __name__ == '__main__':
    main()
    if FAILED:
        print(f'{len(FAILED)} failed')
        sys.exit(1)
    print('all ok')
