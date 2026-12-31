#!/usr/bin/env python3
"""Several chats in the lab chat's sidebar: a chat list with New chat, switched like the run page's chats.

    python3 -m lab.chats --adapter examples/hello [--port N] [--bind ADDR] [--token T] [--agent CMD]
    open the printed /lab/chat URL

- Each chat is the lab chat itself (lab/chat.py's Chat, reused as it is): its own lines, its own agent and its own lab
  worktree on a lab/* branch of its own, made at its first message.
- One chat is open. The lab frame shows the open chat's worktree (its changes and the adapter's variations of them);
  a chat with no worktree yet shows the project checkout. Opening another chat switches the served page, and the
  frame reloads.
- An agent at work in a chat that is not open goes on; its edits wait in its worktree until that chat is opened.
- Each chat has its own variations (lab/variations.py): asked how something could look better, its agent makes a few
  takes; the toggles show the open chat's, and a chat opened again shows the take it was showing.

Routes, beside the lab chat's own (/lab/chat/lines, /tap, /say, /keep go to the open chat):
- GET /lab/chats: the chat list, [{id, name, open, busy, branch}];
- POST /lab/chats/new: a new chat, opened;
- GET /lab/chats/branches: {"chats": {id: branch}, "branches": [the project's other local branches]};
- POST /lab/chats/branch {"name", "from": "" | "this" | a branch}: a new concept, a chat on a branch of its own from
  there (the bar's branch menu);
- POST /lab/chats/open {"id": ...}: open that chat;
- POST /lab/chats/rename {"id": ..., "title": ...}: name that chat (an empty title: named by what was said first);
- POST /lab/chats/remove {"id": ...}: take that chat off the list (its worktree and branch stay);
  minimizing the tab strip and each chat's unsent draft are kept by the page itself (localStorage), as on the run page;
- the variations' routes (/lab/chat/variations, /lab/chat/variations/more|show|keep, /lab/chat/variation/<name>/...)
  answer for the open chat.
"""
from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # so `python3 lab/chats.py` finds the lab package too
    sys.path.insert(0, str(ROOT))

from lab import chat as lab_chat, chat_style, server, variations as lab_variations, view as lab_view  # noqa: E402
from lab.adapter import Adapter, Answer, Request, load  # noqa: E402

CHATS_HTML = Path(__file__).resolve().parent / 'chats.html'
NAME_LEN = 40  # a chat's name: the first words the person said in it, at most this long
TITLE_LEN = 80  # a name the person gave a chat (Rename), at most this long, as the run page's


STOP = set("""a an the and or but if then so to of in on at by for with from into onto about as is are was were be
been being am do does did can could will would should shall may might must i me my we our you your it its this that
these those there here please pls make let lets just also some any all more less very really bit little now again get
put show change add set use want need like would could see look give take try have has had what how why when where
which who not no yes ok okay thanks thank hi hello hey too than one them they their he she him her up down out over""".split())
TITLE_WORDS = 5  # an automatic chat name: at most this many words of what the chat is about


