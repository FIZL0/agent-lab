"""The lab updates itself to new releases (F26), as a run auto-upgrades.

On start and then every hour, it reads the newest release tag (vX.Y.Z) of the lab's repository. When that is newer
than the installed version and the lab is idle (no chat reply in progress), it upgrades the installed copy and
starts again with the same command. A lab run from a checkout (not installed) is left alone: B11 restarts it when its
code changes. Off with --no-update, or the environment variable AGENT_LAB_NO_UPDATE set to anything but 0/empty.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from typing import Callable

REPO = 'https://github.com/FIZL0/agent-lab'
HOURLY = 3600.0
IDLE_RETRY = 30.0  # a newer release waits for the chat replies in progress: look again this often
TAG = re.compile(r'^v?(\d+)\.(\d+)\.(\d+)$')


def parse(version: str) -> tuple[int, int, int] | None:
    m = TAG.match(version.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def off(env=None) -> bool:
    return (env if env is not None else os.environ).get('AGENT_LAB_NO_UPDATE', '') not in ('', '0')


def installed_version() -> str | None:
    """The installed agent-lab's version, or None when the lab runs from a checkout."""
    if 'site-packages' not in os.path.abspath(__file__).split(os.sep):  # a checkout (or an editable install)
        return None
    try:
        from importlib import metadata
        return metadata.version('agent-lab')
    except Exception:
        return None


def latest_tag(repo: str = REPO) -> str | None:
    """The newest vX.Y.Z tag of the repository, read with git ls-remote; None when it cannot be read."""
    try:
        out = subprocess.run(['git', 'ls-remote', '--tags', '--refs', repo], capture_output=True, text=True,
                             timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    tags = [line.rsplit('refs/tags/', 1)[-1] for line in out.splitlines() if 'refs/tags/' in line]
    tags = [t for t in tags if parse(t)]
    return max(tags, key=parse) if tags else None


def find_uv() -> str | None:
    """B24: uv on PATH, or where its installer puts it: a lab started by a service or a launcher may not have
    ~/.local/bin on its PATH, and then a uv-tool install could never upgrade itself."""
    found = shutil.which('uv')
    if found:
        return found
    for p in ('~/.local/bin/uv', '~/.cargo/bin/uv'):
        p = os.path.expanduser(p)
        if os.access(p, os.X_OK):
            return p
    return None


def pip_upgrade(tag: str, repo: str = REPO) -> bool:
    """Install that release over the running copy, with the pip of the Python the lab runs on (pipx's or uv's venv).
    Venvs made by uv (uv tool, or pipx on its uv backend) have no pip: those are upgraded with `uv pip` (T39)."""
    spec = f'agent-lab @ git+{repo}@{tag}'
    try:
        r = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '--upgrade', spec],
                           capture_output=True, text=True, timeout=900)
        uv = find_uv()
        if r.returncode and 'No module named pip' in (r.stderr or '') and uv:
            r = subprocess.run([uv, 'pip', 'install', '-q', '--upgrade', '--python', sys.executable, spec],
                               capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as e:
        print(f'lab: update to {tag} failed: {e}', file=sys.stderr, flush=True)
        return False
    if r.returncode:
        print(f'lab: update to {tag} failed: {(r.stderr or r.stdout).strip()[-300:]}', file=sys.stderr, flush=True)
    return r.returncode == 0


def restart() -> None:
    os.execv(sys.executable, [sys.executable] + sys.orig_argv[1:])


class Updater:
    """Checks for a newer release and upgrades when idle. Every outside step can be swapped (the test fakes them)."""

    def __init__(self, busy: Callable[[], bool] = lambda: False, current: Callable[[], str | None] = installed_version,
                 latest: Callable[[], str | None] = latest_tag, upgrade: Callable[[str], bool] = pip_upgrade,
                 restart: Callable[[], None] = restart, before_restart: Callable[[], None] = lambda: None,
                 every: float = HOURLY, idle_retry: float = IDLE_RETRY):
        self.busy, self.current, self.latest = busy, current, latest
        self.upgrade, self.restart, self.before_restart = upgrade, restart, before_restart
        self.every, self.idle_retry = every, idle_retry
        self.stopped = threading.Event()
        self.waiting = None  # a newer tag held back while the lab is busy

    def newer(self) -> str | None:
        cur = self.current()
        if not cur or not parse(cur):
            return None
        tag = self.latest()
        return tag if tag and parse(tag) > parse(cur) else None

    def step(self) -> str:
        """One check: 'none' (up to date or unknown), 'busy' (newer, held back), 'failed', or 'restarted'."""
        cur = self.current()
        tag = self.newer() or self.waiting
        # B24: one line per check, so a lab that never updates shows why in its log
        print(f'lab: update check: installed {cur or "checkout"}, newest release '
              f'{tag or "none newer" if cur else "not checked"}', file=sys.stderr, flush=True)
        if not tag:
            return 'none'
        if self.busy():
            self.waiting = tag
            return 'busy'
        self.waiting = None
        print(f'lab: updating to {tag}', flush=True)
        if not self.upgrade(tag):
            print(f'lab: update to {tag} failed; trying again next check', file=sys.stderr, flush=True)
            return 'failed'
        self.before_restart()
        self.restart()
        return 'restarted'

    def run(self) -> None:
        while not self.stopped.is_set():
            try:
                result = self.step()
            except Exception as e:  # a check that fails is tried again next hour, the lab goes on
                print(f'lab: update check failed: {e}', file=sys.stderr, flush=True)
                result = 'none'
            if self.stopped.wait(self.idle_retry if result == 'busy' else self.every):
                return

    def start(self) -> 'Updater':
        threading.Thread(target=self.run, name='lab-update', daemon=True).start()
        return self


def update_checkout(root=None, run=subprocess.run) -> str:
    """F35: before a Lab starts, bring a lab run from a git checkout to its newest commit: fetch, then fast-forward
    when the checkout is on a branch with an upstream and has no uncommitted changes. Returns what happened:
    'updated', 'current', or why it was left as is ('not a checkout', 'changed files', 'no upstream', 'failed')."""
    from pathlib import Path
    root = Path(root) if root else Path(__file__).resolve().parent.parent

    def git(*args):
        return run(['git', '-C', str(root), *args], capture_output=True, text=True, timeout=120)

    try:
        if not (root / '.git').exists():
            return 'not a checkout'
        if git('status', '--porcelain', '--untracked-files=no').stdout.strip():
            return 'changed files'
        if git('rev-parse', '--abbrev-ref', '@{upstream}').returncode:
            return 'no upstream'
        before = git('rev-parse', 'HEAD').stdout.strip()
        if git('fetch', '-q').returncode or git('merge', '-q', '--ff-only', '@{upstream}').returncode:
            return 'failed'
        return 'updated' if git('rev-parse', 'HEAD').stdout.strip() != before else 'current'
    except (OSError, subprocess.SubprocessError):
        return 'failed'


def update_before_start(env=None) -> str:
    """F35: the update a Lab takes before it starts: its checkout's newest commit, or the newest release when
    installed. Off as the hourly check is (AGENT_LAB_NO_UPDATE)."""
    if off(env):
        return 'off'
    if installed_version() is None:
        return update_checkout()
    tag = Updater().newer()
    return ('updated' if pip_upgrade(tag) else 'failed') if tag else 'current'
