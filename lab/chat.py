#!/usr/bin/env python3
"""The lab chat: the lab with a chat pane beside the page.

    python3 -m lab.chat --adapter examples/hello [--port N] [--bind ADDR] [--token T] [--agent CMD]
    open the printed /lab/chat URL

- Variations are on (lab/variations.py): an ask like "how could we make the heading look better" makes three
  variations, shown as toggles above the box.

- The chat is a dark sidebar whose colours and fonts are the project's own tokens (lab/chat_style.py), opened and closed by the Chat button in the lab's bar; closed at first on a narrow window. Its mic puts spoken words
  in the box, as the run page's does.
- Tap: switch on "tap", tap an element on the page, and the chat says it in plain words (`Tapped: "Send" on the Phone
  layout of Needs you`); the agent gets where it is too (a selector path, its text, its box) and the page width.
- Pick: switch on "Pick", point at the page (the element under the pointer is outlined with its size) and click; the
  element goes in the chat as a chip ("the Needs you card"), and the agent gets its selector, styles and a crop
  screenshot (lab/inspect_pick.py).
- Say: what you write (with the tapped elements) goes to an agent (`claude -p`) working in a lab worktree of the
  project (a git worktree on a lab/* branch); the lab then shows that worktree's page, which reloads once at the end
  of the agent's turn, not at each edit.
- Changes: a tab beside Chat lists what each message changed, file by file; a reply that changed files links to it.
- View: the chat page tells the lab what the person's frame shows (lab/view.js), and the prompt gives the agent that
  screen and `python3 -m lab.view` to see it in its own headless browser: screenshots, and recordings of a tap.
- Keep it: commits the change on the lab branch and saves it as a patch. Filing a task that applies it is the
  adapter's (its `file_task`); with none, the chat says where the patch is.

What the chat asks of the adapter, each one optional (the default is in brackets):
- `chat_root()`: the project's git checkout [the checkout holding page_dir];
- `chat_dir(root)`: where lab worktrees and patches go [~/.cache/agent-lab/<project>-<hash>];
- `point(worktree)`: show the page from that checkout [page_dir moved to the same place in it];
- `chat_paths()`: the paths the agent may change, relative to the checkout [page_dir's];
- `chat_brief()`: the prompt's first sentence: what the agent edits and what to read first [names chat_paths()];
- `file_task(title, patch, files, branch)`: file a task that applies the patch; returns (ok, what it said) [none];
- `chat_style()`: the CSS file whose `:root` tokens the sidebar takes (lab/chat_style.py) [a stand-in set].
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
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
if str(ROOT) not in sys.path:  # so `python3 lab/chat.py` finds the lab package too
    sys.path.insert(0, str(ROOT))

from lab import chat_style, inspect_pick, server  # noqa: E402
from lab import view  # noqa: E402
from lab.adapter import Adapter, Answer, Request, load  # noqa: E402

# the agent; the prompt goes last. `claude -p` cannot ask for a command's approval, so the lab's own tools (the view's
# screenshots, the sleep) and Read (to look at the screenshots) are allowed up front; each flag holds one rule with
# `=`, as --allowedTools alone would take the prompt for a rule too.
AGENT = ['claude', '-p', '--permission-mode', 'acceptEdits', '--allowedTools=Bash(python3 -m lab.view:*)',
         '--allowedTools=Bash(python3 -m lab.sleep:*)', '--allowedTools=Read']


def agent_env() -> dict:
    """The agent's environment: PYTHONPATH has the lab, so `python3 -m lab.view` runs from the lab worktree as is."""
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join([str(ROOT)] + [p for p in env.get('PYTHONPATH', '').split(os.pathsep) if p])
    return env


CHAT_HTML = Path(__file__).resolve().parent / 'chat.html'
SLEEP = Path(__file__).resolve().parent / 'sleep.py'  # F4's sleep tool; the prompt names it once it is here
# `python3 -m lab.view shot|record|screen` with no page address before what it does (the person's ask may write so)
BARE_VIEW = re.compile(r'(python3? -m lab\.view\s+)(?=(?:shot|record|screen)\b)')


