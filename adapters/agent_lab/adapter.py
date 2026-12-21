"""A lab of a lab: the adapter whose page is the lab itself (its chat page, chat list and frame), running on
agent-runner's adapter (adapters/agent_runner), so the outer lab's chat can change the inner lab's page live while
the person watches the run page inside it.

    python3 -m lab --adapter adapters/agent_lab --chat

The page files are the lab's own page files in lab/ (chat.html, chats.html, variations.js, inspect_pick.js): the
outer lab watches them, so an edit there reloads the inner lab. The inner lab's page uses addresses from the root
('/lab/chat/lines', "/?t=lab"), which are the outer lab's own; they are moved under /inner/ (INNER), and answered
here with fake example data: no real chat, agent or view starts inside. The inner lab's frame shows the run page at
/p/busy/ (the busy example project); every other request (the run page's own) goes to agent-runner's adapter, then its page files.
"""
from __future__ import annotations

import json
import mimetypes
import re
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lab import chat as lab_chat  # noqa: E402
from lab import chat_style, server  # noqa: E402
from lab import sleep as lab_sleep  # noqa: E402
from lab import variations as lab_variations  # noqa: E402
from lab.adapter import Adapter, Answer, Request, load  # noqa: E402

INNER = '/inner'  # the inner lab's own addresses go under here
PAGE = '/p/busy'  # the inner lab's frame: the busy example project's run page, at its own address (its requests
# are relative to it, and its Home links need a real /p/KEY/ path)
LAB_DIR = ROOT / 'lab'

EXAMPLE = {
    'chats': [{'id': 'c1', 'name': 'Make the task rows easier to tap', 'open': True, 'busy': False},
              {'id': 'c2', 'name': 'Show the queue first on a phone', 'open': False, 'busy': False}],
    'lines': [{'who': 'person', 'text': 'Make the task rows easier to tap', 'at': 0},
              {'who': 'agent', 'text': 'Done: each task row is now 44 px tall. Have a look on the phone width.',
               'at': 0}],
    'variations': {'showing': 'original', 'ask': '', 'items': [], 'busy': False},
}
AGENT_SAYS = 'This is the inner lab: no agent works here. Its answers are example data.'

_ROOT_ADDRESS = re.compile(r'''(['"`])/lab/''')
_CHAT_ADDRESS = re.compile(r'''(['"`])(chats?/|\./chats(?=['"`]))''')  # B16: the chat page's addresses, relative to /lab/chat
_FRAME_SRC = re.compile(r'''src="/\?t=''')


def inner_addresses(page: str) -> str:
    """The inner lab's page with its root addresses moved under INNER, so they do not reach the outer lab."""
    page = _ROOT_ADDRESS.sub(lambda m: m.group(1) + INNER + '/lab/', page)
    page = _CHAT_ADDRESS.sub(lambda m: m.group(1) + INNER + '/lab/' + m.group(2).removeprefix('./'), page)
    return _FRAME_SRC.sub(f'src="{PAGE}/?t=', page)


