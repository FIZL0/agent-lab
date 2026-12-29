"""Saved Labs (F35): agent-lab starts, stops and keeps its Labs by itself, for any project, with no host running.

    agent-lab open (--adapter PATH | --page PATH) [--lab NAME] [--chat] [--idle SECONDS]   print the Lab's URL
    agent-lab labs [--adapter PATH | --page PATH]     the saved Labs (all projects, or one), * on the running one
    agent-lab stop (--adapter PATH | --page PATH)     stop the project's running Lab (its saved state stays)

- open: when that project's Lab of that name is running, prints its URL. Otherwise it brings agent-lab to its newest
  commit (or release, when installed), stops the project's other running Lab (one runs per project), and starts this
  one in the background; it prints the URL once the Lab listens.
- A saved Lab is a folder under the Lab home (env AGENT_LAB_HOME, default ~/.local/state/agent-lab):
  projects/<project>/labs/<name>/ with lab.json (what it serves), chats.json (its chats: their lines, names and
  worktrees, so the changes made in them come back) and lab.log. projects/<project>/running.json names the running one.
- A running Lab stops by itself after --idle seconds (default 900) with no use: a page's own polling is not use, and
  a chat reply in progress is. It saves its chats on the way out and takes its running.json with it. A running.json
  whose process is gone is removed when seen, and git worktrees a removed folder left are pruned.
- A host (a tool that offers Labs) only runs `agent-lab open ...` and opens the URL it prints.
- F37, the one way every project and host launches the lab: `agent-lab open --adapter . --chat --tailnet [--json]`.
  --adapter takes the project folder (its adapter is found at adapter.py, lab/adapter.py or tools/lab/adapter.py).
  --tailnet also serves the Lab over HTTPS on the tailnet (tailscale serve, a stable port per project, 10100-10899),
  so a phone reaches it at its own address, page at the root; that https URL is printed. The tailnet address ends
  when the Lab stops (idle, `agent-lab stop`). --json prints {"url", "local", "tailnet"} on one line.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from lab import update

IDLE = 900.0  # s with no use before a running Lab stops
START_WAIT = 60.0  # s open waits for a started Lab to listen
NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')
ROOT = Path(__file__).resolve().parent.parent


def home(env=None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get('AGENT_LAB_HOME') or Path.home() / '.local' / 'state' / 'agent-lab')


def project_key(source: Path) -> str:
    """The project's folder name: the served path's name and a short hash of where it is."""
    p = Path(source).resolve()
    base = p.parent.name if p.suffix in ('.py', '.html') else p.name
    return f"{re.sub(r'[^A-Za-z0-9._-]', '-', base) or 'project'}-{hashlib.sha256(str(p).encode()).hexdigest()[:8]}"


def project_dir(source: Path, env=None) -> Path:
    return home(env) / 'projects' / project_key(source)


def lab_dir(source: Path, name: str, env=None) -> Path:
    return project_dir(source, env) / 'labs' / name


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie child of this process is gone too
        return Path(f'/proc/{pid}/stat').read_text().split(') ', 1)[1][:1] != 'Z'
    except (OSError, IndexError):
        return True


def running(pdir: Path) -> dict | None:
    """The project's running Lab ({pid, port, url, lab}), or None; a record whose process is gone is removed."""
    f = pdir / 'running.json'
    try:
        rec = json.loads(f.read_text())
    except (OSError, ValueError):
        return None
    if isinstance(rec, dict) and isinstance(rec.get('pid'), int) and alive(rec['pid']):
        return rec
    f.unlink(missing_ok=True)
    return None


def write_running(pdir: Path, rec: dict) -> None:
    pdir.mkdir(parents=True, exist_ok=True)
    tmp = pdir / f'running.json.{os.getpid()}'
    tmp.write_text(json.dumps(rec))
    tmp.replace(pdir / 'running.json')


def drop_running(pdir: Path, pid: int) -> None:
    """Remove running.json when it is this process's."""
    try:
        if json.loads((pdir / 'running.json').read_text()).get('pid') == pid:
            (pdir / 'running.json').unlink(missing_ok=True)
    except (OSError, ValueError, AttributeError):
        pass


def stop_pid(pid: int, wait: float = 10.0) -> None:
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    end = time.monotonic() + wait
    while time.monotonic() < end and alive(pid):
        time.sleep(0.1)
    if alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


# --- inside a running Lab: its saved chats, its record, its idle stop ---

