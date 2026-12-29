#!/usr/bin/env python3
"""F39b: Keep it in a plain git repo (no runner.toml, no file_task) puts the change into the project's checked-out
branch: a commit when the checkout is clean, uncommitted edits when it has edits of its own; the chat says where."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat as C  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def main():
    tmp = Path(tempfile.mkdtemp(prefix='lab-keep-plain-'))
    os.environ['XDG_CACHE_HOME'] = str(tmp / 'cache')
    for k, v in (('GIT_AUTHOR_NAME', 't'), ('GIT_AUTHOR_EMAIL', 't@t'), ('GIT_COMMITTER_NAME', 't'),
                 ('GIT_COMMITTER_EMAIL', 't@t')):
        os.environ.setdefault(k, v)
    os.environ.pop('AGENT_LAB_RUNNER', None)
    d = tmp / 'p'
    (d / 'page').mkdir(parents=True)
    (d / 'page' / 'index.html').write_text('<h1>Hi</h1>\n')
    (d / 'notes.txt').write_text('a\n')
    for args in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'base']):
        subprocess.run(['git', *args], cwd=d, check=True, capture_output=True)
    page = Adapter(name='p', page_dir=d / 'page')
    agent = [sys.executable, '-c', 'open("page/index.html", "a").write("<p>lab</p>\\n")']
    chat = C.Chat(page, root=d, agent=agent)
    chat.say('add a line', wait=True)
    kept = chat.keep('add a line')
    check(kept['ok'] and kept.get('applied'), 'Keep it applied the change')
    check('<p>lab</p>' in (d / 'page' / 'index.html').read_text(), 'the change is in the project files')
    log = subprocess.run(['git', 'log', '--format=%s', '-1'], cwd=d, capture_output=True, text=True).stdout
    check('add a line' in log, 'committed on the checked-out branch: ' + log.strip())
    check('committed to your branch' in chat.lines[-1]['text'], 'the chat says where: ' + chat.lines[-1]['text'])
    check(Path(kept['patch']).is_file(), 'the patch is kept')

    (d / 'notes.txt').write_text('b\n')  # the person's own uncommitted edit
    (chat.worktree / 'page' / 'index.html').write_text('<h1>Again</h1>\n<p>lab</p>\n')
    kept = chat.keep('again')
    check(kept['ok'] and kept.get('applied'), 'Keep it applied with uncommitted edits')
    check('Again' in (d / 'page' / 'index.html').read_text(), 'the second change is in the files')
    log = subprocess.run(['git', 'log', '--format=%s', '-1'], cwd=d, capture_output=True, text=True).stdout
    check('again' not in log, 'not committed over the person\'s edits')
    check('uncommitted' in chat.lines[-1]['text'], 'the chat says it is uncommitted: ' + chat.lines[-1]['text'])
    check((d / 'notes.txt').read_text() == 'b\n', 'the person\'s edit is untouched')

    # T46: a real conflict: the person commits their own version of the same line, then Keep it
    subprocess.run(['git', 'checkout', '-q', '--', '.'], cwd=d, check=True)
    (d / 'page' / 'index.html').write_text('<h1>Mine</h1>\n<p>lab</p>\n')
    subprocess.run(['git', 'commit', '-qam', 'mine'], cwd=d, check=True, capture_output=True)
    (chat.worktree / 'page' / 'index.html').write_text('<h1>Theirs</h1>\n<p>lab</p>\n')
    kept = chat.keep('clash')
    text = (d / 'page' / 'index.html').read_text()
    check(kept['ok'] and kept.get('applied'), 'Keep it applied with conflict marks: ' + chat.lines[-1]['text'])
    check('<<<<<<<' in text and 'Mine' in text and 'Theirs' in text, 'the file holds real conflict marks')
    check('conflict marks' in chat.lines[-1]['text'], 'the chat says to check the conflict marks')
    log = subprocess.run(['git', 'log', '--format=%s', '-1'], cwd=d, capture_output=True, text=True).stdout
    check(log.strip() == 'mine', 'nothing committed over the conflict')
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