def fill_view(text: str, url: str) -> str:
    """Every lab.view command in the text that names no page address gets this one."""
    return BARE_VIEW.sub(lambda m: m.group(1) + url + ' ', text) if url else text


def tap_line(t: dict) -> str:
    """One chat line for a tapped element: where it is and the width."""
    text = ' '.join(str(t.get('text', '')).split())[:80]
    r = t.get('rect') or {}
    box = f"{r.get('x', 0)},{r.get('y', 0)} {r.get('w', 0)}x{r.get('h', 0)}"
    return (f"Tapped {t.get('path', '?')}" + (f' "{text}"' if text else '') +
            f" at {box}, page width {t.get('width', '?')}px")


def layout_name(t: dict) -> str:
    """The lab width the tap was made at, as the person calls it: Phone, Tablet, Wide."""
    k = str(t.get('layout') or '')
    if k not in server.WIDTHS:  # not said: the width nearest the frame's
        try:
            w = float(t.get('width'))
        except (TypeError, ValueError):
            return ''
        k = min(server.WIDTHS, key=lambda n: abs(server.WIDTHS[n] - w))
    return k.capitalize()


def plain_tap(t: dict) -> str:
    """The tap in the person's words: what they tapped, on which layout, of which part of the page."""
    label = ' '.join(str(t.get('label') or '').split())[:80]
    part = ' '.join(str(t.get('part') or '').split())[:80]
    layout = layout_name(t)
    where = (f'{layout} layout' if layout else 'the page') + (f' of {part}' if part else '')
    if label and label != part:
        return f'Tapped: "{label}" on the {where}' if layout else f'Tapped: "{label}" on {where}'
    return f'Tapped: {where}'


def git(*args, cwd: Path, check: bool = True) -> str:
    return subprocess.run(['git', *args], cwd=cwd, check=check, capture_output=True, text=True).stdout


_SHOWN = re.compile(r'<(button|a|h[1-6]|label|p|li|option|summary|th|td|span|div|section)\b[^>]*>\s*([^<>]{1,40}?)\s*<', re.I)
_WHAT = {'a': 'link', 'h1': 'heading', 'h2': 'heading', 'h3': 'heading', 'h4': 'heading', 'h5': 'heading', 'h6': 'heading',
         'p': 'text', 'li': 'list item', 'option': 'choice', 'summary': 'heading', 'th': 'cell', 'td': 'cell',
         'span': 'text', 'div': 'text', 'section': 'part'}


def change_summary(kind: str, diff: str) -> str:
    """F33: one plain line of what a change does on the page, read from its diff (e.g. 'Removed the Tap button')."""
    if kind == 'new':
        return 'Added a new file'
    if kind == 'removed':
        return 'Removed this file'
    gone, came = {}, {}
    minus = plus = 0
    styled = False
    for ln in diff.splitlines():
        if ln.startswith(('---', '+++')) or not ln[:1] in '+-':
            continue
        plus += ln[0] == '+'
        minus += ln[0] == '-'
        if re.search(r'[{;]\s*$|^\s*[-+]?\s*[\w-]+\s*:\s*[^:]+;', ln[1:]) and '<' not in ln:
            styled = True
        for tag, text in _SHOWN.findall(ln[1:]):
            (came if ln[0] == '+' else gone)[text.strip()] = _WHAT.get(tag.lower(), tag.lower())
    said = []
    lost, new = [t for t in gone if t not in came], [t for t in came if t not in gone]
    if len(lost) == 1 and len(new) == 1 and gone[lost[0]] == came[new[0]]:
        said.append(f'Changed the {lost[0]} {gone[lost[0]]} to {new[0]}')
        lost = new = []
    for text in lost[:2]:
        said.append(f'Removed the {text} {gone[text]}')
    for text in new[:2]:
        said.append(f'Added the {text} {came[text]}')
    if not said and styled:
        said.append('Changed the look')
    if not said:
        n = max(plus, minus)
        said.append(f'Changed {n} line{"s" if n != 1 else ""}' if n else 'Changed the file')
    return '; '.join(said[:3])