def save_chats(chats, path: Path) -> None:
    """The chat list as JSON: each chat's id, name, lines and worktree, and which is open."""
    items = []
    for c in list(chats.chats):
        with c.lock:
            lines = list(c.lines)
        items.append({'id': c.id, 'title': c.title, 'lines': lines, 'branch': c.branch, 'session': c.session,
                      'worktree': str(c.worktree) if c.worktree else ''})
    data = {'made': chats.made, 'open': chats.open.id if chats.open else '', 'chats': items}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, default=str))
    tmp.replace(path)


def restore_chats(chats, path: Path) -> int:
    """Put the saved chats back (a worktree whose folder is gone comes back as a chat with no changes); how many."""
    from lab.chats import ListedChat
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return 0
    got = []
    for item in data.get('chats') or []:
        wt = Path(item['worktree']) if item.get('worktree') and Path(item['worktree']).is_dir() else None
        try:
            c = ListedChat(chats, str(item['id']), agent=chats.agent, worktree=wt) if wt else \
                ListedChat(chats, str(item['id']), agent=chats.agent)
        except Exception:
            c = ListedChat(chats, str(item['id']), agent=chats.agent)
        c.lines = list(item.get('lines') or [])
        for ln in c.lines:  # no turn is waiting for it any more: the chat offers Send again
            ln.pop('queued', None)
        if wt:  # the agent's session is of that folder: the next turn and the terminal go on with it
            c.session = item.get('session') or ''
        c.title = item.get('title') or ''
        c.url = chats.url
        c.view = chats.view
        got.append(c)
    if not got:
        return 0
    with chats.showing:
        with chats.lock:
            chats.chats = got
            chats.made = max(int(data.get('made') or 0), len(got))
        chats.open = next((c for c in got if c.id == data.get('open')), got[-1])
        chats.show(chats.open.shown())
    return len(got)


