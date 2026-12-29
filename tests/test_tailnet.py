#!/usr/bin/env python3
"""F37: the one way to launch the lab: `agent-lab open --adapter <project folder> --chat --tailnet --json` finds the
adapter in the standard places, serves the Lab on the tailnet over HTTPS (tailscale stubbed here) and prints its
https URL; `agent-lab stop` ends the tailnet address too."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import labs  # noqa: E402

failed = 0


def check(what, ok):
    global failed
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        failed += 1


STUB = """#!/bin/sh
echo "$@" >> "$TS_LOG"
if [ "$1" = status ]; then echo '{"Self": {"DNSName": "box.tail.ts.net."}}'; fi
exit 0
"""

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    bin_dir = tmp / 'bin'
    bin_dir.mkdir()
    (bin_dir / 'tailscale').write_text(STUB)
    (bin_dir / 'tailscale').chmod(0o755)
    log = tmp / 'ts.log'
    env = dict(os.environ, AGENT_LAB_HOME=str(tmp / 'home'), AGENT_LAB_NO_UPDATE='1', TS_LOG=str(log),
               PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}", PYTHONPATH=str(ROOT))

    # a project keeps its adapter in tools/lab/, as iFizBox does
    proj = tmp / 'proj'
    (proj / 'tools' / 'lab').mkdir(parents=True)
    hello = ROOT / 'examples' / 'hello'
    for f in hello.iterdir():
        if f.is_file():
            (proj / 'tools' / 'lab' / f.name).write_bytes(f.read_bytes())
    found = labs.find_adapter(proj)
    check('the adapter is found in tools/lab/', found == proj / 'tools' / 'lab' / 'adapter.py')
    check('an adapter.py given stays', labs.find_adapter(found) == found)
    check("agent-lab's own core lab/adapter.py is not taken for one", labs.find_adapter(ROOT) == ROOT
          or labs.find_adapter(ROOT).parent != ROOT / 'lab')
    p1, p2 = labs.tailnet_port(found), labs.tailnet_port(found)
    check('the tailnet port is stable and in range', p1 == p2 and 10100 <= p1 <= 10899)

    def run(*args):
        return subprocess.run([sys.executable, '-m', 'lab', *args], cwd=str(ROOT), env=env, capture_output=True,
                              text=True, timeout=90)

    r = run('open', '--adapter', str(proj), '--idle', '30', '--no-update', '--tailnet', '--json')
    try:
        out = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        out = {}
    print(r.stdout, r.stderr)
    check('open --tailnet exits 0', r.returncode == 0)
    check('it prints the https tailnet URL', out.get('url', '').startswith(f'https://box.tail.ts.net:{p1}/')
          and out.get('tailnet') == out.get('url'))
    check('and the local one', out.get('local', '').startswith('http://127.0.0.1:'))
    said = log.read_text() if log.exists() else ''
    check('tailscale serve was asked for that port', f'serve --bg --https={p1} http://127.0.0.1:' in said)

    r = run('stop', '--adapter', str(proj))
    said = log.read_text() if log.exists() else ''
    check('stop ends the tailnet address', r.returncode == 0 and f'serve --https={p1} off' in said)
    check('no tailnet record left', not (labs.project_dir(found, env) / 'tailnet.json').exists())

    # tailscale not up: the local URL still comes, with exit 3
    (bin_dir / 'tailscale').write_text('#!/bin/sh\necho "not logged in" >&2\nexit 1\n')
    r = run('open', '--adapter', str(proj), '--idle', '30', '--no-update', '--tailnet')
    check('no tailnet: exit 3 and the local URL', r.returncode == 3 and r.stdout.strip().startswith('http://127.0.0.1'))
    run('stop', '--adapter', str(proj))

    # B23: a Lab that restarted on a new port gets its tailnet address pointed at it again
    log.write_text('')
    pd = tmp / 'pd'
    pd.mkdir()
    (pd / 'tailnet.json').write_text(json.dumps({'port': 10500, 'url': 'https://x:10500/', 'local': 'http://127.0.0.1:1111/lab/chat?t=lab'}))
    os.environ.update(PATH=env['PATH'], TS_LOG=str(log))
    (bin_dir / 'tailscale').write_text(STUB)
    moved = labs.tailnet_repoint(pd, 2222)
    rec = json.loads((pd / 'tailnet.json').read_text())
    check('a new port is re-pointed', moved and 'serve --bg --https=10500 http://127.0.0.1:2222' in log.read_text()
          and rec['local'] == 'http://127.0.0.1:2222/lab/chat?t=lab')
    check('the same port is left alone', not labs.tailnet_repoint(pd, 2222))

print('FAILED' if failed else 'all ok')
sys.exit(1 if failed else 0)