class AgentLabAdapter(Adapter):
    """The lab's page, on agent-runner's run page, with fake answers to the inner lab's own requests."""

    name = 'agent-lab'

    def __init__(self, runner: Adapter | None = None):
        super().__init__(page_dir=LAB_DIR, example=EXAMPLE)
        self._runner = runner
        self.lock = threading.Lock()
        self.lines = list(EXAMPLE['lines'])
        self.sleep = lab_sleep.Sleep()  # the inner lab's own sleep fake, apart from the outer one

    @property
    def runner(self) -> Adapter:
        """agent-runner's adapter, the inner lab's project (loaded at first use)."""
        if self._runner is None:
            self._runner = load(ROOT / 'adapters' / 'agent_runner')
        return self._runner

    def watch(self) -> list[Path]:
        """The inner lab's page files: an edit to one reloads the inner lab."""
        return sorted(p for p in Path(self.page_dir).glob('*') if p.is_file() and p.suffix in ('.html', '.js'))

    def page_file(self, name: str) -> str:
        """A page file from page_dir (a chat's worktree once the outer chat edits them), else the lab's own."""
        for base in (Path(self.page_dir), LAB_DIR):
            try:
                return (base / name).read_text(encoding='utf-8')
            except OSError:
                continue
        return ''

    def page_html(self) -> str:
        """The inner lab chat's page, put together as lab/chat.py, lab/variations.py and lab/chats.py do, from the
        page files in page_dir, and its root addresses moved under INNER."""
        style = chat_style.style_file(self.runner)
        page = server.frame_html(self.runner.name, server.TOKEN)  # chat.py's chat_html
        page = page.replace('<body><nav>', '<body><div id="lab"><nav>', 1)
        page = page.replace('</main><script>', '</main></div><script>', 1)
        side = self.page_file('chat.html').replace('/*CHAT_TOKENS*/', chat_style.tokens(style), 1)
        side += '<script>' + self.page_file('inspect_pick.js') + '</script>'
        page = page.replace('</body>', side + '</body>', 1)
        page = page.replace('</body>', '<script>' + self.page_file('variations.js') + '</script></body>', 1)
        head, _, rest = self.page_file('chats.html').partition('<!--END LIST-->')  # chats.py's chats_html
        page = page.replace('<div id="lines">', head + '<div id="lines">', 1)
        page = page.replace('</body>', rest + '</body>', 1)
        return inner_addresses(page)

    def inner_answer(self, method: str, path: str, request: Request) -> Answer:
        """A fake answer to the inner lab's own request (path without INNER)."""
        got = lab_sleep.route(self.sleep, method, path, request.body)
        if got is not None:
            return got
        if method == 'GET':
            if path == '/lab/print':
                return Answer.of_text(server.page_print(self.runner))
            if path == '/lab/chat/lines':
                with self.lock:
                    return Answer.of_json(list(self.lines))
            if path == '/lab/chats':
                return Answer.of_json(EXAMPLE['chats'])
            if path == '/lab/chat/variations':
                return Answer.of_json(EXAMPLE['variations'])
            return Answer.of_json({'error': 'no such inner lab route'}, 404)
        try:
            body = request.json() or {}
        except ValueError:
            return Answer.of_json({'error': 'not JSON'}, 400)
        if not isinstance(body, dict):
            body = {}
        if path == '/lab/chat/say':
            text = str(body.get('text', ''))
            with self.lock:
                self.lines.append({'who': 'person', 'text': text, 'at': 0})
                self.lines.append({'who': 'agent', 'text': AGENT_SAYS, 'at': 0})
            return Answer.of_json({'ok': True})
        if path == '/lab/chat/tap':
            line = lab_chat.tap_line(body) if body.get('path') else 'Tapped.'
            with self.lock:
                self.lines.append({'who': 'tap', 'text': line, 'at': 0})
            return Answer.of_json({'line': line})
        if path == '/lab/chats/new':
            return Answer.of_json({'id': 'c3'})
        if path == '/lab/chats/open':
            return Answer.of_json({'id': str(body.get('id', ''))})
        if path.startswith('/lab/chat/') or path.startswith('/lab/chats/'):
            return Answer.of_json({'ok': True, 'said': 'The inner lab keeps nothing: example data only.'})
        return Answer.of_json({'error': 'no such inner lab route'}, 404)

    def runner_file(self, path: str) -> Answer | None:
        """A file of the run page's folder at this path, or None."""
        file = lab_variations.page_file(Path(self.runner.page_dir), path.lstrip('/'))
        if file is None:
            return None
        kind = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
        if kind.startswith('text/') or kind in ('application/javascript', 'application/json'):
            kind += '; charset=utf-8'
        return Answer(200, kind, file.read_bytes())

    def answer(self, request: Request) -> Answer | None:
        method, path = request.method.upper(), request.path
        if method == 'GET' and path in ('/', '/index.html'):
            return Answer.of_text(self.page_html(), type='text/html; charset=utf-8')
        if path.startswith(INNER + '/lab/'):
            return self.inner_answer(method, path[len(INNER):], request)
        got = self.runner.answer(Request(method, path, request.query, request.body))
        if got is None and method == 'GET':
            got = self.runner_file(path)
        return got


ADAPTER = AgentLabAdapter()