def topic_words(text: str) -> list[str]:
    """The words of a message that say what it is about: no filler words, no numbers or one-letter words."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9'-]*", text)
    return [w for w in words if len(w) > 1 and w.lower() not in STOP]


def purpose_title(text: str) -> str:
    """A short name (2-5 words) for what a message is about, e.g. 'make the header blue' -> 'Header blue'."""
    words = topic_words(text)[:TITLE_WORDS]
    if len(words) < 2:  # too few topic words to name it ('make it red'): its first words as said
        words = text.split()[:TITLE_WORDS]
    if not words:
        return ''
    title = ' '.join(words)
    return title[0].upper() + title[1:]


def auto_title(said: list[str]) -> str:
    """A chat's automatic name from what the person said: set by the first message, and set again when a message
    moves to another topic (it shares no topic word with the talk so far); short replies ('ok', 'yes') keep it."""
    title, seen = '', set()
    for text in said:
        words = {w.lower() for w in topic_words(text)}
        if not words:
            continue
        if not title or (len(words) >= 2 and not words & seen):
            title, seen = purpose_title(text), set()
        seen |= words
    return title


class ListedChat(lab_chat.Chat):
    """A lab chat in the list: it shows its worktree in the lab only while it is the open chat."""

    def __init__(self, chats: 'Chats', cid: str, **kw):
        self.chats = chats
        self.id = cid
        self.start = ''  # the commit its branch starts from (Chats.branch); empty: the project checkout's
        super().__init__(chats.adapter, root=chats.root, **kw)
        self.variations = lab_variations.Variations(self)
        self.title = ''  # the name the person gave it (Rename); empty: named by the first thing said in it

    def shown(self) -> Path:
        """The checkout the lab shows for this chat: the variation it shows, its worktree, or the project checkout."""
        vs = self.variations
        name = vs.state()['showing']
        if name != lab_variations.ORIGINAL:
            got = vs.find(name)
            if got is not None:
                return Path(got['worktree'])
        return self.worktree or self.chats.root

    @property
    def name(self) -> str:
        if self.title:
            return self.title
        with self.lock:
            said = next((ln['text'] for ln in self.lines if ln['who'] == 'person'), '')
        said = auto_title([ln['text'] for ln in self.lines if ln['who'] == 'person']) or ' '.join(said.split())
        if not said:  # talked to in its terminal only: its number tells it from the others
            return f'Chat {self.id[1:]}' if self.session else 'New chat'
        return said if len(said) <= NAME_LEN else said[:NAME_LEN - 1].rstrip() + '…'

    def point(self, wt: Path) -> None:
        """Serve this worktree only while this chat is open; a chat at work in the background keeps it to itself."""
        with self.chats.showing:
            if self.chats.open is self:
                self.chats.show(wt)

    def make_worktree(self) -> Path:
        """As the lab chat's, on a branch named for this chat too, so two chats started in one second differ."""
        if self.worktree is None:
            self.branch = f"lab/{time.strftime('%Y%m%d-%H%M%S')}-{self.id}"
            at = self.place() / self.branch.replace('/', '-')
            at.parent.mkdir(parents=True, exist_ok=True)
            lab_chat.git('worktree', 'add', '-b', self.branch, str(at), *([self.start] if self.start else []), cwd=self.root)
            self.worktree = at
            self.point(at)
        return self.worktree


def _said(e: subprocess.CalledProcessError) -> str:
    err = e.stderr.decode('utf-8', 'replace') if isinstance(e.stderr, bytes) else e.stderr
    return (err or str(e)).strip()[-300:]


