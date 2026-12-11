"""Start the lab (or the lab chat) for a project's adapter and print the URL to open.

    python3 -m lab --adapter PATH [--chat] [--port N] [--bind ADDR] [--token T] [--agent CMD]

PATH is the project's adapter.py, or the folder holding it. Without --chat it prints the lab's /lab URL (default port
8790); with --chat the lab chat's /lab/chat URL (default port 8791). --port 0 picks a free port. Ctrl-C stops it.
"""
from __future__ import annotations

import argparse
import shlex
import sys
import time
from pathlib import Path
from urllib.parse import quote

from lab import chat as lab_chat
from lab import server
from lab.adapter import load

PORTS = {False: 8790, True: 8791}  # the default port of the lab, and of the lab chat


def open_url(bind: str, port: int, path: str, token: str) -> str:
    """The URL a person opens: a bind to every address is opened on this machine."""
    host = '127.0.0.1' if bind in ('', '0.0.0.0', '::') else bind
    if ':' in host:
        host = f'[{host}]'
    return f'http://{host}:{port}{path}?t={quote(token, safe="")}'


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog='python3 -m lab', description=__doc__.splitlines()[0])
    ap.add_argument('--adapter', type=Path, required=True, help="the project's adapter.py, or the folder holding it")
    ap.add_argument('--chat', action='store_true', help='start the lab chat: the lab with a chat pane beside the page')
    ap.add_argument('--port', type=int, help='the port (default 8790, or 8791 with --chat; 0 picks a free one)')
    ap.add_argument('--bind', default='127.0.0.1', help='the address to listen on (default 127.0.0.1)')
    ap.add_argument('--token', default=server.TOKEN, help='the token the URL carries (default lab)')
    ap.add_argument('--agent', default=shlex.join(lab_chat.AGENT),
                    help="with --chat: the agent command; the prompt goes last")
    a = ap.parse_args(argv)
    port = PORTS[a.chat] if a.port is None else a.port
    try:
        adapter = load(a.adapter)
    except Exception as e:  # a missing or broken adapter: say so in one line, not a traceback
        print(f'lab: cannot load the adapter {a.adapter}: {e}', file=sys.stderr)
        return 2
    if a.chat:
        srv, _ = lab_chat.serve(adapter, port, a.bind, a.token,
                                lab_chat.Chat(adapter, agent=shlex.split(a.agent)))
        print('lab chat: ' + open_url(a.bind, srv.server_address[1], '/lab/chat', a.token), flush=True)
    else:
        srv = server.serve(adapter, port, a.bind, a.token)
        print('lab: ' + open_url(a.bind, srv.server_address[1], '/lab', a.token), flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
