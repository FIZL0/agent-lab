"""Fake answers to the run page's other requests, made from the busy example run (busy.json) and the saved
answers of agent-runner's demo project (answers.json, written by make_example.py beside busy.json).

    /settings /tools /commands /page-links /access /https-offer   saved answers (a small one when none is saved)
    /logins                                                       the providers the saved settings name
    /feed/NAME /history/NAME /live/NAME                           a chat or slot of the example, with a short made-up talk
    /task/ID                                                      a task of the example's queue, slots or Needs you

Nothing here reaches a run: an unknown name or id gets the answer a run gives when it has no such chat or task.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from lab.adapter import Answer, Request

SAVED = Path(__file__).resolve().parent / 'answers.json'
MODES = ['everyone', 'here', 'invited']
SMALL = {
    'settings': {'ok': True, 'out': '', 'tables': [], 'unknown': [], 'groups': [], 'project': 'runner.toml',
                 'device': 'runner.local.toml', 'machine': '~/.config/agent-runner/runner.toml', 'waits': [],
                 'providers': [{'name': 'claude', 'state': 'unchecked', 'says': '', 'cmd': ''}]},
    'tools': {'ok': True, 'tools': [], 'machines': [{'name': 'lab', 'ssh': '', 'here': True}], 'aliases': [],
              'secure': False, 'https': '', 'windows': False, 'stored': '', 'logins': [], 'terminals': 0},
    'commands': [],
    'page-links': {'ok': True, 'links': []},
    'access': {'ok': True, 'mode': 'everyone', 'modes': MODES, 'ask': False},
    'https-offer': {'ok': True, 'offer': False, 'state': 'served', 'action': None},
}
NAME = re.compile(r'[cs]\d+')


def saved(path: Path = SAVED) -> dict:
    """The saved answers, each one there or its small stand-in."""
    try:
        got = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        got = {}
    return {k: got.get(k, v) for k, v in SMALL.items()}


def logins(settings: dict) -> dict:
    """GET /logins: a row for each provider the settings name, signed in when the settings say so. Never a secret."""
    rows = []
    for p in settings.get('providers') or []:
        name, state = p.get('name', ''), p.get('state', '')
        rows.append({'name': name, 'ok': state in ('in', 'none', 'unchecked'), 'where': p.get('says', ''),
                     'why': '', 'terminal': 'login' if name == 'claude' else 'login-' + name,
                     'login': {'state': '', 'said': '', 'reopened': []}})
    return {'ok': True, 'providers': rows}


def session(snap: dict, name: str) -> dict | None:
    return next((s for s in snap.get('sessions') or [] if s.get('name') == name), None)


def busy(row: dict) -> bool:
    """A running slot, or a live chat whose last word is the person's, is at work."""
    return row.get('state') == 'running' or (row.get('state') == 'live' and row.get('last') == 'person')


def talk(row: dict) -> list[dict]:
    """A short made-up talk for a chat or slot, in the feed's shape: what was asked, a tool call, its output, an
    answer. The same each time, so the page draws it the same."""
    name, at = row['name'], int(row.get('at') or 1796745000)
    asked = row['title'] if not row.get('task') else f"Do task {row['task']}: {row['title']}"
    said = ('Looking at it now.' if busy(row) else 'Done: the change is in, and the tests pass.')
    return [{'kind': 'you', 'text': asked, 'id': f'{name}-1:0', 'at': at - 120},
            {'kind': 'tool', 'text': 'Read(README.md)', 'id': f'{name}-2:0'},
            {'kind': 'out', 'text': '# demo\nA tiny project: greet(name) in four languages.', 'id': f'{name}-3:0'},
            {'kind': 'say', 'text': said, 'id': f'{name}-4:0'}]