def prune_worktrees(chats) -> None:
    """Git's records of lab worktrees whose folders are gone: no stale copies left behind."""
    try:
        subprocess.run(['git', '-C', str(chats.root), 'worktree', 'prune'], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def idle_for(srv, chats, now: float | None = None) -> float:
    """Seconds since the Lab was last used; 0 while a chat reply is in progress."""
    if chats is not None and any(c.busy for c in list(chats.chats)):
        srv.lab.used = time.monotonic()
        return 0.0
    return (time.monotonic() if now is None else now) - srv.lab.used


def keep(srv, chats, state: Path | None, url: str, idle: float, look: float = 5.0) -> None:
    """The running Lab's main loop: record it, save its chats, stop after `idle` s unused (or on SIGTERM)."""
    pdir = state.parent.parent if state else None
    if pdir:
        write_running(pdir, {'pid': os.getpid(), 'port': srv.server_address[1], 'url': url, 'lab': state.name})
        tailnet_repoint(pdir, srv.server_address[1])
    def on_term(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    saved = ''
    try:
        while True:
            time.sleep(look)
            if chats is not None and state is not None:
                now = json.dumps([(c.id, c.title, len(c.lines), str(c.worktree), c.session, c.busy)
                                  for c in list(chats.chats)])
                if now != saved:
                    save_chats(chats, state / 'chats.json')
                    saved = now
            if idle and idle_for(srv, chats) >= idle:
                from lab.chat import tmux_working
                if chats is not None and any(c.worktree and c.session and tmux_working(c.worktree)
                                             for c in list(chats.chats)):
                    srv.lab.used = time.monotonic()  # Claude Code works on in a terminal no page shows
                    continue
                print(f'lab: stopped after {int(idle)} s unused', flush=True)
                break
    except KeyboardInterrupt:
        pass
    finally:
        if chats is not None and state is not None:
            try:
                save_chats(chats, state / 'chats.json')
            except Exception as e:
                print(f'lab: cannot save chats: {e}', file=sys.stderr, flush=True)
        if pdir:
            drop_running(pdir, os.getpid())
            tailnet_off(pdir)  # F37: no tailnet address left pointing at a stopped Lab
        srv.stop()


# --- the commands ---

ADAPTER_PLACES = ('adapter.py', 'lab/adapter.py', 'tools/lab/adapter.py')  # F37: where a project keeps its adapter


def find_adapter(path: Path) -> Path:
    """F37: the adapter for `path`: an adapter.py as given, or the first of ADAPTER_PLACES in a project folder that
    defines ADAPTER (agent-lab's own lab/adapter.py is the core, not an adapter). `path` itself when none is found."""
    path = Path(path)
    if not path.is_dir():
        return path
    for rel in ADAPTER_PLACES:
        f = path / rel
        try:
            if f.is_file() and re.search(r'^ADAPTER\s*[:=]', f.read_text(errors='replace'), re.M):
                return f
        except OSError:
            continue
    return path


def source_of(a) -> tuple[str, Path]:
    return ('--page', a.page.resolve()) if a.page else ('--adapter', find_adapter(a.adapter).resolve())


# --- F37: the Lab on the tailnet, over HTTPS, so a phone reaches it (tailscale serve) ---

TAILNET_PORTS = (10100, 10899)  # a project's stable HTTPS port is in this range (iFizBox's own 10000-10004 stay free)


def tailnet_port(source: Path) -> int:
    lo, hi = TAILNET_PORTS
    return lo + int(hashlib.sha256(project_key(source).encode()).hexdigest(), 16) % (hi - lo + 1)


def tailscale(*args, timeout: float = 20.0) -> subprocess.CompletedProcess:
    return subprocess.run(['tailscale', *args], capture_output=True, text=True, timeout=timeout)


def tailnet_name() -> str:
    """This machine's name on the tailnet (host.tailnet.ts.net); RuntimeError when Tailscale is not up."""
    try:
        r = tailscale('status', '--json')
        name = (json.loads(r.stdout).get('Self') or {}).get('DNSName', '').rstrip('.') if r.returncode == 0 else ''
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise RuntimeError(f'tailscale is not available: {e}') from e
    if not name:
        raise RuntimeError('tailscale is not up: ' + (r.stderr.strip() or 'no name on the tailnet'))
    return name


def tailnet_on(pdir: Path, source: Path, local: str) -> str:
    """Serve the running Lab at `local` on the tailnet over HTTPS; its https URL (same path and query)."""
    from urllib.parse import urlsplit
    u = urlsplit(local)
    port = tailnet_port(source)
    name = tailnet_name()
    r = tailscale('serve', '--bg', f'--https={port}', f'http://127.0.0.1:{u.port}')
    if r.returncode != 0:
        raise RuntimeError('tailscale serve failed: ' + (r.stderr.strip() or r.stdout.strip()))
    url = f'https://{name}:{port}{u.path or "/"}' + (f'?{u.query}' if u.query else '')
    (pdir / 'tailnet.json').write_text(json.dumps({'port': port, 'url': url, 'local': local}))
    return url


def tailnet_repoint(pdir: Path, port: int) -> bool:
    """B23: a Lab that restarted itself (an update's execv) listens on a new port: point the project's tailscale
    serve at it again. True when it was re-pointed."""
    from urllib.parse import urlsplit, urlunsplit
    f = pdir / 'tailnet.json'
    try:
        rec = json.loads(f.read_text())
        u = urlsplit(rec['local'])
        if u.port == port:
            return False
        r = tailscale('serve', '--bg', f"--https={rec['port']}", f'http://127.0.0.1:{port}')
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return False
    if r.returncode != 0:
        print(f'lab: tailscale serve failed: {r.stderr.strip()}', file=sys.stderr, flush=True)
        return False
    rec['local'] = urlunsplit(u._replace(netloc=f'{u.hostname}:{port}'))
    f.write_text(json.dumps(rec))
    return True


def tailnet_off(pdir: Path) -> None:
    """End the project's tailscale serve, when it has one."""
    f = pdir / 'tailnet.json'
    try:
        port = json.loads(f.read_text())['port']
    except (OSError, ValueError, KeyError, TypeError):
        return
    try:
        tailscale('serve', f'--https={port}', 'off')
    except (OSError, subprocess.SubprocessError):
        pass
    f.unlink(missing_ok=True)


def open_lab(flag: str, source: Path, name: str = 'default', chat: bool = False, idle: float = IDLE,
             env=None, do_update: bool = True, python: str = sys.executable) -> str:
    """The URL of that project's Lab `name`, started when it is not running. Raises RuntimeError when it fails."""
    if not NAME.match(name):
        raise RuntimeError(f'a Lab name is letters, digits, . _ -: {name!r}')
    pdir = project_dir(source, env)
    rec = running(pdir)
    if rec and rec.get('lab') == name:
        return rec['url']
    if do_update:
        said = update.update_before_start(env)
        if said not in ('current', 'off', 'not a checkout'):
            print(f'lab: update: {said}', file=sys.stderr, flush=True)
    if rec:  # one Lab runs per project: the other one saves its state and stops
        stop_pid(rec['pid'])
        running(pdir)
    ldir = lab_dir(source, name, env)
    ldir.mkdir(parents=True, exist_ok=True)
    (ldir / 'lab.json').write_text(json.dumps({'source': str(source), 'kind': flag[2:], 'chat': chat}))
    cmd = [python, '-m', 'lab', flag, str(source), '--port', '0', '--state', str(ldir), '--idle', str(idle)]
    if chat:
        cmd.append('--chat')
    penv = dict(os.environ if env is None else env)
    penv['PYTHONPATH'] = os.pathsep.join(filter(None, [str(ROOT), penv.get('PYTHONPATH', '')]))
    with open(ldir / 'lab.log', 'ab') as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=penv, cwd=str(ROOT),
                                start_new_session=True)
    end = time.monotonic() + START_WAIT
    while time.monotonic() < end:
        rec = running(pdir)
        if rec and rec.get('pid') == proc.pid:
            return rec['url']
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    if proc.poll() is None:
        stop_pid(proc.pid)
    tail = (ldir / 'lab.log').read_text(errors='replace').strip().splitlines()[-3:]
    raise RuntimeError('the Lab did not start: ' + (' | '.join(tail) or 'no output'))


def list_labs(env=None, source: Path | None = None) -> list[dict]:
    """Every saved Lab: project, name, what it serves, and whether it runs (its URL then)."""
    root = home(env) / 'projects'
    pdirs = [project_dir(source, env)] if source else sorted(p for p in root.glob('*') if p.is_dir())
    out = []
    for pdir in pdirs:
        rec = running(pdir)
        for ldir in sorted((pdir / 'labs').glob('*')):
            try:
                info = json.loads((ldir / 'lab.json').read_text())
            except (OSError, ValueError):
                info = {}
            on = bool(rec and rec.get('lab') == ldir.name)
            out.append({'project': pdir.name, 'lab': ldir.name, 'source': info.get('source', ''),
                        'running': on, 'url': rec['url'] if on else ''})
    return out


def main(cmd: str, argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog=f'agent-lab {cmd}', description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=cmd != 'labs')
    src.add_argument('--adapter', type=Path, help="the project's adapter.py, or the folder holding it")
    src.add_argument('--page', type=Path, help='a page with no adapter: an .html file, or a folder of page files')
    if cmd == 'open':
        ap.add_argument('--lab', default='default', help='the saved Lab to open (default: default)')
        ap.add_argument('--chat', action='store_true', help='the Lab with its chat list')
        ap.add_argument('--idle', type=float, default=IDLE, help='stop after this many seconds unused (default 900)')
        ap.add_argument('--no-update', action='store_true', help='do not update agent-lab before starting')
        ap.add_argument('--tailnet', action='store_true',
                        help='F37: also serve it over HTTPS on the tailnet (tailscale serve), so a phone reaches it')
        ap.add_argument('--json', action='store_true', help='F37: print one JSON line {url, local, tailnet} for hosts')
    a = ap.parse_args(argv)
    if cmd == 'labs':
        source = source_of(a)[1] if (a.adapter or a.page) else None
        for item in list_labs(source=source):
            print(f"{'*' if item['running'] else ' '} {item['project']}  {item['lab']}  {item['source']}"
                  + (f"  {item['url']}" if item['url'] else ''))
        return 0
    flag, source = source_of(a)
    if not source.exists():
        print(f'lab: no such path: {source}', file=sys.stderr)
        return 2
    if cmd == 'stop':
        pdir = project_dir(source)
        rec = running(pdir)
        if rec:
            stop_pid(rec['pid'])
            running(pdir)
            print(f"lab: stopped {rec.get('lab')}")
        else:
            print('lab: none running')
        tailnet_off(project_dir(source))
        return 0
    try:
        local = open_lab(flag, source, a.lab, a.chat, a.idle, do_update=not a.no_update)
    except RuntimeError as e:
        print(f'lab: {e}', file=sys.stderr)
        return 2
    url, tailnet = local, ''
    if a.tailnet:
        try:
            url = tailnet = tailnet_on(project_dir(source), source, local)
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            print(f'lab: not on the tailnet: {e}', file=sys.stderr)
            if a.json:
                print(json.dumps({'url': local, 'local': local, 'tailnet': '', 'error': str(e)}), flush=True)
                return 3
            print(local, flush=True)
            return 3
    if a.json:
        print(json.dumps({'url': url, 'local': local, 'tailnet': tailnet}), flush=True)
    else:
        print(url, flush=True)
        if tailnet:
            print(f'lab: here also at {local}', file=sys.stderr, flush=True)
    return 0
