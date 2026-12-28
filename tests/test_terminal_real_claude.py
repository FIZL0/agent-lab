"""T38: the check F27c skipped: type into the real claude session in a chat's Terminal frame.

Starts the chat's ttyd terminal (lab.chat.Terminals, its real `claude --continue` command) in a scratch folder,
speaks ttyd's websocket protocol as the page's frame does (stdlib only), types a prompt and waits for claude's
answer on the screen. Runs only with LAB_REAL_AGENT=1 (it costs model turns); skips with a print when ttyd or claude
is missing, or claude cannot answer (a usage limit).
"""
import base64
import json
import os
import re
import shutil
import socket
import struct
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab.chat import Terminals  # noqa: E402


def ws_connect(port: int) -> socket.socket:
    s = socket.create_connection(('127.0.0.1', port), timeout=10)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f'GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
               f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: tty\r\n\r\n').encode())
    head = b''
    while b'\r\n\r\n' not in head:
        head += s.recv(1)
    assert b' 101 ' in head.split(b'\r\n')[0], head
    return s


def ws_send(s: socket.socket, data: bytes, first: int = 0x82) -> None:
    mask = os.urandom(4)
    n = len(data)
    hdr = bytes([first]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n))
    s.sendall(hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))


def ws_recv(s: socket.socket) -> bytes:
    def exact(n):
        b = b''
        while len(b) < n:
            c = s.recv(n - len(b))
            if not c:
                raise ConnectionError('closed')
            b += c
        return b
    a, b = exact(2)
    n = b & 0x7f
    if n == 126:
        n = struct.unpack('>H', exact(2))[0]
    elif n == 127:
        n = struct.unpack('>Q', exact(8))[0]
    data = exact(n)
    op = a & 0x0f
    if op == 0x9:  # ping: answer, as a browser does
        ws_send(s, data, 0x8A)
        return b''
    if op == 0x8:
        raise ConnectionError(f'closed by ttyd: {data!r}')
    return data


def screen_until(s, pattern, seconds) -> tuple[bool, str]:
    text, end = '', time.monotonic() + seconds
    while time.monotonic() < end:
        s.settimeout(max(0.1, end - time.monotonic()))
        try:
            m = ws_recv(s)
        except socket.timeout:
            break
        except ConnectionError as e:
            text += f'\n[{e}]'
            break
        if m[:1] == b'0':
            text += m[1:].decode(errors='replace')
            plain = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07', ' ', text)
            if re.search(pattern, plain):
                return True, plain
    return False, re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', ' ', text)


def main() -> int:
    if os.environ.get('LAB_REAL_AGENT') != '1' or not shutil.which('ttyd') or not shutil.which('claude'):
        print('skip: needs LAB_REAL_AGENT=1 (it costs model turns), ttyd and claude')
        return 0
    cwd = Path(tempfile.mkdtemp(prefix='lab-term-'))
    terms = Terminals()
    try:
        # as in the lab: the chat's Say runs `claude -p` turns in the worktree first; the Terminal resumes them
        import subprocess
        seed = subprocess.run(['claude', '-p', 'Remember the word KIWI. Reply only: ok'], cwd=cwd, timeout=180,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if seed.returncode != 0:
            print('skip: claude -p could not answer here:', (seed.stdout + seed.stderr).strip()[-200:])
            return 0
        r = terms.open('t38', cwd)
        assert r['ok'], r
        s = ws_connect(r['port'])
        ws_send(s, json.dumps({'AuthToken': '', 'columns': 120, 'rows': 40}).encode())
        ok, plain = screen_until(s, r'(?i)to\s+confirm|for\s+shortcuts', 60)
        assert ok, f'claude showed no prompt: {plain[-500:]!r}'
        if re.search(r'(?i)to\s+confirm', plain):  # a new folder asks to be trusted first: pick Yes (the 2nd line)
            time.sleep(1)
            ws_send(s, b'0\x1bOB')
            screen_until(s, r'(?!)', 1)
            ws_send(s, b'0\r')
        ok, plain = screen_until(s, r'(?i)for\s+shortcuts|no\s+conversation', 30)
        resumed = not re.search(r'(?i)no\s+conversation', plain)
        if resumed:
            ask, want = b'Which word did I ask you to remember? Reply with it in capitals glued to 71, like WORD71', r'KIWI71'
        else:
            # interactive `claude --continue` does not list `claude -p` turns (seen 2026-12-28, claude 2.x);
            # the Terminal's fallback (B21) starts a new session, so check typing there
            print('note: claude --continue did not resume the claude -p chat turn; checking the new session')
            screen_until(s, r'(?!)', 10)  # its welcome screen animates; let it settle
            ask, want = b'Reply only with the word PEAR glued to 71, in capitals', r'PEAR71'
        time.sleep(2)
        ws_send(s, b'0' + ask)
        time.sleep(1)
        ws_send(s, b'0\r')
        ok, plain = screen_until(s, want, 180)
        if not ok:
            print('FAIL: claude did not answer what was typed, or lost the chat turn:', repr(plain[-800:]))
            return 1
        print('ok: typed into the real claude session in the Terminal; it answered'
              + (' and remembered the chat turn' if resumed else ' (a new session, not the chat\'s turns)'))
        return 0
    finally:
        terms.close()
        shutil.rmtree(cwd, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
