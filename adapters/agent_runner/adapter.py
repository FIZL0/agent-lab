"""agent-runner's adapter: its run page, its busy example run, and fake answers to the page's requests.

The page comes from an agent-runner checkout: `AGENT_RUNNER_CHECKOUT` in the environment, else ~/repos/agent-runner (`AGENT_RUNNER` is taken: agent-runner
sets it to 1 in its sessions). Only
its page files are read (agent_runner/web_page.html and agent_runner/page/*), joined the way agent-runner's own
server joins them. No run, no project state: the page is shown on example projects made from busy.json (moved from
agent-runner's tests/fixtures/lab/busy.json), and every request it sends is answered here: /snapshot, /events, /goals
and each chat's /feed, /history, /live and terminal below, from the example world; the rest (/settings, /tools,
/task/ID ...) in answers.py, from busy.json and answers.json.

The example world (world.py): / is Runner Home's page, whose All projects lists three example projects (busy, quiet,
off: no run up), each at /p/KEY/. Their chats show each chat variation; a chat's terminal is ttyd's own page with
agent-runner's frame script (session_page.py), whose socket is answered in the page with the chat's screen
(lab_socket.js, screen.py). Open one with /p/busy/?t=lab#c2.

    python3 adapters/agent_runner/make_example.py [PATH]   write busy.json again from agent-runner's demo project
"""
from __future__ import annotations

import dataclasses
import hashlib
import html
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys

os.environ.setdefault('AGENT_LAB_RUNNER', 'agent-runner')  # F39a: the runner command lab/chat.py's Keep files a task with
from pathlib import Path

from lab.adapter import Adapter, Answer, Request
from lab.sleep import Live

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / 'busy.json'
MAKE = HERE / 'make_example.py'
SESSION_PAGE = HERE / 'session_page.py'
NAME_MARK = '__LAB_CHAT_NAME__'  # session_page.py's stand-in for the chat's name
LIVE_EVERY = 1.0  # s between looks at the snapshot on /events (each look hashes the page files for its print)


def load_world():
    """world.py, loaded by its path: this folder is no package, and its module names are common ones."""
    spec = importlib.util.spec_from_file_location('agent_runner_lab_world', HERE / 'world.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def prefs_of(prefs: dict) -> dict:
    """ttyd's settings as its page takes them: 'true'/'false' as such, numbers as numbers."""
    def one(v):
        if v in ('true', 'false'):
            return v == 'true'
        try:
            return float(v) if '.' in v else int(v)
        except (TypeError, ValueError):
            return v
    return {k: one(v) for k, v in prefs.items()}


def example_page(kind: str, ident: str) -> str:
    """A concept's page or a pick sheet, as an example: a plain page with three options, nothing behind it."""
    title = {'concept': f'Concept {ident}: three ways to lay out the greeting card page',
             'sheet': f'Pick sheet for {ident}: the release page'}[kind]
    items = ({'concept': ['A: one big card, the greeting under it (recommended)', 'B: a grid of small cards',
                          'C: a card that turns over'],
              'sheet': ['Sections: news first, then fixes (recommended)', 'Contributors: shown (recommended)',
                        'Dates: 11 Dec 2026 (recommended)']})[kind]
    lis = ''.join(f'<li>{html.escape(x)}</li>' for x in items)
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>{html.escape(title)}</title><body style="font-family:system-ui;margin:16px;line-height:1.5">'
            f'<h1 style="font-size:20px">{html.escape(title)}</h1><ul>{lis}</ul>'
            f'<p style="color:#666">An example page of the lab: nothing is sent from here.</p></body>')


def _answers():
    """answers.py beside this file (the lab loads adapters by path, not as a package), loaded once."""
    global _ANSWERS
    if _ANSWERS is None:
        spec = importlib.util.spec_from_file_location('lab_agent_runner_answers', HERE / 'answers.py')
        _ANSWERS = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_ANSWERS)
    return _ANSWERS


_ANSWERS = None


def checkout_path() -> Path:
    """The agent-runner checkout whose page is shown."""
    return Path(os.environ.get('AGENT_RUNNER_CHECKOUT') or Path.home() / 'repos' / 'agent-runner').expanduser()


