#!/usr/bin/env python3
"""Variations in the lab chat: a few takes on one ask, shown as toggles (Original / A / B / C).

    python3 -m lab --chat --adapter examples/hello   (or python3 -m lab.variations --adapter ...)
    open the printed /lab/chat URL

- Asked something like "how could we make the heading look better" ("look better", "variations", "a few options"),
  the chat's agent makes a few variations instead
  of one change: each in a lab worktree of its own, all started from the chat's page as it is now.
- The toggles sit above the chat's box. A tap shows that variation in the lab frame (the frame reloads); Original is
  the chat's page without any. Compare puts the original beside the one shown.
- Keep this one: that variation's edits become the chat's change (Keep it then saves them, as for any change); the
  other variations are dropped. More makes a few more takes on the same ask.

This is the lab chat (lab/chat.py) with these routes in front of it; it asks nothing more of the adapter.
"""
from __future__ import annotations

import argparse
import copy
import mimetypes
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # so `python3 lab/variations.py` finds the lab package too
    sys.path.insert(0, str(ROOT))

from lab import chat as lab_chat, chat_style, server  # noqa: E402
from lab.adapter import Adapter, Answer, Request, load  # noqa: E402

COUNT = 3  # variations made for one ask, and again for each More
ORIGINAL = 'original'
VARIATIONS_JS = Path(__file__).resolve().parent / 'variations.js'
# an ask for takes rather than for one change: "how could we make X look better", "show me a few options"
ASK = re.compile(r'\b(look|looks|feel|feels|read|reads) (better|nicer|cleaner)\b|\bvariations?\b'
                 r'|\b(a few|some|several|other|more) (options|takes|alternatives|versions|looks)\b', re.I)
# one direction per take: the first set uses the first three, each More the next three, so no two takes of a set,
# and no take of a later set, share a direction (after all of them, they come round again)
TAKES = ('the smallest change that clearly makes it better',
         'a bolder take: rework the layout, spacing and hierarchy',
         'a different direction from the other takes: another type, colour or density',
         'a quiet, minimal take: strip decoration, more white space, one restrained colour',
         'a colour-led take: a bold palette or strong contrast, the layout kept as it is',
         'a typographic take in a clean sans-serif: size, weight and letter spacing; no italics, no serif',
         'a compact take: tighter spacing and smaller type, more on screen at once',
         'a playful take: shapes, borders, a small accent or a touch of motion',
         'a structural take: change the arrangement: alignment, grouping, order, or a panel around it')
# who made the snapshot commits (they stay inside the lab worktrees, never on a project branch)
WHO = {'GIT_AUTHOR_NAME': 'agent-lab', 'GIT_AUTHOR_EMAIL': 'lab@localhost',
       'GIT_COMMITTER_NAME': 'agent-lab', 'GIT_COMMITTER_EMAIL': 'lab@localhost'}


def wants_variations(said: str) -> bool:
    """True when the ask is for a few takes ("how could we make X look better"), not for one change."""
    return bool(ASK.search(said or ''))


def take_of(i: int) -> str:
    """The direction of the i-th take (A is 0): one of its own within a set, and new for each More."""
    return TAKES[i % len(TAKES)]


def name_of(i: int) -> str:
    """A, B, ... Z, then AA, AB, ..."""
    out = ''
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


