#!/usr/bin/env python3
"""Write agent-runner's busy example run (busy.json) again, from the demo project of an agent-runner checkout.

    python3 adapters/agent_runner/make_example.py [--checkout PATH] [OUT]

It makes the demo project in a temporary folder, takes its run snapshot, and makes it busy: 3 running slots,
17 Needs you, 38 chats, a waiting concept. It loads agent-runner's code, so it runs in a process of its own.
Moved from agent-runner's tools/lab.py (make_fixture)."""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def make(out: Path) -> Path:
    from agent_runner import demo
    from agent_runner import state as S
    from agent_runner import web as W
    root = demo.make(Path(tempfile.mkdtemp(prefix='lab-')) / 'demo')
    S.init(root)
    s = json.loads(json.dumps(W.run_snapshot(), default=str))
    now = int(time.time())
    q = s['queue'] or [{'id': 'F1', 'title': 'a task', 'files': []}]
    s.update(up=True, slots=3, status=['run up: running'], machine='lab', at='2025-01-01 12:00:00', home={})
    s['run'] = {**s.get('run', {}), 'state': 'Running'} if isinstance(s.get('run'), dict) else s.get('run')
    slots = [{'name': f's{n}', 'task': t['id'], 'title': t['title'], 'minutes': 4 + 9 * n, 'state': 'running',
              'gate': '', 'files': t.get('files', []), 'link': '', 'terminal': f'./terminal/s{n}'}
             for n, t in enumerate(q[:3], 1)]
    topics = ['Why is the gate slow', 'Release notes for 0.9', 'Phone layout of Needs you', 'Rename greet',
              'Fix the flaky merge test', 'Plan the Welsh greeting', 'Usage this week', 'Dark theme colours']
    chats = []
    for n in range(1, 39):
        quiet = n > 12
        chats.append({'name': f'c{n}', 'task': '', 'title': f'{topics[n % len(topics)]} ({n})', 'minutes': None,
                      'state': 'closed' if quiet else 'live', 'files': [], 'terminal': '', 'link': '',
                      'last': 'claude' if n % 3 else 'person', 'at': now - 300 * n, 'needs_reply': n in (2, 5, 9),
                      'renamed': False, **({'closed': True} if quiet else {})})
    s['sessions'] = chats + slots
    base = s['needs'][0] if s['needs'] else None
    needs = []
    if base:
        for n in range(17):
            r = copy.deepcopy(base)
            label = ('DECIDE', 'CONFIRM', 'BLOCKED')[n % 3]
            r.update(id=f'F{100 + n}', label=label, title=f'{base["title"]} ({n + 1})', age=f'{n + 1}h')
            r['detail'] = {**r['detail'], 'said': {'DECIDE': 'Choose', 'CONFIRM': 'Check',
                                                   'BLOCKED': 'Do'}[label]}
            if label != 'DECIDE':
                r.update(options=[], answers=[], acts=['need_later', 'need_chat', 'need_drop'], labels={})
            needs.append(r)
    s['needs'] = needs
    recs = [{'id': r['id'], 'value': r['options'][0]['name'], 'ask': r['ask']} for r in needs if r.get('options')]
    s['needs_digest'] = {'count': len(needs), 'old': 0, 'recs': recs,
                         'line': f'Needs you: {len(needs)} items. {len(recs)} have a recommended answer.'}
    s['concepts'] = [{'id': 'K9', 'concept': 'K9', 'title': 'a greeting card page: three ways to lay it out',
                      'url': '', 'copy': '', 'lead': 'Concept K9 waits for your pick.'}]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(s, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    make_answers(root, out.with_name('answers.json'), homes=(os.environ.get('REAL_HOME_FOR_LAB', ''),))
    return out


def make_answers(root: Path, out: Path, homes: tuple = ()) -> Path:
    """Save the demo project's answers to the page's other requests (answers.json, read by answers.py): /settings,
    /tools, /commands, /page-links, /access and /https-offer, as a run gives them. This machine's name and home
    folders (`homes`) are written as 'lab' and '~', so nothing of the machine is kept."""
    import socket
    from agent_runner import access, devices
    from agent_runner import ui_model as U
    from agent_runner.https_offer_actions import offer_actions
    from agent_runner.page_links import links
    from agent_runner.web_commands import slash_commands
    got = {'settings': U.settings(),
           'tools': devices.page(sys.modules['agent_runner.state'].C,
                                 devices.channel('127.0.0.1', {}, False, behind=True)),
           'commands': slash_commands(''), 'page-links': links(),
           'access': {'ok': True, 'mode': access.mode(root), 'modes': list(access.MODES),
                      'ask': False},  # the busy run's person chose long ago: no sign-in question over every tab
           'https-offer': offer_actions(8080)}
    text = json.dumps(got, indent=1, ensure_ascii=False, default=str)
    for home in sorted({str(h) for h in (*homes, Path.home()) if str(h) not in ('', '/')}, key=len, reverse=True):
        text = text.replace(home, '~')
    host = socket.gethostname()
    if host:
        text = text.replace(host, 'lab')
    got = json.loads(text)
    for table in got['settings'].get('tables') or []:  # a program found in the home: where it lies there is the machine's
        for key in table.get('keys') or []:
            for pick in key.get('picks') or []:
                if str(pick.get('path', '')).startswith('~/'):
                    pick['path'] = '~/.local/bin/' + Path(pick['path']).name
    text = json.dumps(got, indent=1, ensure_ascii=False)
    out.write_text(text + '\n', encoding='utf-8')
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--checkout', type=Path,
                    default=Path(os.environ.get('AGENT_RUNNER_CHECKOUT') or Path.home() / 'repos' / 'agent-runner'))
    ap.add_argument('out', nargs='?', type=Path, default=HERE / 'busy.json')
    a = ap.parse_args(argv)
    if not (a.checkout / 'agent_runner' / 'demo.py').is_file():
        print(f'no agent-runner checkout at {a.checkout}', file=sys.stderr)
        return 2
    sys.path.insert(0, str(a.checkout.resolve()))
    # an empty home, so this machine's own settings, devices and skills stay out of what is saved
    os.environ['REAL_HOME_FOR_LAB'] = str(Path.home())
    os.environ['HOME'] = tempfile.mkdtemp(prefix='lab-home-')
    for k in ('XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'):
        os.environ.pop(k, None)
    print(make(a.out.resolve()))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
