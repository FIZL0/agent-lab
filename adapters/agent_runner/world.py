"""agent-runner's example world: the example projects (busy, quiet, off: no run up) and their example chats, one for
each chat variation the run page draws. All fake: each chat is a screen (screen.py) its terminal shows, and the feed,
history and /live answers the page reads beside it, all made from the same lines.

A chat is live-looking (its terminal is there) unless it is the ended or the resuming example. Starting and Resuming are
also what the page draws by itself after a tap (New chat and send; opening the resuming chat): the adapter holds those
requests (`HELD`), so the page keeps drawing them.
"""
from __future__ import annotations

import copy
import importlib.util
import time
from pathlib import Path


def _sibling(name: str):
    """A module of this folder, loaded by its path (the adapter folder is no package, and its names are common)."""
    spec = importlib.util.spec_from_file_location(f'agent_runner_lab_{name}', Path(__file__).with_name(f'{name}.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SCREEN = _sibling('screen')

PAGE = '\0page/'  # the project's own address (http://…/p/KEY/), put in by the chat's page: a link a tap opens
HELD = ('new_control', 'quick_ask', 'resume_chat')  # /act requests answered "still working", so the page keeps its look

QUESTION = {'id': 'q-lang', 'question': 'Which language should greet learn next?',
            'options': [{'name': 'Spanish', 'rec': True}, {'name': 'Japanese', 'rec': False},
                        {'name': 'Welsh', 'rec': False}]}
SHEET = {'id': 'q-sheet', 'question': 'Pick the settings for the release page (pick sheet)', 'page': 'sheet/F120',
         'options': [{'name': 'Go with my picks', 'rec': True}, {'name': 'Change them in a chat', 'rec': False}]}

LONG = '\n'.join([
    'Here is what the gate does, step by step, and where the time goes.',
    '',
    *[f'{n}. {w}' for n, w in enumerate([
        'It checks out the merge in a worktree of its own, so your checkout is never touched.',
        'It runs every test file in tests/, one after the other, each in a fresh Python.',
        'The slowest is test_merge.py: it builds three small repos and merges them, about 40 seconds.',
        'Next is test_web.py, which starts the page server and asks it every address, about 25 seconds.',
        'The rest take under 5 seconds each; together about 30 seconds.',
        'On a busy machine the slots run side by side, so each gate is slower than alone.',
        'A gate that fails stops at the first failing file and prints its output.',
        'Its output is kept with the task, so the next try can read why it failed.'], 1)],
    '',
    'To make it faster: run test_merge.py and test_web.py first and in parallel, and keep their repos between runs. '
    'That would take the gate from about 95 seconds to about 50. I can file that as a task if you like.',
    '',
    'Where the time goes, measured on the last 20 gates:',
    '',
    *[f'- {w}' for w in [
        'test_merge.py: 38 to 44 seconds. Most of it is git: it makes three repos, commits to each, and merges them '
        'twice. Making the repos once and copying them would save about 25 seconds.',
        'test_web.py: 22 to 27 seconds. It starts the server for each test case; one server for the whole file '
        'would save about 15 seconds.',
        'test_plan.py: 4 seconds. It reads the whole plan 40 times; fine as it is.',
        'test_words.py, test_greet.py, test_farewell.py: under a second each.',
        'Starting Python for each file: about 0.3 seconds each, 9 seconds in all.']],
    '',
    'What I would not change: the gate running each file in a fresh Python. It is slower, but a test that leaves '
    'state behind cannot make the next one pass or fail by chance, and that has caught two bugs this month.',
    '',
    'If you want, I will file two tasks: one for the merge test\'s repos, one for the web test\'s server. Together '
    'they would bring a gate on a quiet machine from about 95 seconds to about 55, and on a busy one from about '
    '3 minutes to under 2.',
])

# name: (title, kind of example, its screen). The screen's lines are (kind, words): see screen.py.
BUSY = {
    'c1': ('Plain talk: rename greet', 'plain', [
        ('you', 'Can we rename greet to hello everywhere?'),
        ('say', 'Yes. It is used in greet.py, test_greet.py and the README. I will rename the function and its '
                'callers, and keep greet as an alias for one release so nothing breaks.'),
        ('you', 'Good, no alias needed.'),
        ('say', 'Done without the alias: three files changed, the tests pass.')]),
    'c2': ('A question waits: the next language', 'question', [
        ('you', 'What should greet learn next?'),
        ('say', 'greet knows English, French and German. Three languages are asked for in the issues; which one first?'),
        ('say', 'Which language should greet learn next? Spanish is the most asked for (12 issues).')]),
    'c3': ('An answered question: the next language', 'answered', [
        ('say', 'Which language should greet learn next? Spanish is the most asked for (12 issues).'),
        ('you', 'Spanish'),
        ('say', 'Spanish it is. I filed F21 "greet in Spanish" and put it next in the queue.')]),
    'c4': ('A pick sheet: the release page', 'sheet', [
        ('you', 'Set up the release page for 0.9.'),
        ('say', 'A few choices are open for the release page: the order of the sections, whether to show the '
                'contributors, and the date format. I put them in a pick sheet with my picks marked.')]),
    'c5': ('Subagents and tool calls: the flaky test', 'agents', [
        ('you', 'Find out why test_merge fails now and then.'),
        ('say', 'I will look at it three ways at once: the test, the merge code, and the last 20 failures.'),
        ('tool', 'Task(Read the merge test and its fixtures)'),
        ('out', 'Running in the background'),
        ('tool', 'Task(Read the last 20 failed gate logs)'),
        ('out', 'Running in the background'),
        ('tool', 'Bash(for i in $(seq 20); do python3 tests/test_merge.py || echo FAIL; done)'),
        ('out', 'ok   a merge with no conflict lands\nok   a conflict is reported\nFAIL the merged branch is gone'),
        ('tool', 'Read(agent_runner/merge.py)'),
        ('out', 'Read 412 lines'),
        ('work', 'Thinking… (1m 12s · ↓ 3.1k tokens · esc to interrupt)')]),
    'c6': ('A long reply: why the gate is slow', 'long', [
        ('you', 'Why is the gate so slow?'),
        ('say', LONG)]),
    'c7': ('An error: the API was busy', 'error', [
        ('you', 'Write the release notes for 0.9.'),
        ('tool', 'Bash(git log --oneline v0.8..HEAD)'),
        ('out', '42 commits'),
        ('err', 'API Error: 529 {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}} · '
                'Retrying in 8 seconds… (attempt 3/10)')]),
    'c8': ('Starting: a new chat', 'starting', [
        ('you', 'Plan the Welsh greeting.'),
        ('work', 'Thinking… (3s · esc to interrupt)')]),
    'c9': ('Resuming: dark theme colours', 'resuming', [
        ('you', 'Make the dark theme a little warmer.'),
        ('say', 'I changed the ground to #1f1d1a and the text to #ece6dc. Shall I do the same for the code blocks?')]),
    'c10': ('Ended: usage this week', 'ended', [
        ('you', 'How much did we use this week?'),
        ('say', '61% of the week so far, mostly on Tuesday\'s release.')]),
    'c11': ('A dictated message: phone layout', 'dictated', [
        ('you', 'okay so on the phone the needs you list is too tight can you give each card a bit more room and make '
                'the buttons bigger they are hard to tap with a thumb'),
        ('say', 'Yes: cards get 12 px more room between them, and the buttons are now 44 px high, the size a thumb '
                'needs. Have a look on your phone.')]),
    'c12': ('A picture: the broken header', 'picture', [
        ('you', '[Image #1] The header overlaps the title on my phone, see the screenshot.'),
        ('say', 'I see it: the header is fixed and 56 px high, but the page starts 40 px down. I set the page to start '
                'under the header; the title shows whole now.')]),
    'c13': ('A concept page link: the greeting card', 'concept', [
        ('you', 'Show me ways to lay out the greeting card page.'),
        ('say', 'Concept K9 is ready: three ways to lay out the greeting card page, with my pick. Its page: '
                + PAGE + 'concept/K9'),
        ('say', 'Pick one there, or under Needs you, and I will build it.')]),
}
QUIET = {
    'c1': ('Plain talk: a quiet day', 'plain', [
        ('you', 'Anything to do today?'),
        ('say', 'Nothing is queued and nothing needs you. The last release landed yesterday.')]),
    'c2': ('A long reply: the plan for next week', 'long', [
        ('you', 'Sum up the plan for next week.'), ('say', LONG)]),
}
OFF = {
    'c1': ('Ended: last week\'s chat', 'ended', [
        ('you', 'Stop the run for the weekend.'),
        ('say', 'The run is stopped. Start it again from All projects when you are back.')]),
}
CHATS = {'busy': BUSY, 'quiet': QUIET, 'off': OFF}
NAMES = {'busy': 'greeter (busy)', 'quiet': 'notes (quiet)', 'off': 'website (no run up)'}
KINDS = ('plain', 'question', 'answered', 'sheet', 'agents', 'long', 'error', 'starting', 'resuming', 'ended',
         'dictated', 'picture', 'concept')
DOWN = ('ended', 'resuming')  # the examples whose terminal is not there


def generic(title: str, working: bool = False) -> list:
    """The screen of a chat that is no example of its own: a short talk about its title."""
    return [('you', f'{title.split(" (")[0]}: where are we?'),
            ('say', 'It is on its way: the change is made and its tests pass. I am writing it up now.'),
            *([('work', 'Working… (2m 4s · esc to interrupt)')] if working else [])]


class World:
    """The example projects, made from the busy example run."""

    def __init__(self, busy: dict):
        self.busy = busy
        self.at = int(time.time())

    def keys(self) -> list[str]:
        return list(CHATS)

    def chat(self, key: str, name: str):
        """(title, kind, screen) of chat `name` in project `key`, or None when it has none."""
        got = CHATS.get(key, {}).get(name)
        if got:
            return got
        for s in self.snapshot(key).get('sessions', []) if key in CHATS else []:
            if s.get('name') == name:
                return s.get('title') or name, 'plain', generic(s.get('title') or name, s.get('state') == 'running')
        return None

    def snapshot(self, key: str) -> dict:
        s = copy.deepcopy(self.busy)
        now = self.at
        if key == 'busy':
            chats = {c['name']: c for c in s['sessions']}
            for name, (title, kind, _) in BUSY.items():
                c = chats.get(name)
                if c is None:  # busy.json made with fewer chats: say so, never drop an example quietly
                    raise ValueError(f'busy.json has no chat {name} for the example "{title}"')
                c.update(title=title, state='closed' if kind in DOWN else 'live', closed=kind in DOWN,
                         needs_reply=kind in ('question', 'sheet'), last='claude', at=now - 60 * int(name[1:]))
                if kind not in DOWN:
                    c.pop('closed', None)
            s['chat_needs'] = [{'chat': 'c2', 'id': QUESTION['id'], 'title': BUSY['c2'][0],
                                'question': QUESTION['question'], 'options': QUESTION['options'], 'at': now - 120}]
            s['concepts'] = [{**c, 'url': 'concept/K9'} for c in s.get('concepts', [])]
            return s
        quiet = key == 'quiet'
        s.update(up=quiet, slots=1 if quiet else 0, needs=[], chat_needs=[], concepts=[], queue=[],
                 needs_digest={'count': 0, 'old': 0, 'recs': [], 'line': 'Needs you: nothing.'},
                 status=['run up: idle'] if quiet else ['run down'], project=key)
        s['run'] = {**(s.get('run') or {}), 'state': 'Idle' if quiet else 'Down'}
        s['sessions'] = [{'name': n, 'task': '', 'title': t, 'minutes': None,
                          'state': 'closed' if k in DOWN else 'live', 'files': [], 'terminal': '', 'link': '',
                          'last': 'claude', 'at': now - 3600 * (i + 1), 'needs_reply': False, 'renamed': False,
                          **({'closed': True} if k in DOWN else {})}
                         for i, (n, (t, k, _)) in enumerate(CHATS[key].items())]
        return s

    def projects(self) -> dict:
        """What All projects reads: every example project, as Runner Home's /projects gives it."""
        rows = []
        for key in CHATS:
            s = self.snapshot(key)
            up = bool(s.get('up'))
            running = [x['task'] for x in s['sessions'] if x['name'][:1] == 's' and x.get('task')] if up else []
            rows.append({'key': key, 'name': NAMES[key], 'root': f'/lab/{key}', 'options': {}, 'stuck': '',
                         'state': 'off' if not up else 'running' if running else 'idle', 'starting': False,
                         'paused': False, 'stopping': False, 'slots': s.get('slots') if up else None,
                         'running': running, 'titles': {x['task']: x['title'] for x in s['sessions']
                                                        if x.get('task') in running},
                         'queue': [{'id': q['id'], 'title': q['title']} for q in s.get('queue', [])[:3]],
                         'landed': [], 'landed_n': 0, 'left': None, 'needs': len(s.get('needs', [])),
                         'asks': [f'{n["id"]} - {n.get("what") or n["title"]}' for n in s.get('needs', [])[:3]],
                         'release': '', 'today': {'landed': [], 'failed': []},'no_settings': '', 'agent_problem': '', 'example': True,
                         'page': f'p/{key}/'})
        return {'ok': True, 'machine': 'lab', 'projects': rows, 'claude_login': '', 'usage': None,
                'pause_all_at': None, 'pause_at': 90, 'pinned': [], 'snoozed': {}, 'restart': {}}

    # --- what the page reads of one chat ---------------------------------------------------------------------------
    def terminal(self, key: str, name: str, token: str) -> dict:
        got = self.chat(key, name)
        if not got:
            return {'ok': False, 'mode': 'none', 'live': False, 'out': f'{name} is not a session.', 'link': '',
                    'resume': False}
        kind = got[1]
        if kind == 'resuming':
            return {'ok': False, 'mode': 'none', 'live': False, 'resume': True, 'link': '', 'why': '',
                    'out': f'{name} is not up, so there is no session to show.'}
        if kind == 'ended':
            return {'ok': False, 'mode': 'none', 'live': False, 'resume': False, 'link': '',
                    'why': 'Its session was not kept, so it cannot be resumed (an example).',
                    'out': f'{name} is not up, so there is no session to show.'}
        return {'ok': True, 'port': 0, 'path': f't/{token}/{name}/', 'look': 'page'}

    def screens(self, key: str) -> dict:
        """Each live-looking chat's screen, as rows its page draws (screen.rows_of)."""
        names = [x['name'] for x in self.snapshot(key).get('sessions', [])]
        return {n: SCREEN.rows_of(c[2]) for n in names if (c := self.chat(key, n)) and c[1] not in DOWN}

    def feed(self, key: str, name: str) -> dict:
        got = self.chat(key, name)
        if not got:
            return {'ok': False, 'name': name, 'entries': [], 'more': False, 'link': '',
                    'out': f'{name} has no transcript to read yet.'}
        entries = []
        for i, (kind, words) in enumerate(got[2]):
            words = words.replace(PAGE, '')
            k = {'err': 'say', 'work': None, 'note': None}.get(kind, kind)
            if k:
                entries.append({'kind': k, 'text': words, 'id': f'{name}-{i}:0',
                                **({'at': self.at - 600 + 60 * i} if k == 'you' else {})})
        return {'ok': True, 'name': name, 'entries': entries, 'more': False, 'link': ''}

    def history(self, key: str, name: str) -> dict:
        got = self.chat(key, name)
        none = {'ok': False, 'name': name, 'entries': [], 'before': '', 'since': '', 'reset': False, 'more': False}
        if not got:
            return none
        entries = []
        for i, (kind, words) in enumerate(got[2]):
            words = words.replace(PAGE, '')
            if kind == 'you':
                pic = words.startswith('[Image #1] ')
                entries.append({'kind': 'you', 'text': words.removeprefix('[Image #1] '), 'images': int(pic),
                                'from': 'person', 'cut': 0})
            elif kind == 'say':
                entries.append({'kind': 'say', 'text': words})
            elif kind == 'err':
                entries.append({'kind': 'note', 'what': 'error', 'text': words})
            elif kind == 'tool':
                tool, _, arg = words.partition('(')
                entries.append({'kind': 'tool', 'name': tool, 'arg': arg.rstrip(')'), 'call': f'{name}-{i}',
                                'state': 'ok', 'summary': '', 'text': '', 'show': 0, 'lines': 0})
            elif kind == 'out' and entries and entries[-1]['kind'] == 'tool':
                lines = words.split('\n')
                entries[-1].update(summary=lines[0], text=words, show=min(len(lines), 3), lines=len(lines))
        end = f'0:{len(entries)}'
        return {'ok': True, 'name': name, 'entries': entries, 'before': '', 'since': end, 'reset': False,
                'more': False}

    def live(self, key: str, name: str) -> dict:
        got = self.chat(key, name)
        if not got or got[1] in DOWN:
            return {'ok': False, 'status': '', 'since': 0, 'mode': '', 'queued': 0, 'ask': None, 'asks': [],
                    'tasks': []}
        kind = got[1]
        busy = kind in ('agents', 'starting') or any(k == 'work' for k, _ in got[2])
        ask = QUESTION if kind == 'question' else SHEET if kind == 'sheet' else None
        tasks = []
        if kind == 'agents':
            tasks = [{'id': 'a1', 'kind': 'agent', 'name': 'Read the merge test and its fixtures', 'at': self.at - 70,
                      'running': True},
                     {'id': 'a2', 'kind': 'agent', 'name': 'Read the last 20 failed gate logs', 'at': self.at - 65,
                      'running': True},
                     {'id': 'b1', 'kind': 'shell', 'name': 'python3 tests/test_merge.py', 'at': self.at - 40,
                      'running': True, 'tail': 'ok   a conflict is reported'}]
        return {'ok': True, 'about': [], 'status': 'busy' if busy else 'idle',
                'since': self.at - (72 if kind == 'agents' else 3 if kind == 'starting' else 300),
                'mode': 'acceptEdits', 'ask': ask, 'asks': [ask] if ask else [],
                'answered': [QUESTION['id']] if kind == 'answered' else [], 'queued': 0, 'tasks': tasks}
