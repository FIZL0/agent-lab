"""Start the lab (or the lab chat) for a project's adapter and print the URL to open.

    python3 -m lab (--adapter PATH | --page PATH) [--chat] [--port N] [--bind ADDR] [--token T] [--agent CMD]

PATH is the project's adapter.py, or the folder holding it. Without --chat it prints the lab's /lab URL (default port
8790); with --chat the lab chat's /lab/chat URL (default port 8791), with its chat list (several chats, lab/chats.py).
--port 0 picks a free port. Ctrl-C stops it.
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
from lab import update
from lab import chats as lab_chats
from lab import labs as lab_labs
from lab.adapter import StaticPage, load

PORTS = {False: 8790, True: 8791}  # the default port of the lab, and of the lab chat


def open_url(bind: str, port: int, path: str, token: str) -> str:
    """The URL a person opens: a bind to every address is opened on this machine."""
    host = '127.0.0.1' if bind in ('', '0.0.0.0') else bind
    return f'http://{host}:{port}{path}?t={quote(token, safe="")}'


def chats_busy(chats) -> bool:
    """A chat reply, or a set of variations, is in progress in the chat list (none without --chat)."""
    def at_work(c) -> bool:
        vs = getattr(c, 'variations', None)
        return bool(c.busy or (vs is not None and vs.state()['busy']))
    return chats is not None and any(at_work(c) for c in list(chats.chats))


def start_updater(no_update: bool, chats, srv, env=None, save=None, **kw):
    """F26: the update check, unless switched off; it upgrades and restarts only when no chat is busy. `save()` keeps
    the chats before the restart."""
    if no_update or update.off(env):
        return None

    def before() -> None:
        if save is not None:
            try:
                save()
            except Exception as e:  # the restart goes on: the last regular save stands
                print(f'lab: cannot save chats: {e}', file=sys.stderr, flush=True)
        srv.server_close()

    return update.Updater(busy=lambda: chats_busy(chats), before_restart=before, **kw).start()


def main(argv: list[str]) -> int:
    if argv and argv[0] in ('open', 'labs', 'stop'):  # F35: saved Labs, started and stopped by agent-lab itself
        return lab_labs.main(argv[0], argv[1:])
    ap = argparse.ArgumentParser(prog='agent-lab', description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--adapter', type=Path, help="the project's adapter.py, or the folder holding it")
    src.add_argument('--page', type=Path,
                     help='F30: a page with no adapter: an .html file, or a folder of page files (no fake answers)')
    ap.add_argument('--chat', action='store_true', help='start the lab chat: the lab with a chat pane and a chat list')
    ap.add_argument('--port', type=int, help='the port (default 8790, or 8791 with --chat; 0 picks a free one)')
    ap.add_argument('--bind', default='127.0.0.1', help='the address to listen on (default 127.0.0.1)')
    ap.add_argument('--token', default=server.TOKEN, help='the token the URL carries (default lab)')
    ap.add_argument('--agent', default=shlex.join(lab_chat.AGENT),
                    help="with --chat: the agent command; the prompt goes last")
    ap.add_argument('--no-update', action='store_true',
                    help='do not update to new releases (also: env AGENT_LAB_NO_UPDATE=1)')
    ap.add_argument('--state', type=Path, help='F35: the saved Lab folder this Lab keeps its chats and record in')
    ap.add_argument('--idle', type=float, default=0, help='F35: stop after this many seconds unused (0: never)')
    a = ap.parse_args(argv)
    port = PORTS[a.chat] if a.port is None else a.port
    if a.adapter is not None:
        from lab.labs import find_adapter
        a.adapter = find_adapter(a.adapter)  # F37: a project folder finds its adapter in the standard places
    try:
        adapter = StaticPage(a.page) if a.page else load(a.adapter)
    except Exception as e:  # a missing or broken adapter: say so in one line, not a traceback
        what = f'the page {a.page}' if a.page else f'the adapter {a.adapter}'
        print(f'lab: cannot load {what}: {e}', file=sys.stderr)
        return 2
    chats = None
    if a.chat and a.page:
        try:
            lab_chat.project_root(adapter)
        except Exception:  # the chat works in a git worktree of the page's checkout
            print(f'lab: --chat needs the page in a git checkout; {a.page} is in none', file=sys.stderr)
            return 2
    try:
        if a.chat:
            chats = lab_chats.Chats(adapter, agent=shlex.split(a.agent))
            srv, _ = lab_chats.serve(adapter, port, a.bind, a.token, chats)  # the chat list: several chats
        else:
            srv = server.serve(adapter, port, a.bind, a.token)
    except OSError as e:  # the port is taken, or the address is not this machine's
        print(f'lab: cannot listen on {a.bind}:{port}: {e.strerror or e}', file=sys.stderr)
        return 2
    path = '/lab/chat' if a.chat else '/lab'
    srv.lab.home = path  # B10: the run page's Lab link opens / with no token: it lands here
    if chats is not None and a.state:  # before the restart watchers start, so a restart cannot cut it short
        lab_labs.restore_chats(chats, a.state / 'chats.json')  # F35: the saved Lab's chats and their changes
        lab_labs.prune_worktrees(chats)
    save = (lambda: lab_labs.save_chats(chats, a.state / 'chats.json')) if chats is not None and a.state else None
    # B11: a fix merged into the lab's checkout goes live by itself, once no chat's agent is at work
    server.restart_on_code_change(srv, busy=lambda: chats_busy(chats), save=save)
    start_updater(a.no_update, chats, srv, save=save)  # F26: new releases go live by themselves, between chat replies
    url = open_url(a.bind, srv.server_address[1], path, a.token)
    print(('lab chat: ' if a.chat else 'lab: ') + url, flush=True)
    if a.state or a.idle:
        lab_labs.keep(srv, chats, a.state.resolve() if a.state else None, url, a.idle)
        return 0
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
    return 0


def cli() -> None:
    """The installed `agent-lab` command (pyproject.toml): the same as python3 -m lab."""
    sys.exit(main(sys.argv[1:]))


if __name__ == '__main__':
    cli()
