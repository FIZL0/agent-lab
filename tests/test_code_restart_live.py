"""B19: a running Lab (python3 -m lab --chat, as the run's Lab tool starts it) starts again by itself within a minute
when a commit that changes only lab/*.html lands on its checkout (what B16 did, which the Lab missed for ten hours).

It copies the checkout to a temp folder, starts the Lab there on a free port, commits a change to lab/chat.html and
waits for the Lab to print its URL a second time (the restart). LAB_CHECKOUT=<path> runs it against another checkout."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(os.environ.get('LAB_CHECKOUT') or Path(__file__).resolve().parents[1])
if shutil.which('git') is None:
    print('skip: no git')
    sys.exit(0)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def git(root, *args):
    subprocess.run(['git', '-C', str(root), '-c', 'user.name=t', '-c', 'user.email=t@t', *args], check=True,
                   capture_output=True)


ok = False
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / 'lab'
    shutil.copytree(SRC, root, ignore=shutil.ignore_patterns('.git', '__pycache__', '.runner'))
    git(root, 'init', '-q')
    git(root, 'add', '-A')
    git(root, 'commit', '-q', '-m', 'one')
    log = Path(tmp) / 'out.log'
    env = dict(os.environ, AGENT_LAB_NO_UPDATE='1')
    with open(log, 'w') as out:
        proc = subprocess.Popen([sys.executable, '-m', 'lab', '--chat', '--adapter', 'adapters/agent_runner',
                                 '--port', str(free_port()), '--no-update'], cwd=root, stdout=out,
                                stderr=subprocess.STDOUT, env=env)
    try:
        deadline = time.time() + 20
        while time.time() < deadline and 'http://' not in log.read_text():
            time.sleep(0.2)
        started = log.read_text().count('http://')
        page = root / 'lab' / 'chat.html'
        page.write_text(page.read_text() + '\n<!-- B19 -->\n')
        git(root, 'commit', '-q', '-am', 'two: only lab/chat.html')
        deadline = time.time() + 60
        while time.time() < deadline and log.read_text().count('http://') <= started:
            time.sleep(0.5)
        ok = started == 1 and log.read_text().count('http://') >= 2
        if not ok:
            print(log.read_text())
    finally:
        proc.kill()
        proc.wait(10)

print(('ok   ' if ok else 'FAIL ') + 'a running Lab starts again within a minute after a lab/chat.html commit')
sys.exit(0 if ok else 1)
