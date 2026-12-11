"""agent-runner's adapter: its run page, its busy example run, and fake answers to the page's requests.

The page comes from an agent-runner checkout: `AGENT_RUNNER_CHECKOUT` in the environment, else ~/repos/agent-runner (`AGENT_RUNNER` is taken: agent-runner
sets it to 1 in its sessions). Only
its page files are read (agent_runner/web_page.html and agent_runner/page/*), joined the way agent-runner's own
server joins them. No run, no project state: the page is shown on busy.json (moved from agent-runner's
tests/fixtures/lab/busy.json), and every request it sends is answered here: /snapshot, /events and /goals below, the
rest (/settings, /tools, /feed/NAME, /task/ID ...) in answers.py, from busy.json and answers.json.

    python3 adapters/agent_runner/make_example.py [PATH]   write busy.json again from agent-runner's demo project
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from lab.adapter import Adapter, Answer, Request

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / 'busy.json'
MAKE = HERE / 'make_example.py'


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

    def page_html(self) -> str:
        text = self.page_text()
        page = text.replace('/*PAGE_PRINT*/', self.page_print(text), 1)
        return page.replace('/*UI_THEMES*/', self.themes_css(), 1)

    def snapshot(self) -> dict:
        """The example run, stamped with this page's print and boot, as a run's /snapshot is."""
        s = self.example() or {}
        s.update(page=self.page_print(), boot=self.boot, restart_needed='')
        return s

    def answer(self, request: Request) -> Answer | None:
        method, path = request.method.upper(), request.path
        if method == 'GET':
            if path == '/':
                return Answer.of_text(self.page_html(), type='text/html; charset=utf-8')
            if path == '/snapshot':
                return Answer.of_json(self.snapshot())
            if path == '/events':  # one snapshot, then the browser asks again (retry), as a stream that went quiet
                body = 'retry: 2000\ndata: ' + json.dumps(self.snapshot()) + '\n\n'
                return Answer.of_text(body, type='text/event-stream; charset=utf-8')
            if path == '/goals':  # no run state here: the example's goals (none) instead of the run's
                return Answer.of_json({'ok': True, 'code': 0, 'out': '', 'argv': [],
                                       'goals': (self.example() or {}).get('goals', [])})
            got = _answers().answer(self.example() or {}, request)  # /settings, /feed/NAME, /task/ID and the rest
            if got is not None:
                return got
        return super().answer(request)

    def make_example(self, out: Path = EXAMPLE) -> Path:
        """Write the busy example run again from the checkout's demo project (in a process of its own, as it loads
        agent-runner's code)."""
        subprocess.run([sys.executable, str(MAKE), '--checkout', str(self.checkout), str(out)], check=True)
        return Path(out)


ADAPTER = AgentRunnerAdapter()