def project_root(adapter: Adapter) -> Path:
    """The project's git checkout: the adapter's chat_root(), else the checkout holding its page_dir."""
    if hasattr(adapter, 'chat_root'):
        return Path(adapter.chat_root()).resolve()
    return Path(git('rev-parse', '--show-toplevel', cwd=Path(adapter.page_dir)).strip()).resolve()


class Chat:
    """The chat's lines, its lab worktree, the agent, and Keep it, for one project's adapter."""

    def __init__(self, adapter: Adapter, worktree: Path | None = None, agent=None, root: Path | None = None):
        self.adapter = adapter
        self.root = Path(root).resolve() if root else project_root(adapter)
        self.page_rel = Path(adapter.page_dir).resolve().relative_to(self.root)  # before point() moves it
        self.lines: list[dict] = []
        self.taps: list[str] = []
        self.lock = threading.Lock()
        self.busy = False
        self.editing = False  # an agent's turn is running: the frame does not reload until it ends
        self.turns: list[dict] = []  # what each turn changed: {id, asked, at, files}, for the Changes tab
        self.waiting: list[str] = []
        self.queued: list[dict] = []  # the person's lines not yet given to the agent
        self.agent = list(agent) if agent is not None else AGENT
        self.worktree = Path(worktree) if worktree else None
        self.branch = ''
        self.url = ''  # the lab's /lab URL with its token, set by serve()
        self.base = ''  # the lab's bare address (http://host:port), set by serve(): lab/sleep.py wants this
        self.token = server.TOKEN  # the lab's token, set by serve()
        self.terminals = Terminals()  # F27c: the session in a ttyd terminal
        # B22: the Say turns are one claude session of a known id, which the terminal resumes (`--continue` lists no
        # `claude -p` sessions); empty until the first turn ran
        self.session = ''
        if self.worktree is not None:
            self.branch = git('rev-parse', '--abbrev-ref', 'HEAD', cwd=self.worktree, check=False).strip()
            self.point(self.worktree)

    def place(self) -> Path:
        """Where lab worktrees and patches go."""
        if hasattr(self.adapter, 'chat_dir'):
            return Path(self.adapter.chat_dir(self.root))
        # outside the project, so it shows no untracked folder; and not under .git, where agents refuse to edit
        cache = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
        tag = hashlib.sha256(str(self.root).encode()).hexdigest()[:8]
        return cache / 'agent-lab' / f'{self.root.name}-{tag}'

    def paths(self) -> list[str]:
        if hasattr(self.adapter, 'chat_paths'):
            return list(self.adapter.chat_paths())
        return [self.page_rel.as_posix()]

    def point(self, wt: Path) -> None:
        """Show the page from this checkout (a lab worktree): the lab watches its files and reloads."""
        if hasattr(self.adapter, 'point'):
            self.adapter.point(wt)
        else:
            self.adapter.page_dir = Path(wt) / self.page_rel

    def add(self, who: str, text: str, **more) -> None:
        with self.lock:
            self.lines.append({'who': who, 'text': text, 'at': int(time.time()), **more})

    def tap(self, t: dict) -> str:
        """A tap: the person sees it in plain words; the selector detail goes only to the agent's prompt."""
        detail, line = tap_line(t), plain_tap(t)
        with self.lock:
            self.taps.append(f'{detail} ({line[len("Tapped: "):]})')
        self.add('tap', line)
        return line

    def make_worktree(self) -> Path:
        """A git worktree on a new lab/* branch, made once, from the project checkout's HEAD."""
        if self.worktree is None:
            self.branch = 'lab/' + time.strftime('%Y%m%d-%H%M%S')
            at = self.place() / self.branch.replace('/', '-')
            at.parent.mkdir(parents=True, exist_ok=True)
            git('worktree', 'add', '-b', self.branch, str(at), cwd=self.root)
            self.worktree = at
            self.point(at)
        return self.worktree

    def prompt(self, said: str, taps: list[str] | None = None) -> str:
        where = '\n'.join(self.taps if taps is None else taps) or '(nothing tapped)'
        if hasattr(self.adapter, 'chat_brief'):
            brief = self.adapter.chat_brief()
        else:
            brief = ('You edit the page in this checkout: only files under ' +
                     ', '.join(p + '/' for p in self.paths()) + '.')
        sleep = ''
        if self.base and SLEEP.is_file():  # the page can be put to sleep (lab/sleep.py) to try going to the background
            lab = f'{self.base} --token {shlex.quote(self.token)}'
            sleep = (f'\nTo see how the page behaves after time in the background, put it to sleep: '
                     f'`python3 -m lab.sleep {lab} --seconds 300 --kind lock|tab [--real S]` (from this folder, as is), '
                     f'then wake it with `python3 -m lab.sleep {lab} --wake`.')
        if self.url and getattr(self, 'view', None) is not None:  # the person's screen, and lab/view.py to see it
            sleep += view.prompt_part(self.url, self.view.screen.get(), ROOT)
        said = fill_view(said, self.url)
        return (f'{brief} The person looked at these elements:\n{where}\n\nThey ask: {said}\n'
                f'Make the change, then say in one or two lines what you changed.{sleep}')

    def save_pictures(self, pictures) -> list[str]:
        """Pictures pasted or dropped into the message box (data: URLs), saved under place()/pictures; their paths."""
        out = []
        for i, d in enumerate(list(pictures or [])[:8]):
            m = re.match(r'data:image/(png|jpeg|gif|webp);base64,(.+)$', str(d.get('data', '') if isinstance(d, dict) else d), re.S)
            if not m:
                continue
            try:
                raw = base64.b64decode(m.group(2), validate=True)
            except ValueError:
                continue
            if len(raw) > 10_000_000:
                continue
            at = self.place() / 'pictures'
            at.mkdir(parents=True, exist_ok=True)
            f = at / f'{time.strftime("%Y%m%d-%H%M%S")}-{i}-{hashlib.sha256(raw).hexdigest()[:8]}.{m.group(1).replace("jpeg", "jpg")}'
            f.write_bytes(raw)
            out.append(str(f))
        return out

    def session_args(self) -> list[str]:
        """B22: a claude agent's flags for this turn: the first starts session `self.session`, later ones resume it."""
        if not self.agent or Path(self.agent[0]).name != 'claude':
            return []
        if self.session:
            return ['--resume', self.session]
        import uuid
        self.session = str(uuid.uuid4())
        return ['--session-id', self.session]

    def terminal_command(self) -> list[str]:
        """B22: the terminal's command: resume the Say turns' session by id, or before any Say, TERMINAL."""
        if not self.session:
            return TERMINAL
        return ['claude', '--resume', self.session, '--permission-mode', 'acceptEdits']

    def say(self, said: str, wait: bool = False, pictures=None) -> None:
        # F31: as a run page chat: the pictures are shown in the message (served from
        # /lab/chat/picture/<name>), and a message sent while the agent works is marked queued until its turn starts
        files = self.save_pictures(pictures)
        line = {'who': 'person', 'text': said, 'at': int(time.time())}
        if files:
            line['pictures'] = [Path(f).name for f in files]
        with self.lock:
            self.taps.extend(f'A picture the person attached (read it): {f}' for f in files)
            if files and not said.strip():
                said = '(see the attached pictures)'
            self.lines.append(line)
            self.waiting.append(said)
            self.queued.append(line)
            if self.busy:
                line['queued'] = True
                return
            self.busy = True

        def go() -> None:
            turned = False
            while True:
                with self.lock:  # every message and tap so far goes in this turn; later ones in the next
                    asks, taps = self.waiting[:], self.taps[:]
                    self.waiting.clear()
                    del self.taps[:len(taps)]
                    for ln in self.queued:  # their turn starts: no longer queued
                        ln.pop('queued', None)
                    self.queued.clear()
                    if not asks:
                        self.busy = False
                        return
                if turned:  # a queued message comes next: let the frame show the last turn's edits first
                    time.sleep(3 * server.LOOK)
                turned = self.editing = True
                before = ''
                try:
                    wt = self.make_worktree()
                    before = self.tree()
                    first = not self.session
                    r = subprocess.run(self.agent + self.session_args() + [self.prompt('\n'.join(asks), taps)], cwd=wt, env=agent_env(),
                                       capture_output=True, text=True, timeout=1800)
                    out = (r.stdout or '').strip()
                    if r.returncode and first:  # no session was made: the next turn starts one again
                        self.session = ''
                    if r.returncode and (r.stderr or '').strip():  # a failed turn says why, beside what it said
                        out = (out + '\n\n' if out else '') + r.stderr.strip()[-2000:]
                    self.add('agent', out or '(no answer)', **self.turn_changes(before, asks))
                except Exception as e:  # shown in the chat, the lab goes on
                    self.add('lab', f'The agent did not run: {e}', **self.turn_changes(before, asks))
                finally:
                    self.editing = False

        t = threading.Thread(target=go, name='lab-agent', daemon=True)
        t.start()
        if wait:
            t.join()

    def tree(self) -> str:
        """The git tree of the page files as they are in the lab worktree now, taken through an index of its own; ''
        when git cannot say."""
        index = self.place() / f'.turn-{os.getpid()}-{threading.get_ident()}'
        env = dict(os.environ, GIT_INDEX_FILE=str(index))

        def g(*args) -> str:
            return subprocess.run(['git', *args], cwd=self.worktree, env=env, check=True, capture_output=True,
                                  text=True).stdout.strip()
        try:
            index.parent.mkdir(parents=True, exist_ok=True)
            g('read-tree', 'HEAD')
            g('add', '-A', '--', *self.paths())
            return g('write-tree')
        except (OSError, subprocess.SubprocessError):
            return ''
        finally:
            index.unlink(missing_ok=True)

    def turn_changes(self, before: str, asks: list[str]) -> dict:
        """Keep what this turn changed since the tree `before`, under the messages it answers; returns what its chat
        line says of it ({turn, changed}), or {} when it changed nothing."""
        after = self.tree() if before else ''
        files = self.described(before, after) if after and after != before else []
        if not files:
            return {}
        with self.lock:
            n = len(self.turns) + 1
            self.turns.append({'id': n, 'asked': '\n'.join(asks), 'at': int(time.time()), 'files': files})
        return {'turn': n, 'changed': len(files)}

    def changed(self) -> list[str]:
        """The files the lab changed, staged, one path each (new folders and renames as their files)."""
        if self.worktree is None:
            return []
        subprocess.run(['git', 'add', '-A', '--', *self.paths()], cwd=self.worktree, capture_output=True)
        out = git('diff', '--cached', '--name-only', '--no-renames', cwd=self.worktree, check=False)
        return [ln.strip() for ln in out.splitlines() if ln.strip()]

    def items(self) -> list[dict]:
        """F27d: the change list: each file the chat's changes made, changed or removed in the lab worktree, in plain words."""
        return self.described('--cached') if self.changed() else []

    def described(self, *which: str) -> list[dict]:
        """Each file of `git diff <which>`, in plain words, with its diff."""
        out = git('diff', *which, '--name-status', '--no-renames', cwd=self.worktree, check=False)
        got = []
        for ln in out.splitlines():
            st, _, path = ln.partition('\t')
            if not path:
                continue
            kind = {'A': 'new', 'D': 'removed'}.get(st[:1], 'changed')
            word = {'new': 'New file', 'removed': 'Removed file', 'changed': 'Changed file'}[kind]
            diff = git('diff', *which, '--no-renames', '--', path, cwd=self.worktree, check=False)
            got.append({'path': path, 'kind': kind, 'name': f'{word}: {Path(path).name} (in {Path(path).parent.as_posix()})',
                        'summary': change_summary(kind, diff), 'file': f'{Path(path).name} (in {Path(path).parent.as_posix()})',
                        'diff': diff[:20000]})
        return got

    def remove(self, path: str = '') -> dict:
        """F27d: Remove: put one item (or, with no path, every item) back as it was in the lab worktree."""
        items = self.items()
        chosen = [i for i in items if not path or i['path'] == path]
        if not chosen:
            return {'ok': False, 'removed': []}
        for i in chosen:
            git('reset', '-q', '--', i['path'], cwd=self.worktree, check=False)
            if i['kind'] == 'new':
                (self.worktree / i['path']).unlink(missing_ok=True)
            else:
                git('checkout', 'HEAD', '--', i['path'], cwd=self.worktree, check=False)
        names = [i['path'] for i in chosen]
        self.add('lab', 'Removed: ' + ', '.join(names))
        return {'ok': True, 'removed': names}

    def keep(self, title: str = '', only: list[str] | None = None) -> dict:
        """Keep it: commit the lab change on the lab branch, save its patch, and have the adapter file a task.
        With `only` (F27d's Keep on one item), just those files; the rest stay in the worktree, uncommitted."""
        files = self.changed()
        if only is not None:
            rest = [f for f in files if f not in only]
            if rest:
                git('reset', '-q', '--', *rest, cwd=self.worktree, check=False)
            files = [f for f in files if f in only]
        if not files:
            self.add('lab', 'Nothing to keep: the page files are unchanged.')
            return {'ok': False, 'files': []}
        wt = self.worktree
        with self.lock:
            said = [ln['text'] for ln in self.lines if ln['who'] == 'person']
        title = title or (said[-1] if said else 'a page change made in the lab')
        try:
            git('commit', '-q', '-m', f'lab: {title}', cwd=wt)
            patch = git('format-patch', '-1', '--stdout', cwd=wt)
        except subprocess.CalledProcessError as e:
            self.add('lab', f'Keeping it failed: {(e.stderr or e.stdout or str(e)).strip()}')
            return {'ok': False, 'files': files}
        out = self.place() / f"keep-{time.strftime('%Y%m%d-%H%M%S')}.patch"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(patch, encoding='utf-8')
        branch = self.branch or 'lab'
        got = {'ok': True, 'files': files, 'patch': str(out), 'said': '', 'filed': False}
        if hasattr(self.adapter, 'file_task'):
            try:
                ok, said_back = self.adapter.file_task(title, out, files, branch)
            except Exception as e:  # shown in the chat; the commit and patch are kept
                ok, said_back = False, f'{type(e).__name__}: {e}'
            got.update(said=said_back, filed=bool(ok))  # ok: kept (committed, patch saved); filed: the task too
            self.add('lab', f'Kept: {said_back}' if ok else f'Committed on {branch} and saved {out}, '
                                                             f'but filing the task failed: {said_back}')
        else:
            got['said'] = f'committed on {branch}, patch saved at {out}'
            self.add('lab', f'Kept: {got["said"]}')
        return got