def feed(snap: dict, name: str) -> dict:
    """GET /feed/NAME, as a run sends it."""
    row = session(snap, name)
    if not row:
        return {'ok': False, 'name': name, 'entries': [], 'more': False, 'link': '',
                'out': f'{name} has no transcript to read yet.'}
    return {'ok': True, 'name': name, 'entries': talk(row), 'more': False, 'link': row.get('link', '')}


def history(snap: dict, name: str) -> dict:
    """GET /history/NAME: the whole made-up talk as one page, in the history's entry shape."""
    row = session(snap, name) if NAME.fullmatch(name) else None
    if not row:
        return {'ok': False, 'name': name, 'entries': [], 'before': '', 'since': '', 'reset': False, 'more': False,
                'out': f'{name} has no transcript to read yet.'}
    you, tool, out, say = talk(row)
    entries = [{'kind': 'you', 'id': you['id'], 'at': you['at'], 'text': you['text'], 'images': 0,
                'from': 'person', 'cut': 0, 'command': False},
               {'kind': 'tool', 'id': tool['id'], 'at': you['at'] + 5, 'name': 'Read', 'arg': 'README.md',
                'call': f'{name}-call', 'group': 'read', 'state': 'ok', 'summary': 'Read 2 lines', 'text': out['text'],
                'show': 0, 'lines': 2, 'diff': []},
               {'kind': 'say', 'id': say['id'], 'at': you['at'] + 30, 'text': say['text']},
               {'kind': 'note', 'id': f'{name}-5:0', 'at': you['at'] + 31, 'what': 'turn', 'ms': 31000}]
    return {'ok': True, 'name': name, 'entries': entries, 'before': '', 'since': f'{name}:1000', 'reset': False,
            'more': False}


def live(snap: dict, name: str) -> dict:
    """GET /live/NAME: a running slot or a live chat whose last word is the person's is at work, the rest idle."""
    row = session(snap, name)
    if not row:
        return {'ok': False, 'status': '', 'since': 0, 'mode': '', 'queued': 0, 'ask': None, 'asks': [], 'tasks': []}
    since = int(time.time()) - 60 * row['minutes'] if row.get('minutes') else int(row.get('at') or time.time())
    return {'ok': True, 'about': row.get('title', ''), 'status': 'busy' if busy(row) else 'idle', 'since': since,
            'mode': 'default', 'queued': 0, 'ask': None, 'asks': [], 'tasks': []}


def task(snap: dict, tid: str) -> dict:
    """GET /task/ID: the task's line as `plan ID` prints it, from the example's queue, slots or Needs you."""
    if not re.fullmatch(r'[A-Z]\d+[a-z0-9]*', tid or ''):
        return {'ok': False, 'id': tid, 'out': f'a task id (F83), not {tid!r}'}
    rows = [*(snap.get('queue') or []), *(snap.get('needs') or []),
            *({'id': s['task'], **s} for s in snap.get('sessions') or [] if s.get('task'))]
    row = next((r for r in rows if r.get('id') == tid), None)
    if not row:
        return {'ok': False, 'id': tid, 'text': '', 'out': f'no task {tid} in the plan'}
    files = ', '.join(row.get('files') or [])
    text = f"- [ ] **{tid}** {row.get('title', '')}" + (f' | files: {files}' if files else '')
    return {'ok': True, 'id': tid, 'text': text, 'out': '', 'writeup': ''}


def answer(snap: dict, request: Request, path: Path = SAVED) -> Answer | None:
    """The fake answer to one of these GET requests, or None when it is none of them."""
    if request.method.upper() != 'GET':
        return None
    p = request.path
    key = p.lstrip('/')
    if key in SMALL:
        return Answer.of_json(saved(path)[key])
    if p == '/logins':
        return Answer.of_json(logins(saved(path)['settings']))
    parts = p.split('/')
    if len(parts) == 3 and parts[2]:
        made = {'feed': feed, 'history': history, 'live': live, 'task': task}.get(parts[1])
        if made:
            return Answer.of_json(made(snap, parts[2]))
    return None