class Chats:
    """The chat list for one project's adapter: its chats, the open one, and the page the lab shows for it."""

    def __init__(self, adapter: Adapter, agent=None, root: Path | None = None):
        self.adapter = adapter
        self.root = Path(root).resolve() if root else lab_chat.project_root(adapter)
        self.page_rel = Path(adapter.page_dir).resolve().relative_to(self.root)
        self.agent = agent
        self.lock = threading.Lock()  # the list
        self.showing = threading.RLock()  # which chat is open and the page the lab serves for it, changed together
        self.chats: list[ListedChat] = []
        self.open: ListedChat | None = None
        self.url = ''
        self.view = None  # the lab's view of the person's screen (lab/view.py), set by serve()
        self.made = 0
        self.new()

    def show(self, wt: Path) -> None:
        """Serve the page from this checkout: the open chat's worktree, or the project checkout."""
        if hasattr(self.adapter, 'point'):
            self.adapter.point(Path(wt))
        else:
            self.adapter.page_dir = Path(wt) / self.page_rel

    def new(self) -> ListedChat:
        """A new chat, opened: the lab serves the project checkout until its agent makes its worktree."""
        with self.showing:
            self.show(self.root)  # first, as the lab chat reads the page folder's place in the checkout when made
            with self.lock:
                self.made += 1
                chat = ListedChat(self, f'c{self.made}', agent=self.agent)
                chat.url = self.url
                chat.view = self.view
                self.chats.append(chat)
            self.open = chat
        return chat

    def branches(self) -> dict:
        """The branch of each chat, and the project's other local branches, the last changed first."""
        with self.lock:
            mine = {c.id: c.branch for c in self.chats if c.branch}
        out = lab_chat.git('for-each-ref', '--sort=-committerdate', '--format=%(refname:short)', 'refs/heads',
                           cwd=self.root, check=False)
        return {'chats': mine, 'branches': [b for b in out.splitlines() if b and b not in mine.values()]}

    def branch(self, name: str = '', start: str = '') -> tuple[ListedChat | None, str]:
        """A new concept: a chat, opened, with its worktree made at once. `start`: '' the project checkout's commit,
        'this' a copy of what the open chat shows (its unsaved edits too), or a local branch, which stays as it is.
        Returns (the chat, '') or (None, what went wrong)."""
        with self.showing:
            before, diff, at = self.open, b'', ''
            try:
                if start == 'this' and before is not None and before.worktree is not None:
                    wt = before.shown()
                    at = lab_chat.git('rev-parse', 'HEAD', cwd=wt).strip()
                    snap = before.variations.snapshot(wt, at)
                    diff = subprocess.run(['git', 'diff', '--binary', at, snap, '--', *before.paths()], cwd=wt,
                                          check=True, capture_output=True).stdout
                elif start and start != 'this':
                    if start not in lab_chat.git('for-each-ref', '--format=%(refname:short)', 'refs/heads',
                                                 cwd=self.root).splitlines():
                        return None, f'There is no branch {start}.'
                    at = lab_chat.git('rev-parse', f'refs/heads/{start}', cwd=self.root).strip()
                    page = self.page_rel.as_posix()
                    if page != '.' and not lab_chat.git('ls-tree', at, '--', page, cwd=self.root, check=False).strip():
                        return None, f'{start} does not have this page ({page}).'
            except subprocess.CalledProcessError as e:
                return None, f'The copy could not be made: {_said(e)}'
            chat = self.new()
            chat.start = at
            chat.title = ' '.join(str(name).split())[:TITLE_LEN] or (start if start and start != 'this' else '')
            if not chat.title and start == 'this' and before is not None:
                chat.title = f'Copy of {before.name}'[:TITLE_LEN]
            if not chat.title:
                chat.title = f'Concept {chat.id[1:]}'
            try:
                wt = chat.make_worktree()
                if diff:
                    subprocess.run(['git', 'apply', '--whitespace=nowarn'], input=diff, cwd=wt, check=True,
                                   capture_output=True)
            except subprocess.CalledProcessError as e:
                self.remove(chat.id)
                if before is not None:
                    self.switch(before.id)
                return None, f'The branch could not be made: {_said(e)}'
            return chat, ''

    def get(self, cid: str) -> ListedChat | None:
        with self.lock:
            return next((c for c in self.chats if c.id == cid), None)

    def switch(self, cid: str) -> ListedChat | None:
        """Open that chat: the lab now serves its worktree (the project checkout when it has none yet)."""
        chat = self.get(cid)
        if chat is not None:
            with self.showing:
                self.open = chat
                self.show(chat.shown())
        return chat

    def rename(self, cid: str, title: str) -> ListedChat | None:
        """Give that chat a name of its own; an empty name goes back to the first thing said in it."""
        chat = self.get(cid)
        if chat is not None:
            chat.title = ' '.join(str(title).split())[:TITLE_LEN]
        return chat

    def remove(self, cid: str) -> ListedChat | None:
        """Take that chat off the list. Its lab worktree and branch stay on disk, so nothing kept is lost. The open
        chat removed: the one beside it opens; the last one removed: a new chat opens."""
        with self.showing:
            with self.lock:
                chat = next((c for c in self.chats if c.id == cid), None)
                if chat is None:
                    return None
                at = self.chats.index(chat)
                self.chats.remove(chat)
                rest = list(self.chats)
            if self.open is chat:
                if rest:
                    self.switch(rest[min(at, len(rest) - 1)].id)
                else:
                    self.new()
        chat.end_terminal()
        return chat

    def end_terminals(self, stopped: bool) -> None:
        """The lab closes: its terminals too. A restart (not `stopped`) leaves the Claude Code in them at work."""
        for c in list(self.chats):
            if stopped:
                c.end_terminal()
            else:
                c.terminals.close()

    def listing(self) -> list[dict]:
        with self.lock:
            chats, open_ = list(self.chats), self.open
        return [{'id': c.id, 'name': c.name, 'open': c is open_, 'busy': c.busy} for c in chats]


def chats_html(name: str = 'project', token: str = server.TOKEN, style=None) -> str:
    """The lab chat's page, with its variations' toggles, and the chat list at the top of its sidebar."""
    page = lab_variations.variations_html(name, token, style)
    head, rest = CHATS_HTML.read_text(encoding='utf-8').split('<!--END LIST-->', 1)
    page = page.replace('<div id="lines">', head + '<div id="lines">', 1)
    return page.replace('</body>', rest + '</body>', 1)