class Variations:
    """The variations of one chat: their lab worktrees, which one the frame shows, keep and more."""

    def __init__(self, chat: lab_chat.Chat, count: int = COUNT):
        self.chat = chat
        self.count = count
        self.items: list[dict] = []  # {name, worktree, state: making|ready|failed, said, ask}
        self.showing = ORIGINAL
        self.base = ''  # the snapshot commit every variation of this set starts from
        self.ask = ''
        self.lock = threading.Lock()
        self.threads: list[threading.Thread] = []
        self.copies: dict = {}  # T37: the adapter pointed at each variation's worktree (by its path)

    # --- git: a commit of a checkout's page files as they are, without touching its index or branch
    def snapshot(self, wt: Path, parent: str = 'HEAD') -> str:
        index = self.chat.place() / f'.index-{os.getpid()}-{threading.get_ident()}'
        index.parent.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, GIT_INDEX_FILE=str(index), **WHO)
        try:
            def g(*args):
                return subprocess.run(['git', *args], cwd=wt, env=env, check=True, capture_output=True,
                                      text=True).stdout.strip()
            g('read-tree', parent)
            g('add', '-A', '--', *self.chat.paths())
            return g('commit-tree', g('write-tree'), '-p', parent, '-m', 'lab: snapshot')
        finally:
            index.unlink(missing_ok=True)

    def page_dir(self, name: str) -> Path | None:
        """The page folder a variation (or the original) is served from."""
        if name == ORIGINAL:
            return Path(self.chat.worktree) / self.chat.page_rel if self.chat.worktree else None
        got = self.find(name)
        return Path(got['worktree']) / self.chat.page_rel if got else None

    def find(self, name: str) -> dict | None:
        with self.lock:
            return next((v for v in self.items if v['name'] == name), None)

    def state(self) -> dict:
        with self.lock:
            return {'showing': self.showing, 'ask': self.ask,
                    'items': [{k: v[k] for k in ('name', 'state', 'said')} for v in self.items],
                    'busy': any(v['state'] == 'making' for v in self.items)}

    # --- make
    def prompt(self, v: dict, i: int, taps: list[str], others: list[str]) -> str:
        take = v.get('take') or take_of(i)
        with self.lock:  # the takes made beside this one, at the same time: it cannot see them, so it hears their briefs
            siblings = [f"{x['name']}: {x['take']}" for x in self.items
                        if x.get('set') == v.get('set') and x is not v and x.get('take')]
        beside = ('\nTakes being made beside yours, at the same time, each in its own direction (stay out of '
                  'theirs):\n' + '\n'.join(siblings)) if siblings else ''
        before = ('\nTakes already made, which yours must differ from:\n' + '\n'.join(others)) if others else ''
        return (self.own_view(self.chat.prompt(v['ask'], taps), v['name']) +
                f"\n\nThis is variation {v['name']}: the person will toggle between several variations of this ask "
                f'and keep one. Make {take}; keep it different from the other variations.{beside}{before}')

    def view_url(self, name: str) -> str:
        """The lab address of this variation's own page (served from its worktree), for its agent's lab.view."""
        return f"{self.chat.base}/lab/chat/variation/{quote(name, safe='')}/?t={quote(self.chat.token, safe='')}"

    def own_view(self, text: str, name: str) -> str:
        """The chat's prompt with the view pointed at this variation's page: the person's frame shows the original,
        so lab.view on the chat's address would show the page without this variation's edits."""
        url = self.chat.url
        if not url or not self.chat.base:
            return text
        # a lab.view command with no page address (the person's ask may write one so): it gets this variation's
        text = BARE_VIEW.sub(lambda m: m.group(1) + self.view_url(name) + ' ', text)
        if url not in text:
            return text
        text = text.replace(url, self.view_url(name))
        text = text.replace("After your edit the person's frame reloads by itself; take a shot again to check.",
                            'After your edit, take a shot again to check it.')
        return text + (f"\nThe lab.view commands above show your variation's own page (the files in this folder), at "
                       "the person's screen size; the person's frame keeps showing the original until they pick a "
                       'variation.')

    def make(self, ask: str, count: int | None = None, wait: bool = False) -> list[str]:
        """Start `count` variations of this ask, each in a lab worktree of its own; returns their names."""
        chat = self.chat
        count = count or self.count
        base_wt = chat.make_worktree()
        with chat.lock:  # the taps so far go with these variations, as with a turn of the chat
            taps = chat.taps[:]
            del chat.taps[:len(taps)]
        with self.lock:
            fresh = not self.items
            self.ask = ask
            others = [f"{v['name']}: {v['said']}" for v in self.items if v['said']]
            start = len(self.items)
        if fresh:
            self.base = self.snapshot(base_wt)
        made, starts = [], []
        for i in range(start, start + count):
            name = name_of(i)
            at = chat.place() / f"{(chat.branch or 'lab').replace('/', '-')}-{name}-{time.strftime('%H%M%S')}"
            v = {'name': name, 'worktree': at, 'state': 'making', 'said': '', 'ask': ask,
                 'take': take_of(i), 'set': start}
            try:
                lab_chat.git('worktree', 'add', '--detach', str(at), self.base, cwd=chat.root)
            except subprocess.CalledProcessError as e:
                chat.add('lab', f'Variation {name} could not start: {(e.stderr or str(e)).strip()}')
                continue
            with self.lock:
                self.items.append(v)
            made.append(name)
            starts.append((v, i))
        for v, i in starts:  # every take of the set is listed first, so each prompt names all its siblings
            t = threading.Thread(target=self._run, args=(v, i, taps, others), name=f"lab-variation-{v['name']}",
                                 daemon=True)
            self.threads.append(t)
            t.start()
        if made:
            chat.add('lab', f"Making {len(made)} variations ({', '.join(made)}): they show above the box as they are ready.")
        if wait:
            self.join()
        return made

    def _run(self, v: dict, i: int, taps: list[str], others: list[str]) -> None:
        try:
            r = subprocess.run(self.chat.agent + [self.prompt(v, i, taps, others)], cwd=v['worktree'],
                               env=lab_chat.agent_env(), capture_output=True, text=True, timeout=1800)
            said = (r.stdout or r.stderr or '(no answer)').strip()
            with self.lock:
                v.update(state='ready' if r.returncode == 0 else 'failed', said=said)
            self.chat.add('agent', f"Variation {v['name']}: {said}")
        except Exception as e:  # shown in the chat, the others go on
            with self.lock:
                v.update(state='failed', said=str(e))
            self.chat.add('lab', f"Variation {v['name']} did not run: {e}")
        with self.lock:
            done = not any(x['state'] == 'making' for x in self.items)
            ready = [x['name'] for x in self.items if x['state'] == 'ready']
        if done and ready:
            self.chat.add('lab', f"Ready: {', '.join(ready)}. Tap one above the box to see it on the page, then "
                                 'Keep this one, or More for other takes.')

    def join(self, seconds: float = 1800) -> None:
        deadline = time.monotonic() + seconds
        for t in list(self.threads):
            t.join(max(0.0, deadline - time.monotonic()))

    def more(self, count: int | None = None, wait: bool = False) -> list[str]:
        """A few more takes on the same ask."""
        if not self.ask:
            self.chat.add('lab', 'No variations yet: ask how something could look better first.')
            return []
        return self.make(self.ask, count, wait)

    # --- show, keep
    def show(self, name: str) -> bool:
        """Serve this variation's page (or the original): the lab sees its files change and reloads the frame."""
        if name != ORIGINAL:
            v = self.find(name)
            if v is None or v['state'] != 'ready':
                return False
            self.chat.point(Path(v['worktree']))
        elif self.chat.worktree is not None:
            self.chat.point(Path(self.chat.worktree))
        with self.lock:
            self.showing = name
        return True

    def keep(self, name: str) -> dict:
        """This variation's edits become the chat's change; all variations are then dropped. Original drops them."""
        chat = self.chat
        if self.state()['busy']:
            said = 'The variations are still being made: keep one once they are all ready.'
            chat.add('lab', said)
            return {'ok': False, 'said': said}
        if name != ORIGINAL:
            v = self.find(name)
            if v is None or v['state'] != 'ready':
                return {'ok': False, 'said': f'No ready variation {name}.'}
            try:
                snap = self.snapshot(Path(v['worktree']), self.base)
                diff = subprocess.run(['git', 'diff', '--binary', self.base, snap, '--', *chat.paths()],
                                      cwd=v['worktree'], check=True, capture_output=True).stdout
                if diff:
                    subprocess.run(['git', 'apply', '--whitespace=nowarn'], input=diff, cwd=chat.worktree,
                                   check=True, capture_output=True)
            except subprocess.CalledProcessError as e:
                err = (e.stderr or b'').decode('utf-8', 'replace').strip() if isinstance(e.stderr, bytes) else e.stderr
                said = (f'Variation {name} could not be kept: the page changed since the variations were made, so '
                        f'its edits no longer fit ({err or e}). Ask for new variations.')
                chat.add('lab', said)
                return {'ok': False, 'said': said}
        self.drop()
        said = (f"Kept variation {name}: its edits are the chat's change now. Keep it saves them." if name != ORIGINAL
                else 'Kept the original: the variations are dropped.')
        chat.add('lab', said)
        return {'ok': True, 'said': said, 'files': chat.changed() if name != ORIGINAL else []}

    def drop(self) -> None:
        """Show the chat's own page again and remove every variation's worktree."""
        self.join(5)
        if self.chat.worktree is not None:
            self.chat.point(Path(self.chat.worktree))
        with self.lock:
            items, self.items, self.showing, self.base, self.ask = self.items, [], ORIGINAL, '', ''
            self.threads = []
        for v in items:
            lab_chat.git('worktree', 'remove', '--force', str(v['worktree']), cwd=self.chat.root, check=False)


