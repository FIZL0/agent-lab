"""B18: the Lab tool starts again when a new commit lands on its checkout, whatever files it changed.

B16 changed only lab/*.html, lab/*.js and adapters/: the old print (mtimes of lab/*.py) stayed the same, so the
running Lab kept its old code for ten hours. The print must change for a change to any lab/ or adapters/ file, and
for a new commit."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import server  # noqa: E402

fails = 0


def check(name, ok):
    global fails
    print(('ok   ' if ok else 'FAIL ') + name)
    fails += not ok


def git(root, *args):
    subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True)


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    for rel in ('lab/server.py', 'lab/chat.html', 'lab/variations.js', 'adapters/x/adapter.py'):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text('a')
    server.ROOT = root
    first = server.code_print()
    for rel in ('lab/chat.html', 'lab/variations.js', 'adapters/x/adapter.py'):
        p = root / rel
        p.write_text('b')
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
        now = server.code_print()
        check(f'a change to {rel} changes the code print', now != first)
        first = now
    if subprocess.run(['git', '--version'], capture_output=True).returncode == 0:
        git(root, 'init', '-q')
        git(root, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'one')
        first = server.code_print()
        git(root, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'two')
        check('a new commit changes the code print', server.code_print() != first)
    else:
        print('skip: no git, the commit check is not run')

sys.exit(1 if fails else 0)