# the chat's own session, resumed in a terminal; B21: before any Say there is none to continue, so start a new one
TERMINAL = ['sh', '-c', 'claude --continue --permission-mode acceptEdits || exec claude --permission-mode acceptEdits']


class Terminals:
    """F27c: the chat's sessions in a ttyd terminal, as a run's chats do: one ttyd
    per session, on 127.0.0.1 and a free port of its own, started the first time it is opened and reused after. A
    session here is a chat's lab worktree: `claude --continue` there resumes the turns the chat ran in it."""

    def __init__(self, ttyd: str = 'ttyd', command=None):
        self.ttyd, self.command = ttyd, list(command) if command is not None else TERMINAL
        self.fixed = command is not None  # a command given here wins over the one open() is given
        self.procs: dict[str, tuple[subprocess.Popen, int]] = {}
        self.lock = threading.Lock()

    def open(self, name: str, cwd: Path, command=None) -> dict:
        """{'ok': True, 'port'} of session `name`'s ttyd, started in `cwd` when it is not up; or {'ok': False, 'out'}."""
        import shutil
        import socket
        import tempfile
        cmd = list(command) if command is not None and not self.fixed else self.command
        with self.lock:
            p = self.procs.get(name)
            if p and p[0].poll() is None:
                return {'ok': True, 'port': p[1]}
            exe = shutil.which(self.ttyd)
            if not exe:
                return {'ok': False, 'out': 'The terminal needs ttyd, which this machine lacks: install its ttyd package.'}
            with socket.create_server(('127.0.0.1', 0)) as s:
                port = s.getsockname()[1]
            err = tempfile.TemporaryFile()
            try:
                proc = subprocess.Popen([exe, '-W', '-p', str(port), '-i', '127.0.0.1', *cmd], cwd=cwd,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                        env=agent_env(), start_new_session=True)
            except OSError as e:
                err.close()
                return {'ok': False, 'out': f'ttyd did not start: {e}'}
            end = time.monotonic() + 5
            while True:  # one that cannot start ends at once: say so, not a dead frame
                if proc.poll() is not None:
                    err.seek(0)
                    said = err.read().decode(errors='replace').strip()[-300:]
                    err.close()
                    return {'ok': False, 'out': f'ttyd ended at once: {said}'}
                try:
                    socket.create_connection(('127.0.0.1', port), timeout=0.5).close()
                    break
                except OSError:
                    if time.monotonic() > end:
                        break
                    time.sleep(0.05)
            err.close()
            self.procs[name] = (proc, port)
            return {'ok': True, 'port': port}

    def close(self) -> None:
        for proc, _ in list(self.procs.values()):
            if proc.poll() is None:
                proc.terminate()