class ChatsAdapter(Adapter):
    """The project's adapter with the chat list's routes and the open chat's routes in front of it."""

    def __init__(self, inner: Adapter, chats: Chats, token: str = server.TOKEN):
        self.inner = inner
        self.chats = chats
        self.token = token

    @property
    def name(self):
        return self.inner.name

    @property
    def page_dir(self):
        return self.inner.page_dir

    def watch(self):
        return self.inner.watch()

    def example(self):
        return self.inner.example()

    def hold(self) -> bool:
        """The open chat's agent is mid-edit: the frame waits for the end of its turn."""
        open_ = self.chats.open
        return bool(open_ and open_.editing)

    def answer(self, request: Request) -> Answer | None:
        method, path, chats = request.method.upper(), request.path, self.chats
        if method == 'GET' and path == '/lab/chat':
            return Answer.of_text(chats_html(self.name, self.token, chat_style.style_file(self.inner)),
                                  type='text/html; charset=utf-8')
        if method == 'GET' and path == '/lab/chats':
            return Answer.of_json(chats.listing())
        if method == 'GET' and path == '/lab/chats/branches':
            return Answer.of_json(chats.branches())
        if path in ('/lab/chats/new', '/lab/chats/open', '/lab/chats/rename', '/lab/chats/remove', '/lab/chats/branch'):
            if method != 'POST':
                return Answer.of_json({'error': 'POST only'}, 405)
            if path == '/lab/chats/new':
                return Answer.of_json({'id': chats.new().id})
            try:
                body = request.json() or {}
            except ValueError:
                return Answer.of_json({'error': 'not JSON'}, 400)
            body = body if isinstance(body, dict) else {}
            if path == '/lab/chats/branch':
                made, why = chats.branch(str(body.get('name') or ''), str(body.get('from') or ''))
                return Answer.of_json({'id': made.id} if made else {'error': why}, 200 if made else 409)
            cid = str(body.get('id', ''))
            if path == '/lab/chats/rename':
                got = chats.rename(cid, str(body.get('title', '')))
            elif path == '/lab/chats/remove':
                got = chats.remove(cid)
            else:
                got = chats.switch(cid)
            if got is None:
                return Answer.of_json({'error': 'no such chat'}, 404)
            return Answer.of_json({'id': cid})
        if path.startswith('/lab/chat/'):  # the open chat answers its own routes and its variations' routes
            with chats.showing:
                open_ = chats.open
            return lab_variations.VariationsAdapter(self.inner, open_, open_.variations, self.token).answer(request)
        return self.inner.answer(request)


def serve(adapter: Adapter, port: int = 0, bind: str = '127.0.0.1', token: str = server.TOKEN,
          chats: Chats | None = None):
    """Start the lab with its chat list for this adapter; returns (server, chats)."""
    chats = chats or Chats(adapter)
    chats.view = lab_view.ViewAdapter(ChatsAdapter(adapter, chats, token))  # /lab/view/screen for python3 -m lab.view
    srv = server.serve(chats.view, port, bind, token)
    srv.on_close = chats.end_terminals
    host = '127.0.0.1' if bind in ('', '0.0.0.0') else bind
    chats.url = f'http://{host}:{srv.server_address[1]}/lab?t={quote(token, safe="")}'
    with chats.lock:
        for c in chats.chats:
            c.url = chats.url
            c.view = chats.view
    return srv, chats


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--adapter', type=Path, required=True, help="the project's adapter.py, or the folder holding it")
    ap.add_argument('--port', type=int, default=8791)
    ap.add_argument('--bind', default='127.0.0.1')
    ap.add_argument('--token', default=server.TOKEN)
    ap.add_argument('--agent', default=shlex.join(lab_chat.AGENT), help='the agent command; the prompt goes last')
    a = ap.parse_args(argv)
    adapter = load(a.adapter)
    srv, _ = serve(adapter, a.port, a.bind, a.token, Chats(adapter, agent=shlex.split(a.agent)))
    print(f'lab chat: http://{a.bind}:{srv.server_address[1]}/lab/chat?t={quote(a.token, safe="")}', flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
