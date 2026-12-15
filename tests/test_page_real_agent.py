"""T25: a full chat reply edits a page opened with `--page` (an .html file, no adapter), and the lab serves the edit.

    LAB_REAL_AGENT=1 python3 tests/test_page_real_agent.py

Always: a single-file StaticPage serves / from its current page_dir (the chat moves page_dir to its lab worktree).
With LAB_REAL_AGENT=1 (a real model turn, a minute or more; skips with a print when `claude` is missing): a real
`claude -p` turn is asked to change the page's heading; it passes when the lab worktree has the change and the
lab's / answers the changed page.
"""
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat  # noqa: E402
from lab.adapter import Request, StaticPage  # noqa: E402

FAILED = []
PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>concept</title></head><body>
<h1 id="title">Old heading</h1><p>A concept page.</p></body></html>
"""


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def make_project(tmp: Path) -> Path:
    root = tmp / 'proj'
    root.mkdir()
    (root / 'concept.html').write_text(PAGE, encoding='utf-8')
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=lab', '-c', 'user.email=lab@example.invalid',
                                                 'commit', '-q', '-m', 'page']):
        subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
    return root


def main() -> None:
    with tempfile.TemporaryDirectory(prefix='lab-page-', ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        a = tmp / 'a'
        b = tmp / 'b'
        a.mkdir()
        b.mkdir()
        (a / 'p.html').write_text('from a', encoding='utf-8')
        (b / 'p.html').write_text('from b', encoding='utf-8')
        page = StaticPage(a / 'p.html')
        page.page_dir = b  # what the chat's point() does
        got = page.answer(Request('GET', '/', {}, b''))
        check(got is not None and got.body == b'from b', 'a one-file page is served from its moved page_dir',
              got and got.body)
    if os.environ.get('LAB_REAL_AGENT') != '1':
        print('LAB_REAL_AGENT is not 1: the real claude -p turn skipped (it costs a model turn)')
        return
    if not shutil.which('claude'):
        print('no claude here: the real claude -p turn skipped')
        return
    word = 'Heading ' + secrets.token_hex(3)
    with tempfile.TemporaryDirectory(prefix='lab-page-agent-', ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        root = make_project(tmp)
        adapter = StaticPage(root / 'concept.html')
        adapter.chat_dir = lambda _root: tmp / 'labs'
        c = chat.Chat(adapter, root=root)  # the real agent: chat.AGENT
        srv, c = chat.serve(adapter, chat=c)
        try:
            c.say(f'Change the big heading of the page in concept.html so it reads exactly "{word}". '
                  'Change nothing else.', wait=True)
            said = [ln['text'] for ln in c.lines if ln['who'] in ('agent', 'lab')]
            print('the agent said: ' + ' | '.join(said))
            check(c.changed() == ['concept.html'], 'the agent changed concept.html in its lab worktree', c.changed())
            served = urllib.request.urlopen(f'{c.base}/?t={c.token}', timeout=10).read().decode()
            check(word in served, 'the lab serves the edited page at /', served[:300])
            check('Old heading' in (root / 'concept.html').read_text(), "the person's checkout is unchanged")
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