def variations_html(name: str = 'project', token: str = server.TOKEN, style=None) -> str:
    """The chat page with the variations' toggles in it."""
    page = lab_chat.chat_html(name, token, style)
    return page.replace('</body>', '<script>' + VARIATIONS_JS.read_text(encoding='utf-8') + '</script></body>', 1)


# `python3 -m lab.view shot|record|screen` with no page address before what it does
BARE_VIEW = re.compile(r'(python3? -m lab\.view\s+)(?=(?:shot|record|screen)\b)')
# an absolute path the page loads a file by: src="/app.js", href='/style.css', url(/dot.png), @import "/x.css",
# import x from '/x.js', import('/x.js') (not //host/..., and not the lab's own /lab/... routes)
ABSOLUTE = re.compile(r'''(\b(?:src|href|poster|action)\s*=\s*["']?|\burl\(\s*["']?|@import\s+["']'''
                      r'''|\bfrom\s*["']|\bimport\s*\(?\s*["'])/(?!/|lab/)''', re.I)
SRCSET = re.compile(r'''(\bsrcset\s*=\s*)(["'])(.*?)\2''', re.I | re.S)
# the kinds of file whose absolute paths a variation's view puts under its own address
REWRITTEN = ('text/html', 'text/css', 'application/javascript', 'text/javascript')