def chat_html(name: str = 'project', token: str = server.TOKEN, style=None) -> str:
    """The lab frame with the chat pane beside it."""
    page = server.frame_html(name, token)
    page = page.replace('<body><nav>', '<body><div id="lab"><nav>', 1)
    page = page.replace('</main><script>', '</main></div><script>', 1)
    side = CHAT_HTML.read_text(encoding='utf-8').replace('/*CHAT_TOKENS*/', chat_style.tokens(style), 1)
    side += '<script>' + inspect_pick.script() + '</script>'  # the Pick button (lab/inspect_pick.py)
    return page.replace('</body>', side + '</body>', 1)


class ChatAdapter(Adapter):
    """The project's adapter with the chat's own routes (/lab/chat...) in front of it; the rest goes to it."""

    def __init__(self, inner: Adapter, chat: Chat, token: str = server.TOKEN):
        self.inner = inner
        self.chat = chat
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
        """The agent is mid-edit: the frame waits for the end of its turn."""
        return self.chat.editing

    def answer(self, request: Request) -> Answer | None:
        method, path, chat = request.method.upper(), request.path, self.chat
        if method == 'GET' and path == '/lab/chat':
            return Answer.of_text(chat_html(self.name, self.token, chat_style.style_file(self.inner)), type='text/html; charset=utf-8')
        if method == 'GET' and path == '/lab/chat/lines':
            with chat.lock:
                return Answer.of_json(list(chat.lines))
        if method == 'GET' and path.startswith('/lab/chat/picture/'):
            name = path.rsplit('/', 1)[1]
            f = chat.place() / 'pictures' / name
            kind = {'png': 'png', 'jpg': 'jpeg', 'gif': 'gif', 'webp': 'webp'}.get(name.rsplit('.', 1)[-1])
            if not re.fullmatch(r'[\w.-]+', name) or not kind or not f.is_file():
                return Answer.of_json({'error': 'no such picture'}, 404)
            return Answer(200, f'image/{kind}', f.read_bytes())
        if path.startswith('/lab/chat/'):
            if method != 'POST':
                return Answer.of_json({'error': 'POST only'}, 405)
            try:
                body = request.json() or {}
            except ValueError:
                return Answer.of_json({'error': 'not JSON'}, 400)
            if not isinstance(body, dict):
                return Answer.of_json({'error': 'not a JSON object'}, 400)
            if path == '/lab/chat/tap':
                return Answer.of_json({'line': chat.tap(body)})
            if path == '/lab/chat/pick':
                return Answer.of_json(inspect_pick.pick(chat, body))
            if path == '/lab/chat/say':
                pics = body.get('pictures') if isinstance(body.get('pictures'), list) else []
                chat.say(str(body.get('text', '')), pictures=pics)
                return Answer.of_json({'ok': True})
            if path == '/lab/chat/terminal':
                wt = chat.make_worktree()
                got = chat.terminals.open(wt.name, wt, chat.terminal_command())
                if got['ok']:
                    got['url'] = f'http://127.0.0.1:{got["port"]}/'
                return Answer.of_json(got)
            if path == '/lab/chat/keep':
                only = body.get('only')
                only = [str(p) for p in only] if isinstance(only, list) else None
                return Answer.of_json(chat.keep(str(body.get('title', '')), only))
            if path == '/lab/chat/items':
                return Answer.of_json(chat.items())
            if path == '/lab/chat/turns':
                with chat.lock:
                    return Answer.of_json(list(chat.turns))
            if path == '/lab/chat/remove':
                return Answer.of_json(chat.remove(str(body.get('path', ''))))
            return Answer.of_json({'error': 'no such lab route'}, 404)
        return self.inner.answer(request)


