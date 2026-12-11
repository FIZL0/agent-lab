#!/usr/bin/env python3
"""The page a chat's terminal is drawn in, as a run serves it: ttyd's own page with agent-runner's frame script in it
(session_frame.with_head), and the settings ttyd sends its page. Printed as JSON: {"page", "prefs"}.

    python3 adapters/agent_runner/session_page.py [--checkout PATH]

ttyd is started for a moment on 127.0.0.1 to get its page (no command runs: that waits for a socket), then stopped.
It loads agent-runner's code, so the adapter runs it in a process of its own. NAME_MARK stands for the chat's name."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

NAME_MARK = '__LAB_CHAT_NAME__'


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def ttyd_page(ttyd: str, wait: float = 10.0) -> bytes:
    """ttyd's page, from a ttyd started for this and stopped."""
    port = free_port()
    p = subprocess.Popen([ttyd, '-i', '127.0.0.1', '-p', str(port), 'true'], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    try:
        end = time.time() + wait
        while True:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=3) as r:
                    return r.read()
            except OSError:
                if time.time() > end or p.poll() is not None:
                    raise
                time.sleep(0.1)
    finally:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()


def make(checkout: Path, look: str = 'page') -> dict:
    sys.path.insert(0, str(checkout.resolve()))
    from agent_runner import session_frame as F
    ttyd = shutil.which('ttyd')
    if not ttyd:
        raise SystemExit('no ttyd on this machine')
    page = F.with_head(ttyd_page(ttyd), NAME_MARK, look).decode('utf-8')
    opts = F.ttyd_options(look if look != 'page' else 'dark')
    prefs = {opts[i + 1].split('=', 1)[0]: opts[i + 1].split('=', 1)[1] for i in range(0, len(opts), 2)}
    if 'theme' in prefs:
        prefs['theme'] = json.loads(prefs['theme'])
    return {'page': page, 'prefs': prefs}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--checkout', type=Path,
                    default=Path(os.environ.get('AGENT_RUNNER_CHECKOUT') or Path.home() / 'repos' / 'agent-runner'))
    a = ap.parse_args(argv)
    print(json.dumps(make(a.checkout)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