def under_variation(body: bytes, name: str) -> bytes:
    """A variation's HTML, CSS or script with its absolute paths put under the variation's own address, so
    /style.css is the variation's style.css, not the original's (which the person's frame keeps showing)."""
    prefix = f"/lab/chat/variation/{quote(name, safe='')}/"
    text = ABSOLUTE.sub(lambda m: m.group(1) + prefix, body.decode('utf-8', 'surrogateescape'))
    text = SRCSET.sub(lambda m: m.group(1) + m.group(2) + re.sub(r'(^|,\s*)/(?!/|lab/)', r'\g<1>' + prefix,
                                                                  m.group(3)) + m.group(2), text)
    return text.encode('utf-8', 'surrogateescape')


def page_file(base: Path | None, rel: str) -> Path | None:
    """The file at this path under a page folder (a folder is its index.html), never one outside it."""
    if base is None:
        return None
    base = base.resolve()
    try:
        file = (base / rel).resolve()
        if file.is_dir():
            file = file / 'index.html'
        if file != base and base not in file.parents:
            return None
        return file if file.is_file() else None
    except (OSError, ValueError):
        return None


class VariationsAdapter(lab_chat.ChatAdapter):
    """The chat's adapter with the variations' routes (/lab/chat/variations..., /lab/chat/variation/<name>/...)."""

    def __init__(self, inner: Adapter, chat: lab_chat.Chat, variations: Variations, token: str = server.TOKEN):
        super().__init__(inner, chat, token)
        self.variations = variations

    def answer(self, request: Request) -> Answer | None:
        method, path, vs = request.method.upper(), request.path, self.variations
        if method == 'GET' and path == '/lab/chat':
            return Answer.of_text(variations_html(self.name, self.token, chat_style.style_file(self.inner)),
                                  type='text/html; charset=utf-8')
        if method == 'GET' and path == '/lab/chat/variations':
            return Answer.of_json(vs.state())
        if method == 'GET' and path.startswith('/lab/chat/variation/'):
            # a variation's page beside the frame (Compare): its files, and the page's own requests to the adapter
            name, _, rel = path[len('/lab/chat/variation/'):].partition('/')
            file = page_file(vs.page_dir(name), rel)
            if file is not None:
                kind = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
                if kind.startswith('text/') or kind in ('application/javascript', 'application/json'):
                    kind += '; charset=utf-8'
                body = file.read_bytes()
                if name != ORIGINAL and kind.split(';')[0] in REWRITTEN:
                    body = under_variation(body, name)
                return Answer(200, kind, body)
            return self.variation_adapter(name).answer(Request(method, '/' + rel, request.query, request.body))
        if method == 'POST' and (path == '/lab/chat/say' or path.startswith('/lab/chat/variations/')):
            try:
                body = request.json() or {}
            except ValueError:
                return Answer.of_json({'error': 'not JSON'}, 400)
            if not isinstance(body, dict):
                return Answer.of_json({'error': 'not a JSON object'}, 400)
            if path == '/lab/chat/say':
                said = str(body.get('text', ''))
                if wants_variations(said):
                    pics, files = body.get('pictures'), body.get('files')
                    line = self.chat.person_line(said, pics if isinstance(pics, list) else [],
                                                 files if isinstance(files, list) else [])
                    with self.chat.lock:
                        self.chat.lines.append(line)
                    if self.chat.busy or vs.state()['busy']:
                        self.chat.add('lab', 'The agent is still at work: ask for variations again once it is done.')
                        return Answer.of_json({'ok': False, 'variations': True})
                    with self.chat.lock:  # what is attached goes to the variations' agents, as with a plain ask
                        self.chat.taps.extend(self.chat.attached(line))
                    threading.Thread(target=self._make, args=(said,), daemon=True).start()
                    return Answer.of_json({'ok': True, 'variations': True})
                if vs.showing != ORIGINAL:  # a plain ask works on the chat's own page: show that one again
                    vs.show(ORIGINAL)
                return super().answer(request)
            if path == '/lab/chat/variations/more':
                threading.Thread(target=vs.more, daemon=True).start()
                return Answer.of_json({'ok': True})
            if path == '/lab/chat/variations/show':
                return Answer.of_json({'ok': vs.show(str(body.get('name', ORIGINAL)))})
            if path == '/lab/chat/variations/keep':
                return Answer.of_json(vs.keep(str(body.get('name', ORIGINAL))))
            return Answer.of_json({'error': 'no such lab route'}, 404)
        return super().answer(request)

    def variation_adapter(self, name: str) -> Adapter:
        """T37: the adapter as it answers for this variation: a copy pointed at the variation's worktree when the
        adapter has a point() hook (one that joins its page from parts serves no page file the
        lab can find, so it must read the variation's parts itself); else the adapter itself."""
        got = None if name == ORIGINAL else self.variations.find(name)
        if not got or not hasattr(self.inner, 'point'):
            return self.inner
        own = self.variations.copies.get(str(got['worktree']))
        if own is None:
            own = copy.copy(self.inner)
            own.point(Path(got['worktree']))
            self.variations.copies[str(got['worktree'])] = own
        return own

    def _make(self, said: str) -> None:
        try:
            self.variations.make(said)
        except Exception as e:  # shown in the chat, the lab goes on
            self.chat.add('lab', f'The variations did not start: {e}')


