"""F11: `python3 -m lab --adapter PATH [--chat] [--port N] [--bind ADDR]` starts the lab (or the lab chat) for a
project's adapter and prints the URL to open; the URL serves /lab (or /lab/chat)."""
import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELLO = ROOT / 'examples' / 'hello'
FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def call(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8')


def first_line(proc, seconds=20):
    """The process's first printed line, or '' when it prints none in time (it is then killed)."""
    got = []
    t = threading.Thread(target=lambda: got.append(proc.stdout.readline()), daemon=True)
    t.start()
    t.join(seconds)
    if not got:
        proc.kill()
        return ''
    return got[0].strip()


def start(*args):
    return subprocess.Popen([sys.executable, '-m', 'lab', *args], cwd=ROOT, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def stop(proc):
    proc.kill()
    proc.wait(10)
    proc.stdout.close()
    proc.stderr.close()


# --- the lab
proc = start('--adapter', str(HELLO), '--port', '0', '--bind', '127.0.0.1')
try:
    line = first_line(proc)
    check(line.startswith('lab: http://127.0.0.1:') and line.endswith('/lab?t=lab'), f'it prints the /lab URL: {line!r}')
    if line.startswith('lab: '):
        url = line[len('lab: '):]
        check(not url.split(':')[2].startswith('0/'), 'the free port it took is printed, not 0')
        status, page = call(url)
        check(status == 200 and 'data-w="phone"' in page, 'the printed URL serves the /lab frame')
        status, page = call(url.replace('/lab?', '/?'))
        check(status == 200 and page == (HELLO / 'page' / 'index.html').read_text(encoding='utf-8'),
              "/ serves the hello project's page")
finally:
    stop(proc)

# --- the lab chat
proc = start('--adapter', str(HELLO / 'adapter.py'), '--chat', '--port', '0', '--token', 'sesame')
try:
    line = first_line(proc)
    check(line.startswith('lab chat: http://127.0.0.1:') and line.endswith('/lab/chat?t=sesame'),
          f'with --chat it prints the /lab/chat URL with the token: {line!r}')
    if line.startswith('lab chat: '):
        url = line[len('lab chat: '):]
        status, page = call(url)
        check(status == 200 and 'id="chat"' in page, 'the printed URL serves the chat page')
        check(call(url.replace('t=sesame', 't=lab'))[0] == 403, 'another token gets 403')
        status, body = call(url.replace('/lab/chat?', '/lab/chats?'))  # F20: --chat is the chat list
        try:
            listed = json.loads(body)
        except ValueError:
            listed = None
        check(status == 200 and isinstance(listed, list) and len(listed) == 1 and listed[0].get('open'),
              f'with --chat /lab/chats answers the chat list, one chat open: {status} {body[:120]!r}')
finally:
    stop(proc)

# --- a wrong adapter: one line, no traceback, exit 2
r = subprocess.run([sys.executable, '-m', 'lab', '--adapter', str(ROOT / 'no-such-adapter')], cwd=ROOT,
                   capture_output=True, text=True, timeout=30)
check(r.returncode == 2 and 'cannot load the adapter' in r.stderr and 'Traceback' not in r.stderr,
      f'a missing adapter says so and exits 2: {r.returncode} {r.stderr.strip()!r}')

# --- a port already taken: one line, no traceback, exit 2
import socket  # noqa: E402
taken = socket.socket()
taken.bind(('127.0.0.1', 0))
taken.listen()
try:
    r = subprocess.run([sys.executable, '-m', 'lab', '--adapter', str(HELLO), '--port', str(taken.getsockname()[1])],
                       cwd=ROOT, capture_output=True, text=True, timeout=30)
finally:
    taken.close()
check(r.returncode == 2 and 'cannot listen' in r.stderr and 'Traceback' not in r.stderr,
      f'a taken port says so and exits 2: {r.returncode} {r.stderr.strip()!r}')

if FAILED:
    print(f'{len(FAILED)} failed')
    sys.exit(1)
print('all ok')
