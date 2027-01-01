"""F26: the lab updates itself to a newer release tag, only when idle, and not when switched off."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import update  # noqa: E402

FAILS = []


def check(name, ok, got=''):
    print(('ok   ' if ok else 'FAIL ') + name + ('' if ok else f': {got!r}'))
    if not ok:
        FAILS.append(name)


def fake(current='0.1.0', tag='v0.2.0', busy=None):
    log = []
    state = {'busy': False} if busy is None else busy
    u = update.Updater(busy=lambda: state['busy'], current=lambda: current, latest=lambda: tag,
                       upgrade=lambda t: log.append(('upgrade', t)) or True,
                       restart=lambda: log.append(('restart',)), every=0.05, idle_retry=0.02)
    return u, log, state


def main() -> int:
    check('parse', update.parse('v1.2.10') == (1, 2, 10) and update.parse('nightly') is None)

    u, log, state = fake()
    state['busy'] = True
    check('busy: holds the newer tag back', u.step() == 'busy' and log == [], log)
    state['busy'] = False
    check('idle: upgrades then restarts', u.step() == 'restarted' and log == [('upgrade', 'v0.2.0'), ('restart',)], log)

    u, log, _ = fake(tag='v0.1.0')
    check('same version: nothing', u.step() == 'none' and log == [], log)
    u, log, _ = fake(tag='v0.0.9')
    check('older tag: nothing', u.step() == 'none' and log == [], log)
    u, log, _ = fake(current=None)
    check('a checkout (no installed version): nothing', u.step() == 'none' and log == [], log)
    u, log, _ = fake(tag=None)
    check('no tag readable: nothing', u.step() == 'none' and log == [], log)

    # the loop: busy at first, then idle -> it upgrades once the chat reply ends
    u, log, state = fake()
    state['busy'] = True
    u.start()
    time.sleep(0.2)
    check('loop: nothing while a reply is in progress', log == [], log)
    state['busy'] = False
    deadline = time.time() + 5
    while not log and time.time() < deadline:
        time.sleep(0.02)
    u.stopped.set()
    check('loop: upgrades and restarts once idle', log[:2] == [('upgrade', 'v0.2.0'), ('restart',)], log)

    check('off switch: env', update.off({'AGENT_LAB_NO_UPDATE': '1'}) and not update.off({})
          and not update.off({'AGENT_LAB_NO_UPDATE': '0'}))
    check('a checkout has no installed version', update.installed_version() is None)
    from lab import __main__ as cli
    # the lab's own wiring: its chat list's busy flags hold the update back; the server closes before the restart
    from types import SimpleNamespace as NS
    chat = NS(busy=True)
    chats = NS(chats=[NS(busy=False), chat])
    log = []
    srv = NS(server_close=lambda: log.append(('close',)))
    check('off switch: --no-update starts no check', cli.start_updater(True, chats, srv, env={}) is None)
    check('off switch: env starts no check',
          cli.start_updater(False, chats, srv, env={'AGENT_LAB_NO_UPDATE': '1'}) is None)
    u = cli.start_updater(False, chats, srv, env={}, current=lambda: '0.1.0', latest=lambda: 'v0.2.0',
                          upgrade=lambda t: log.append(('upgrade', t)) or True,
                          restart=lambda: log.append(('restart',)), every=0.05, idle_retry=0.02)
    time.sleep(0.2)
    check('lab: no upgrade while a chat reply is in progress', log == [], log)
    chat.busy = False
    deadline = time.time() + 5
    while len(log) < 3 and time.time() < deadline:
        time.sleep(0.02)
    u.stopped.set()
    check('lab: upgrades, closes its server, restarts once idle',
          log[:3] == [('upgrade', 'v0.2.0'), ('close',), ('restart',)], log)
    check('without --chat the lab is never busy', cli.chats_busy(None) is False)
    try:
        cli.main(['--adapter', '/nonexistent', '--no-update'])
        check('--no-update is an option', True)
    except SystemExit as e:
        check('--no-update is an option', False, e)

    # T39: a venv with no pip (uv tool, pipx on uv) is upgraded with `uv pip` instead
    calls = []

    class R:
        def __init__(self, rc, err=''):
            self.returncode, self.stderr, self.stdout = rc, err, ''

    def run(cmd, **kw):
        calls.append(cmd[0])
        return R(1, 'python: No module named pip') if cmd[0] == sys.executable else R(0)
    real_run, real_which = update.subprocess.run, update.shutil.which
    update.subprocess.run, update.shutil.which = run, lambda name: '/usr/bin/uv'
    try:
        ok = update.pip_upgrade('v9.9.9', 'file:///x')
    finally:
        update.subprocess.run, update.shutil.which = real_run, real_which
    check('no pip: upgrades with uv pip', ok and calls == [sys.executable, '/usr/bin/uv'], calls)

    print('all ok' if not FAILS else f'{len(FAILS)} failed')
    return 1 if FAILS else 0


if __name__ == '__main__':
    sys.exit(main())