class AgentRunnerAdapter(Adapter):
    """agent-runner's run page from `checkout`, shown on the busy example run."""

    name = 'agent-runner'

    def __init__(self, checkout=None, example=EXAMPLE):
        self.checkout = Path(checkout) if checkout else checkout_path()
        super().__init__(page_dir=self.checkout / 'agent_runner' / 'page', example=example)
        self._themes = None
        self.boot = secrets.token_hex(4)  # the run page reloads when this changes, as after a restart
        self._world = None
        self._session, self._session_why = None, ''

    @property
    def frame(self) -> Path:
        """The page's frame: its parts go in at its /*PAGE_PARTS:kind*/ lines."""
        return self.checkout / 'agent_runner' / 'web_page.html'

    def found(self) -> bool:
        """Whether the checkout holds the run page."""
        return self.frame.is_file() and Path(self.page_dir).is_dir()

    def watch(self) -> list[Path]:
        return sorted(p for p in Path(self.page_dir).glob('*') if p.is_file()) + ([self.frame] if self.frame.is_file() else [])

    def page_text(self) -> str:
        """The one page agent-runner's server sends: the frame with its parts in, in the order of their names."""
        page = self.frame.read_text(encoding='utf-8')
        parts = Path(self.page_dir)
        for kind, ext in (('css', '.css'), ('logic', '.logic.js'), ('js', '.js')):
            names = sorted(p for p in parts.glob('*' + ext) if kind == 'logic' or not p.name.endswith('.logic.js'))
            page = page.replace(f'/*PAGE_PARTS:{kind}*/\n', ''.join(p.read_text(encoding='utf-8') for p in names), 1)
        return page

    def page_print(self, text: str | None = None) -> str:
        return hashlib.sha256((text if text is not None else self.page_text()).encode('utf-8')).hexdigest()[:12]

    def themes_css(self) -> str:
        """The UI themes the page's settings offer (agent-runner's theme.py, read from the checkout), or '' as a
        run serves it when they cannot be read."""
        if self._themes is None:  # read once, in a process of its own, as it runs agent-runner's code
            code = ('import sys; sys.path.insert(0, sys.argv[1]); from agent_runner import theme; '
                    "print(theme.page_css(), end='')")
            try:
                got = subprocess.run([sys.executable, '-I', '-c', code, str(self.checkout)], capture_output=True,
                                     text=True, timeout=30)
                self._themes = got.stdout if got.returncode == 0 else ''
            except (OSError, subprocess.SubprocessError):  # the page keeps its own look
                self._themes = ''
        return self._themes

    def page_html(self, home: bool = False) -> str:
        """The run page; `home`: Runner Home's own page (its All projects view), as Home serves it at its root."""
        text = self.page_text()
        page = text.replace('/*PAGE_PRINT*/', self.page_print(text), 1)
        page = page.replace('/*UI_THEMES*/', self.themes_css(), 1)
        return page.replace('/*HOME_PAGE*/false', 'true', 1) if home else page

    @property
    def world(self):
        """The example projects and their chats (world.py), made from the busy example run."""
        if self._world is None:
            self._world = load_world().World(self.example() or {})
        return self._world

    def snapshot(self, key: str = 'busy') -> dict:
        """Example project `key`'s run (the busy one by default), stamped with this page's print and boot, as a run's
        /snapshot is."""
        s = self.world.snapshot(key)
        s.update(page=self.page_print(), boot=self.boot, restart_needed='')
        return s

    def session_page(self) -> dict | None:
        """ttyd's page with the frame script in it and the settings ttyd sends ({"page", "prefs"}), made once in a
        process of its own (session_page.py); None when it cannot be made here (no ttyd, no checkout)."""
        if self._session is None:
            try:
                got = subprocess.run([sys.executable, '-I', str(SESSION_PAGE), '--checkout', str(self.checkout)],
                                     capture_output=True, text=True, timeout=60)
                self._session = json.loads(got.stdout) if got.returncode == 0 else {}
                self._session_why = '' if self._session else (got.stderr.strip().splitlines() or ['it failed'])[-1]
            except (OSError, subprocess.SubprocessError, ValueError) as e:
                self._session, self._session_why = {}, str(e)
        return self._session or None

    def chat_page(self, key: str, name: str) -> str | None:
        """Chat `name`'s terminal page: ttyd's page, the frame script, and a socket answered by the page itself with
        each example chat's screen (lab_socket.js)."""
        made = self.session_page()
        if not made:
            return None
        sock = (HERE / 'lab_socket.js').read_text(encoding='utf-8')
        sock = sock.replace('/*LAB_SCREENS*/{}', json.dumps(self.world.screens(key)), 1)
        sock = sock.replace('/*LAB_PREFS*/{}', json.dumps(prefs_of(made['prefs'])), 1)
        page = made['page'].replace(NAME_MARK, name)
        at = page.find('<head>')
        at = at + len('<head>') if at >= 0 else 0
        return page[:at] + sock + page[at:]  # ahead of the frame script, which takes the socket it finds

    def answer(self, request: Request) -> Answer | None:
        method, path = request.method.upper(), request.path
        key, rest = 'busy', path
        if m := re.fullmatch(r'/p/([^/]+)(/.*)', path):  # an example project, under All projects as under Home
            key, rest = m[1], m[2]
            if key not in self.world.keys():
                return Answer.of_json({'ok': False, 'out': f'No example project {key}'}, 404)
        if method == 'GET':
            if path == '/':  # Runner Home's page: All projects lists the example projects, each opens at /p/KEY/
                return Answer.of_text(self.page_html(home=True), type='text/html; charset=utf-8')
            if path == '/projects':
                return Answer.of_json(self.world.projects())
            if path.startswith('/p/') and rest == '/':  # a project's run page, as Home serves it
                return Answer.of_text(self.page_html(), type='text/html; charset=utf-8')
            if rest == '/snapshot':
                return Answer.of_json(self.snapshot(key))
            if rest == '/events':  # a held live stream, as a run's: the snapshot, again when it changes; a lock cuts it
                return Live(lambda: self.snapshot(key), every=LIVE_EVERY)
            if rest == '/goals':  # no run state here: the example's goals (none) instead of the run's
                return Answer.of_json({'ok': True, 'code': 0, 'out': '', 'argv': [],
                                       'goals': (self.example() or {}).get('goals', [])})
            if m := re.fullmatch(r'/(feed|live|history|terminal)/([A-Za-z0-9_-]+)', rest):
                what, name = m[1], m[2]
                if what == 'terminal':
                    got = self.world.terminal(key, name, 'lab')
                    if got.get('ok') and not self.session_page():  # no terminal page here: why, as a run without ttyd
                        got = {'ok': False, 'mode': 'install', 'cmd': '', 'link': '', 'live': True,
                               'out': f'The lab cannot draw the terminal here: {self._session_why}'}
                    return Answer.of_json(got)
                return Answer.of_json(getattr(self.world, what)(key, name))
            if m := re.fullmatch(r'/t/[^/]+/([A-Za-z0-9_-]+)/(token)?', rest):
                if m[2]:
                    return Answer.of_json({'token': ''})
                page = self.chat_page(key, m[1])
                return Answer.of_text(page, type='text/html; charset=utf-8') if page else None
            if m := re.fullmatch(r'/(concept|sheet)/([A-Za-z0-9_-]+)', rest):
                return Answer.of_text(example_page(m[1], m[2]), type='text/html; charset=utf-8')
            got = _answers().answer(self.example() or {}, dataclasses.replace(request, path=rest))  # /settings, /task/ID ...
            if got is not None:
                return got
        if method == 'POST' and rest == '/act':  # runs nothing; a start or resume is held, so the page keeps its look
            try:
                name = (request.json() or {}).get('name')
            except ValueError:
                name = None
            if name in load_world().HELD:
                return Answer.of_json({'ok': False, 'hold': True, 'out': 'The lab runs nothing: it stays as it is.'})
        return super().answer(request)

    def make_example(self, out: Path = EXAMPLE) -> Path:
        """Write the busy example run again from the checkout's demo project (in a process of its own, as it loads
        agent-runner's code)."""
        subprocess.run([sys.executable, str(MAKE), '--checkout', str(self.checkout), str(out)], check=True)
        return Path(out)

    # The lab chat's hooks (lab/chat.py): the agent edits the run page in a lab worktree of the checkout, and Keep it
    # files an agent-runner task that applies the patch.
    plan = None  # the command that files a task (text, then its flags); None: the checkout's `run plan add F`

    def origin(self) -> Path:
        """The checkout the lab started from (point() moves `checkout` to a lab worktree)."""
        return getattr(self, '_origin', self.checkout)

    def chat_root(self) -> Path:
        return self.origin()

    def chat_dir(self, root: Path) -> Path:
        return Path(root) / '.runner' / 'lab'

    def point(self, worktree) -> None:
        """Show the run page from this checkout (a lab worktree)."""
        self._origin = self.origin()
        self.checkout = Path(worktree)
        self.page_dir = self.checkout / 'agent_runner' / 'page'

    def chat_paths(self) -> list[str]:
        return ['agent_runner/page', 'agent_runner/web_page.html']

    def chat_brief(self) -> str:
        return ('You edit the agent_runner run page in this checkout: only files under agent_runner/page/ and '
                'agent_runner/web_page.html. Read docs/STYLE.md and the docs/style file for the area first.')

    def chat_style(self) -> Path | None:
        """The lab chat sidebar's tokens: the run page's 010-shared.css in the install the `agent-runner` command
        runs from (its script's interpreter's site-packages), else in the checkout the lab started from."""
        import shutil  # here, not at the top: the imports stay as other work has them
        part = Path('page') / '010-shared.css'
        cmd = shutil.which('agent-runner')
        if cmd:
            try:
                first = Path(cmd).read_text(encoding='utf-8', errors='replace').splitlines()[0]
            except (OSError, IndexError):
                first = ''
            if first.startswith('#!') and first[2:].split():
                venv = Path(first[2:].split()[0]).parent.parent
                for pkg in sorted(venv.glob('lib/python*/site-packages/agent_runner')):
                    if (pkg / part).is_file():
                        return pkg / part
        mine = self.origin() / 'agent_runner' / part
        return mine if mine.is_file() else None

    def file_task(self, title: str, patch, files: list[str], branch: str) -> tuple[bool, str]:
        """Files `run plan add F` with a task that applies the patch; (ok, what it said)."""
        text = (f'Lab change: {title}. Apply the patch {patch} (made in the lab chat, branch {branch}) '
                f'with git apply, look at it in the lab at phone and wide width, and keep the page tests passing.')
        plan = self.plan or [str(self.origin() / 'run'), 'plan', 'add', 'F']
        r = subprocess.run([*plan, text, '--files', ','.join(files), '--pri', 'normal'], cwd=self.origin(),
                           capture_output=True, text=True)
        return r.returncode == 0, (r.stdout or r.stderr).strip()


ADAPTER = AgentRunnerAdapter()