def serve(adapter: Adapter, port: int = 0, bind: str = '127.0.0.1', token: str = server.TOKEN,
          chat: lab_chat.Chat | None = None, count: int = COUNT):
    """Start the lab chat with variations for this adapter; returns (server, chat, variations).

    It is lab.chat.serve(..., vary=True), so the chat has everything that serve gives it too: the agent's view of the
    person's screen (lab/view.py), and the lab's address and token."""
    srv, chat = lab_chat.serve(adapter, port, bind, token, chat, vary=True)
    chat.variations.count = count
    return srv, chat, chat.variations


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--adapter', type=Path, required=True, help="the project's adapter.py, or the folder holding it")
    ap.add_argument('--port', type=int, default=8791)
    ap.add_argument('--bind', default='127.0.0.1')
    ap.add_argument('--token', default=server.TOKEN)
    ap.add_argument('--agent', default=shlex.join(lab_chat.AGENT), help='the agent command; the prompt goes last')
    a = ap.parse_args(argv)
    adapter = load(a.adapter)
    srv, _, _ = serve(adapter, a.port, a.bind, a.token, lab_chat.Chat(adapter, agent=shlex.split(a.agent)))
    print(f'lab chat: http://{a.bind}:{srv.server_address[1]}/lab/chat?t={quote(a.token, safe="")}', flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