def serve(adapter: Adapter, port: int = 0, bind: str = '127.0.0.1', token: str = server.TOKEN,
          chat: Chat | None = None, vary: bool = False):
    """Start the lab with its chat for this adapter; returns (server, chat).

    With `vary`, the chat has lab/variations.py's toggles and routes too (asks like "how could we make X look better"
    make a few variations); its Variations are then `chat.variations`."""
    chat = chat or Chat(adapter)
    routes = ChatAdapter(adapter, chat, token)
    if vary:
        from lab import variations as lab_variations  # it imports this module, so only here
        chat.variations = lab_variations.Variations(chat)
        routes = lab_variations.VariationsAdapter(adapter, chat, chat.variations, token)
    chat.view = view.ViewAdapter(routes)  # the agent's view of the person's screen
    srv = server.serve(chat.view, port, bind, token)
    host = '127.0.0.1' if bind in ('', '0.0.0.0') else bind
    chat.base = f'http://{host}:{srv.server_address[1]}'
    chat.token = token
    chat.url = f'{chat.base}/lab?t={quote(token, safe="")}'
    return srv, chat


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--adapter', type=Path, required=True, help="the project's adapter.py, or the folder holding it")
    ap.add_argument('--port', type=int, default=8791)
    ap.add_argument('--bind', default='127.0.0.1')
    ap.add_argument('--token', default=server.TOKEN)
    ap.add_argument('--agent', default=shlex.join(AGENT), help='the agent command; the prompt goes last')
    a = ap.parse_args(argv)
    adapter = load(a.adapter)
    srv, _ = serve(adapter, a.port, a.bind, a.token, Chat(adapter, agent=shlex.split(a.agent)), vary=True)
    print(f'lab chat: http://{a.bind}:{srv.server_address[1]}/lab/chat?t={quote(a.token, safe="")}',
          flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
