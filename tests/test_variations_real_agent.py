"""T18: real `claude -p` agents make variations, and each looks at the screen with `python3 -m lab.view` from its own
variation worktree (the check B3 skipped: B3 gave the variations' agents the chat's environment).

    LAB_REAL_AGENT=1 python3 tests/test_variations_real_agent.py

T19: then More makes one more take (C) on the same ask, whose agent takes a screenshot too.

It costs three real model turns (a few minutes), so it runs only with LAB_REAL_AGENT=1, and skips with a print when
`claude` or a headless chromium is missing. tests/test_variations.py checks the same path with a stand-in agent.

It passes when the three variations are ready, each changed the page in its own worktree, the lab saw a screenshot asked
for from each variation's agent (GET /lab/view/screen, which only lab.view asks for), and a screenshot file exists.
B4: each variation's screenshot differs from one of the original page: its agent saw its own variation, not the
person's frame (which shows the original).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat, variations, view  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

FAILED = []
PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>hello</title><style>body{font:18px system-ui;margin:16px}</style></head><body>
<h1 id="greeting">Hello</h1><p>A small page for the lab.</p></body></html>"""


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def main() -> None:
    if os.environ.get('LAB_REAL_AGENT') != '1':
        print('LAB_REAL_AGENT is not 1: the real variations skipped (they cost model turns)')
        return
    if not shutil.which('claude') or not view.browser():
        print('no claude or no headless chromium here: the real variations skipped')
        return
    with tempfile.TemporaryDirectory(prefix='lab-variations-agent-', ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        root = tmp / 'proj'
        page = root / 'page'
        page.mkdir(parents=True)
        (page / 'index.html').write_text(PAGE, encoding='utf-8')
        for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=lab', '-c', 'user.email=lab@example.invalid',
                                                     'commit', '-q', '-m', 'page']):
            subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
        adapter = Adapter(page_dir=page, answers={}, name='hello')
        adapter.chat_dir = lambda _root: tmp / 'labs'
        c = chat.Chat(adapter, root=root)  # the real agent: chat.AGENT
        srv, c, vs = variations.serve(adapter, chat=c, count=2)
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
            made = vs.make('Show me a few variations of how the heading could look better. After your edit, take a '
                           'screenshot of my screen with python3 -m lab.view shot --out shot.png (in your folder) '
                           'and look at it. Say in one line what you changed.', wait=True)
            check(made == ['A', 'B'], 'two variations started', made)
            # T19: More (a second set of takes, here one) on the same ask, its agent taking a screenshot too
            more = vs.more(count=1, wait=True)
            check(more == ['C'], 'More started one more variation', more)
            took = time.time() - t0
            said = [ln['text'] for ln in c.lines if ln['who'] in ('agent', 'lab')]
            print(f'the variations took {took:.0f} s; the chat said: ' + ' | '.join(said))
            made += more
            st = {v['name']: v for v in vs.items}
            for name in made:
                v = st[name]
                check(v['state'] == 'ready', f'variation {name} is ready', v['said'])
                wt = Path(v['worktree'])
                diff = subprocess.run(['git', 'diff', '--stat'], cwd=wt, capture_output=True, text=True).stdout
                check('page/index.html' in diff, f'variation {name} changed the page in its own worktree', diff)
                # lab.view writes --out only once its browser drew the screen: this variation's agent ran it here
                shot = wt / 'shot.png'
                png = shot.is_file() and shot.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n'
                check(png, f"variation {name}'s agent took a screenshot with lab.view (shot.png in its worktree)",
                      v['said'])
            # B4: each variation's agent saw its own variation's page, not the chat's original one
            original = view.shot(c.url, str(tmp / 'original.png'))
            first = Path(original['file']).read_bytes()
            for name in made:
                shot = Path(st[name]['worktree']) / 'shot.png'
                check(shot.is_file() and shot.read_bytes() != first,
                      f"variation {name}'s screenshot differs from the original's (it shows its own variation)",
                      st[name]['said'])
            # the asks carry no worktree, so this counts them; the shot.png above tells the variations apart
            check(len(asked) >= len(made), f'the lab saw at least one screen ask per variation ({len(asked)} asks)',
                  said)
            check(vs.show('A') and vs.show(variations.ORIGINAL), 'a variation shows, then the original again')
        finally:
            srv.stop()
            vs.drop()
            if c.worktree is not None:
                subprocess.run(['git', 'worktree', 'remove', '--force', str(c.worktree)], cwd=root,
                               capture_output=True)


if __name__ == '__main__':
    main()
    if FAILED:
        print(f'{len(FAILED)} failed')
        sys.exit(1)
    print('all ok')
