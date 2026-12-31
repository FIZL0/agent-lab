#!/usr/bin/env python3
"""The lab chat: the lab with a chat pane beside the page.

    python3 -m lab.chat --adapter examples/hello [--port N] [--bind ADDR] [--token T] [--agent CMD]
    open the printed /lab/chat URL

- Variations are on (lab/variations.py): an ask like "how could we make the heading look better" makes three
  variations, shown as toggles above the box.

- The chat is a dark sidebar whose colours and fonts are the project's own tokens (lab/chat_style.py), opened and closed by the Chat button in the lab's bar; closed at first on a narrow window. Its mic puts spoken words
  in the box, as the run page's does.
- Terminal: with a claude agent and ttyd here, the chat is Claude Code itself in the lab worktree (kept running in tmux
  where there is one); a pick, an attached file and dictation go into its prompt. The Terminal button gives the plain chat.
- At the phone width the mouse is a finger in the frame: a drag scrolls, nothing hovers (lab/chat.html).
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
import secrets
import shlex
import subprocess
import sys
import tempfile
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
# B27: started as a task runner starts its agents, with permissions bypassed (and the bypass dialog skipped), so no tool
# (a web search, an edit) stops on 'Do you want to proceed?'; the lab worktree is the agent's own place.
BYPASS = ['--permission-mode', 'bypassPermissions', '--disallowedTools', 'AskUserQuestion',
          '--settings', '{"skipDangerousModePermissionPrompt": true}']
AGENT = ['claude', '-p', *BYPASS, '--allowedTools=Bash(python3 -m lab.view:*)',
         '--allowedTools=Bash(python3 -m lab.sleep:*)', '--allowedTools=Read']


def agent_env() -> dict:
    """The agent's environment: PYTHONPATH has the lab, so `python3 -m lab.view` runs from the lab worktree as is."""
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join([str(ROOT)] + [p for p in env.get('PYTHONPATH', '').split(os.pathsep) if p])
    return env


TURN = 1800  # s an agent's turn may take
# F49c: a small ask (a few words, no pictures or files) runs on a fast model at low effort, so a one-word text change
# lands in seconds; a bigger ask keeps the agent's default model and effort. Chat.fast turns it off (--no-fast).
FAST = ['--model', 'haiku', '--effort', 'low']
SMALL_WORDS = 25  # at most this many words, on one line, is a small ask
BIG_HINTS = re.compile(r'\b(redesign|refactor|rewrite|layout|all|every|new (page|screen|section|feature)|add a)\b', re.I)


def small_ask(said: str, pictures: bool = False) -> bool:
    """F49c: whether what the person said is a small change (a word, a colour), fine for the fast model."""
    text = said.strip()
    return (bool(text) and not pictures and '\n' not in text and len(text.split()) <= SMALL_WORDS
            and not BIG_HINTS.search(text))
STREAM = ['--output-format', 'stream-json', '--verbose']  # a claude agent's events, one JSON object a line
CONTROL = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f]')  # not for a terminal: the agent's words are text


def step_words(tool: str, given) -> str:
    """A tool the agent uses, in a few plain words: 'Editing chat.html', 'Searching for "x"'."""
    given = given if isinstance(given, dict) else {}
    file = Path(str(given.get('file_path') or given.get('notebook_path') or '')).name
    doing = {'Read': 'Reading', 'Edit': 'Editing', 'MultiEdit': 'Editing', 'NotebookEdit': 'Editing', 'Write': 'Writing'}
    if tool in doing and file:
        return f'{doing[tool]} {file}'
    if tool == 'Bash':
        return str(given.get('description') or '') or 'Running ' + str(given.get('command') or 'a command')[:120]
    if tool in ('Grep', 'Glob'):
        return f'Searching for "{given.get("pattern", "")}"'
    if tool in ('Agent', 'Task'):
        return 'Started a helper: ' + str(given.get('description') or '')
    return f'Using {tool}'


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


# F49b: from the taps' selectors to the source lines that make them, so the agent edits without searching
SOURCE_EXT = {'.html', '.htm', '.css', '.js', '.mjs', '.ts', '.py', '.svg', '.json', '.md'}
TAP_SELECTOR = re.compile(r'^Tapped (.+?)(?: "| at \d)|selector `([^`]+)`')


def tap_selectors(taps: list[str]) -> list[str]:
    """The selectors named in the tap and pick lines, in order, once each."""
    out = []
    for t in taps:
        for line in t.splitlines():
            m = TAP_SELECTOR.search(line)
            sel = m and (m.group(1) or m.group(2) or '').strip()
            if sel and sel != '?' and sel not in out:
                out.append(sel)
    return out


def source_files(dirs: list[Path], limit: int = 200) -> list[Path]:
    """The page's source files under these folders (no hidden ones), sorted."""
    found = []
    for d in dirs:
        if d.is_file():
            found.append(d)
            continue
        if not d.is_dir():
            continue
        for p in sorted(d.rglob('*')):
            if (p.is_file() and p.suffix.lower() in SOURCE_EXT and
                    not any(x.startswith('.') or x == 'node_modules' for x in p.relative_to(d).parts)):
                found.append(p)
                if len(found) >= limit:
                    return found
    return found


def selector_hooks(sel: str) -> list[tuple[str, re.Pattern]]:
    """What to look for in the source for a selector: its last part's id, then classes, then tag; most precise first."""
    last = re.split(r'\s*[> +~]\s*', sel.strip())[-1]
    last = re.sub(r':[\w-]+(\([^)]*\))?', '', last)  # :nth-of-type(2) and the like
    hooks = [(f'#{i}', re.compile(r'id=["\']%s["\']|#%s\b|getElementById\(["\']%s' % ((re.escape(i),) * 3)))
             for i in re.findall(r'#([\w-]+)', last)]
    hooks += [(f'.{c}', re.compile(r'class=["\'][^"\']*\b%s\b|\.%s\b' % ((re.escape(c),) * 2)))
              for c in re.findall(r'\.([\w-]+)', last)]
    if not hooks and (tag := re.match(r'[a-zA-Z][\w-]*', last)):
        hooks.append((tag.group(0), re.compile(r'<%s[\s>]' % re.escape(tag.group(0)))))
    return hooks


def source_lines(sel: str, files: list[Path], base: Path, most: int = 4) -> list[str]:
    """`file:line` places where the selector's element is written or styled, the most precise hook first."""
    for _name, pat in selector_hooks(sel):
        hits = []
        for f in files:
            try:
                text = f.read_text(errors='replace')
            except OSError:
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if pat.search(line):
                    hits.append(f'{f.relative_to(base).as_posix()}:{n}')
                    if len(hits) >= most:
                        return hits
        if hits:
            return hits
    return []


def file_map(files: list[Path], base: Path, most: int = 30) -> str:
    """A short map of the page's files: each with its line count."""
    rows = []
    for f in files[:most]:
        try:
            n = len(f.read_text(errors='replace').splitlines())
        except OSError:
            continue
        rows.append(f'  {f.relative_to(base).as_posix()} ({n} lines)')
    if len(files) > most:
        rows.append(f'  ... and {len(files) - most} more')
    return '\n'.join(rows)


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


def runner_repo(root: Path) -> bool:
    """A repo worked by a task runner: it has a runner.toml (the adapter's own file_task still goes first)."""
    return (Path(root) / 'runner.toml').is_file()


def runner_command() -> list[str]:
    """The runner's command: $AGENT_LAB_RUNNER (split like a shell; the runner's adapter sets its default), else none."""
    return shlex.split(os.environ.get('AGENT_LAB_RUNNER', ''))


def runner_file_task(root: Path, title: str, patch: Path, files: list[str], branch: str) -> tuple[bool, str]:
    """File a runner task that applies the kept patch, so the runner lands it; returns (ok, words naming the task)."""
    text = (f'Land the Lab change the person kept: {title}. Apply the patch {patch} '
            f'(kept on lab branch {branch}, which stays until this lands).')
    if not runner_command():
        return False, 'no runner command: set AGENT_LAB_RUNNER'
    cmd = runner_command() + ['plan', 'add', 'F', text, '--files', ','.join(files)]
    try:
        r = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f'{type(e).__name__}: {e}'
    said = (r.stdout + r.stderr).strip()
    if r.returncode != 0:
        return False, said or f'exit {r.returncode}'
    m = re.search(r'\b[A-Z]\d+[a-z]*\b', r.stdout)
    tid = m.group(0) if m else ''
    return True, (f'filed task {tid} to land it' if tid else f'filed a task to land it ({said})') + \
        f'; committed on {branch}, patch at {patch}'


def record_kept(place: Path, branch: str, patch: Path, files: list[str]) -> None:
    """Note a kept lab branch and patch in kept.json, so no cleanup removes them before the change lands."""
    f = Path(place) / 'kept.json'
    try:
        got = json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        got = []
    got.append({'branch': branch, 'patch': str(patch), 'files': files, 'at': time.strftime('%Y-%m-%d %H:%M:%S')})
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(got, indent=1), encoding='utf-8')


def kept_paths(place: Path) -> tuple[set[str], set[str]]:
    """The kept (branches, patches) under a project's lab place: a cleanup must leave these alone."""
    try:
        got = json.loads((Path(place) / 'kept.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return set(), set()
    return {k.get('branch', '') for k in got} - {''}, {k.get('patch', '') for k in got} - {''}


def project_root(adapter: Adapter) -> Path:
    """The project's git checkout: the adapter's chat_root(), else the checkout holding its page_dir."""
    if hasattr(adapter, 'chat_root'):
        return Path(adapter.chat_root()).resolve()
    return Path(git('rev-parse', '--show-toplevel', cwd=Path(adapter.page_dir)).strip()).resolve()


# F50: a lab chat tries ideas on the page instead of describing a plan and waiting.
LAB_PURPOSE = (' This checkout is a throwaway lab: edits are cheap and reversible. When the person asks how something '
               'would work, or wants to try or concept an idea, build it on the page right away instead of describing a '
               'plan, then say briefly what changed.')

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
        self.fast = True  # F49c: small asks run on a fast model at low effort
        self.size: list[str] = []  # the turn's model flags: FAST for a small ask, none for a bigger one
        self.since = 0.0  # when the turn at work started
        self.steps: list[str] = []  # what its agent did so far, a few words each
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
        brief += LAB_PURPOSE
        sleep = ''
        if self.base and SLEEP.is_file():  # the page can be put to sleep (lab/sleep.py) to try going to the background
            lab = f'{self.base} --token {shlex.quote(self.token)}'
            sleep = (f'\nTo see how the page behaves after time in the background, put it to sleep: '
                     f'`python3 -m lab.sleep {lab} --seconds 300 --kind lock|tab [--real S]` (from this folder, as is), '
                     f'then wake it with `python3 -m lab.sleep {lab} --wake`.')
        if self.url and getattr(self, 'view', None) is not None:  # the person's screen, and lab/view.py to see it
            sleep += view.prompt_part(self.url, self.view.screen.get(), ROOT)
        said = fill_view(said, self.url)
        return (f'{brief} The person looked at these elements:\n{where}\n{self.source_part(taps)}\nThey ask: {said}\n'
                f'Make the change at once in the files named above, without searching the project first; take a '
                f'screenshot only when the change cannot be checked otherwise or the person asks for one. '
                f'Then say in one or two lines what you changed.{sleep}')

    def source_part(self, taps: list[str] | None = None) -> str:
        """F49b: where each tapped element is in the source, and a short map of the page's files."""
        base = Path(self.worktree or self.root)
        files = source_files([base / p for p in self.paths()])
        if not files:
            return ''
        out = []
        for sel in tap_selectors(self.taps if taps is None else taps):
            hits = source_lines(sel, files, base)
            out.append(f'  {sel} -> ' + (', '.join(hits) if hits else 'not found in the page files'))
        part = ('Where they are in the source:\n' + '\n'.join(out) + '\n') if out else ''
        return part + "The page's files:\n" + file_map(files, base) + '\n'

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
        """B22: the terminal's command: resume the Say turns' session by id, or before any Say, TERMINAL. While a turn
        is at work the session is that turn's: the terminal follows its work instead."""
        if self.busy:
            self.write_log('')  # so it is there to follow
            return ['tail', '-n', '+1', '-F', str(self.log())]
        if not self.claude():
            return TERMINAL if not self.session else ['claude', '--resume', self.session, *BYPASS]
        if not self.session:  # named before it starts, so a closed terminal, or a Say, goes on with the same session
            import uuid
            self.session = str(uuid.uuid4())
        flags = [a for a in self.agent[1:] if a not in ('-p', '--print')]
        if not any(a.startswith('--permission-mode') for a in flags):
            flags += BYPASS
        return ['sh', '-c', 'c=$1 s=$2; shift 2; "$c" --resume "$s" "$@" || exec "$c" --session-id "$s" "$@"', 'claude',
                self.agent[0], self.session, *flags, '--append-system-prompt', self.terminal_brief()]

    def claude(self) -> bool:
        return bool(self.agent) and Path(self.agent[0]).name == 'claude'

    def has_terminal(self) -> bool:
        """Claude Code itself can be the chat: its agent is claude and this machine has ttyd."""
        import shutil
        return self.claude() and bool(shutil.which(self.terminals.ttyd))

    def terminal_brief(self) -> str:
        """What Claude Code in the terminal knows of the lab, as prompt() tells a Say turn."""
        if hasattr(self.adapter, 'chat_brief'):
            brief = self.adapter.chat_brief()
        else:
            brief = ('You edit the page in this checkout: only files under ' + ', '.join(p + '/' for p in self.paths()) + '.')
        brief += LAB_PURPOSE
        brief += (' The person sees the page in a frame beside this terminal; it reloads by itself after an edit. '
                  '"[Picked NAME: FILE]" in a message is a part of the page they pointed at, and "[Attached: FILE]" a file '
                  'they sent: read FILE.')
        if self.url and getattr(self, 'view', None) is not None:
            brief += (f' To see the page as they do (from this folder, as is: no cd): `python3 -m lab.view {self.url} screen` '
                      f'says what their frame shows, `python3 -m lab.view {self.url} shot` takes a screenshot of it '
                      f'(`--tap SEL` taps first): look at the file it prints, and take one again after an edit.')
        return brief

    def end_terminal(self) -> None:
        """Stop this chat's terminal and the Claude Code in it; its session can be resumed."""
        self.terminals.close()
        if self.worktree is not None:
            tmux_end(self.worktree)

    def save_files(self, files) -> list[str]:
        """Files attached to a message ({'name', 'data': a data: URL}), saved under place()/files; their paths."""
        out = []
        for i, f in enumerate(list(files or [])[:8]):
            if not isinstance(f, dict):
                continue
            m = re.match(r'data:[^,]*;base64,(.*)$', str(f.get('data', '')), re.S)
            if not m:
                continue
            try:
                raw = base64.b64decode(m.group(1), validate=True)
            except ValueError:
                continue
            name = re.sub(r'[^\w.-]+', '_', Path(str(f.get('name') or '')).name).lstrip('.')[-80:] or 'file'
            at = self.place() / 'files'
            at.mkdir(parents=True, exist_ok=True)
            to = at / f'{time.strftime("%Y%m%d-%H%M%S")}-{i}-{hashlib.sha256(raw).hexdigest()[:8]}-{name}'
            to.write_bytes(raw)
            out.append(str(to))
        return out

    def person_line(self, said: str, pictures=None, files=None) -> dict:
        """The person's message as a chat line; what is attached is saved, and named in it (F31: the pictures are shown
        in the message, served from /lab/chat/picture/<name>)."""
        line = {'who': 'person', 'text': said, 'at': int(time.time())}
        for kind, saved in (('pictures', self.save_pictures(pictures)), ('files', self.save_files(files))):
            if saved:
                line[kind] = [Path(f).name for f in saved]
        return line

    def attached(self, line: dict) -> list[str]:
        """What the agent is told of a message's attachments: where each one is."""
        return ([f'A picture the person attached (read it): {self.place() / "pictures" / n}' for n in line.get('pictures') or []] +
                [f'A file the person attached (read it): {self.place() / "files" / n}' for n in line.get('files') or []])

    def log(self) -> Path:
        """The turns' work as it happens, for the terminal to follow."""
        return self.place() / 'work' / f'{self.worktree.name if self.worktree else "chat"}.log'

    def step(self, words: str, full: str = '') -> None:
        """One thing the agent does or says: kept short for the chat (status()), whole in the log."""
        short = ' '.join(CONTROL.sub('', words).split())[:160]
        if not short:
            return
        with self.lock:
            self.steps.append(short)
            del self.steps[:-50]
        text = f'\n\x1b[1m●\x1b[0m {CONTROL.sub("", full).strip()}\n' if full else f'  \x1b[2m⎿ {short}\x1b[0m\n'
        self.write_log(text)

    def mark(self, what: str) -> None:
        """F49a: one moment of this turn (the agent start, its first event, a tool call, the edit), in seconds since
        the turn began; written to the log at once and shown under the agent's answer (timing_line())."""
        t0 = getattr(self, 'turn_t0', None)
        if t0 is None:
            return
        secs = round(time.monotonic() - t0, 1)
        with self.lock:
            self.clock = getattr(self, 'clock', []) + [(what, secs)]
        self.write_log(f'  \x1b[2m⏱ {secs:.1f}s {what}\x1b[0m\n')

    def timing_line(self) -> str:
        """The turn's timing as one line, e.g. '⏱ agent started 0.1s · first event 2.0s · Edit 4.2s · edit 9.0s'."""
        got = list(getattr(self, 'clock', []))
        return ('⏱ ' + ' · '.join(f'{w} {s:.1f}s' for w, s in got)) if got else ''

    def write_log(self, text: str) -> None:
        try:
            self.log().parent.mkdir(parents=True, exist_ok=True)
            with open(self.log(), 'a', encoding='utf-8') as f:
                f.write(text)
        except OSError:  # the log is only to watch: the turn goes on without it
            pass

    def status(self) -> dict:
        """What is being worked on now: `busy` (a turn, or variations being made), `live` (a turn the terminal can
        follow), when it started, its last steps, and the lab's clock."""
        with self.lock:
            busy, since, steps = self.busy, self.since, self.steps[-12:]
        got = {'busy': busy, 'live': busy, 'since': since if busy else 0, 'now': time.time(), 'steps': steps if busy else [],
               'terminal': self.has_terminal(), 'term': self.terminals.key(self.worktree.name) if self.worktree else ''}
        vs = getattr(self, 'variations', None)
        making = [v['name'] for v in vs.state()['items'] if v['state'] == 'making'] if vs is not None and not busy else []
        if making:
            got.update(busy=True, steps=[f'Making variation{"s" if len(making) > 1 else ""} {", ".join(making)}'])
        return got

    def heard(self, line: str, got: dict, stream: bool) -> None:
        """One line of the agent's output, as it comes: a claude agent's event (what it says, the tool it uses, its
        final answer), or plain words."""
        try:
            e = json.loads(line) if stream and line.lstrip().startswith('{') else None
        except ValueError:
            e = None
        if not isinstance(e, dict) or 'type' not in e:
            got['plain'].append(line)
            self.step(line, line)
            return
        if e['type'] == 'result':
            if isinstance(e.get('result'), str) and e['result'].strip():
                got['result'] = e['result'].strip()
            elif e.get('errors'):
                got['result'] = '; '.join(str(x) for x in e['errors'])
        if e['type'] != 'assistant':
            return
        content = (e.get('message') or {}).get('content')
        for b in content if isinstance(content, list) else []:
            if b.get('type') == 'text' and str(b.get('text') or '').strip():
                self.step(b['text'], b['text'])
                if not e.get('parent_tool_use_id'):  # its own words, not a helper's
                    got['said'] = b['text'].strip()
            elif b.get('type') == 'tool_use':
                self.mark(str(b.get('name') or 'tool'))
                self.step(step_words(str(b.get('name') or ''), b.get('input')))

    def size_args(self, asks: list[str], attached: bool = False) -> list[str]:
        """F49c: a claude agent's model flags for a turn: FAST for one small ask (setting on, the agent names no model
        of its own), else none, so the default model and effort stay."""
        if (not self.fast or not self.claude() or len(asks) != 1 or attached
                or any(str(a).startswith(('--model', '--effort')) for a in self.agent)):
            return []
        return list(FAST) if small_ask(asks[0]) else []

    def run_agent(self, ask: str, wt: Path) -> tuple[int, str, str, bool]:
        """One agent turn in wt: (its exit code, its answer, what it said on stderr, whether it ran out of time).
        A claude agent is asked for its events, so the chat and the terminal show its work while it runs."""
        stream = (bool(self.agent) and Path(self.agent[0]).name == 'claude' and '-p' in self.agent and
                  not any(str(a).startswith('--output-format') for a in self.agent))
        got: dict = {'plain': []}
        with tempfile.TemporaryFile() as err:
            proc = subprocess.Popen(self.agent + (STREAM if stream else []) + self.size + self.session_args() + [ask], cwd=wt,
                                    env=agent_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                                    text=True, encoding='utf-8', errors='replace')

            self.mark('agent started')

            def read() -> None:
                first = True
                for line in proc.stdout:
                    if first:
                        first = False
                        self.mark('first event')
                    self.heard(line, got, stream)

            t = threading.Thread(target=read, name='lab-agent-out', daemon=True)
            t.start()
            late = False
            try:
                proc.wait(TURN)
            except subprocess.TimeoutExpired:
                late = True
                proc.kill()
                proc.wait()
            self.mark('agent done')
            t.join(5)  # not for ever: something the agent left running may hold its output open
            err.seek(0)
            why = err.read().decode('utf-8', 'replace').strip()
        if late:
            why = f'Stopped: this turn took over {TURN // 60} minutes. Send a message to go on from here.'
        out = got.get('result') or ''.join(got['plain']).strip() or got.get('said', '')
        return proc.returncode, out, why, late

    def say(self, said: str, wait: bool = False, pictures=None, files=None) -> None:
        self.put([self.person_line(said, pictures, files)], wait)

    def again(self) -> bool:
        """Send again: the last messages, when nothing answered them (the lab stopped in the middle of their turn)."""
        with self.lock:
            if self.busy:
                return False
            asks = []
            for ln in reversed(self.lines):
                if ln['who'] == 'person':
                    asks.insert(0, ln)
                elif ln['who'] not in ('tap', 'pick'):
                    break
            self.lines[:] = [ln for ln in self.lines if not any(ln is a for a in asks)]
        for ln in asks:
            ln['at'] = int(time.time())
        if asks:
            self.put(asks)
        return bool(asks)

    def put(self, lines: list[dict], wait: bool = False) -> None:
        """Give the person's lines to the agent. F31: a message sent while it works is marked queued until its turn."""
        with self.lock:
            for line in lines:
                said, given = line['text'], self.attached(line)
                self.taps.extend(given)
                if given and not said.strip():
                    said = '(see the attached files)' if line.get('files') else '(see the attached pictures)'
                self.lines.append(line)
                self.waiting.append(said)
                self.queued.append(line)
                if self.busy:
                    line['queued'] = True
            if self.busy:
                return
            self.busy, self.since, self.steps = True, time.time(), []

        def go() -> None:
            turned = False
            while True:
                with self.lock:  # every message and tap so far goes in this turn; later ones in the next
                    asks, taps = self.waiting[:], self.taps[:]
                    self.waiting.clear()
                    del self.taps[:len(taps)]
                    for ln in self.queued:  # their turn starts: no longer queued, and under the reply that came before
                        if ln.pop('queued', None):
                            self.lines[:] = [x for x in self.lines if x is not ln] + [ln]
                    self.queued.clear()
                    if not asks:
                        self.busy = False
                        return
                    self.since, self.steps = time.time(), []
                    self.clock, self.turn_t0 = [], time.monotonic()
                if turned:  # a queued message comes next: let the frame show the last turn's edits first
                    time.sleep(3 * server.LOOK)
                turned = self.editing = True
                before = ''
                try:
                    wt = self.make_worktree()
                    before = self.tree()
                    self.write_log('\n\x1b[7m You \x1b[0m ' + CONTROL.sub('', '\n'.join(asks)).strip() + '\n')
                    tmux_end(wt)  # one claude at a time on the session: the terminal opens it again after this turn
                    self.size = self.size_args(asks, any(t.startswith(('A picture the person', 'A file the person'))
                                                         for t in taps))
                    first, ask = not self.session, self.prompt('\n'.join(asks), taps)
                    code, out, why, late = self.run_agent(ask, wt)
                    if code and not first and 'No conversation found' in out + why:  # its session is gone: a new one
                        self.session, first = '', True
                        code, out, why, late = self.run_agent(ask, wt)
                    if code and first and not late:  # no session was made: the next turn starts one again
                        self.session = ''
                    if code and why:  # a failed turn says why, beside what it said
                        out = (out + '\n\n' if out else '') + why[-2000:]
                    more = self.turn_changes(before, asks)
                    if more:
                        self.mark('edit')
                    timing = self.timing_line()
                    self.add('agent', out or '(no answer)', timing=timing, **more)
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
        record_kept(self.place(), branch, out, files)  # never cleaned up before the change lands
        filer = getattr(self.adapter, 'file_task', None)
        if filer is None and runner_repo(self.root):
            filer = lambda t, p, f, b: runner_file_task(self.root, t, p, f, b)  # noqa: E731
        if filer is not None:
            try:
                ok, said_back = filer(title, out, files, branch)
            except Exception as e:  # shown in the chat; the commit and patch are kept
                ok, said_back = False, f'{type(e).__name__}: {e}'
            got.update(said=said_back, filed=bool(ok))  # ok: kept (committed, patch saved); filed: the task too
            self.add('lab', f'Kept: {said_back}' if ok else f'Committed on {branch} and saved {out}, '
                                                             f'but filing the task failed: {said_back}')
        else:  # F39b: a plain repo: put the change into the project's checked-out branch
            where, ok = apply_kept(self.root, wt, out)
            got.update(said=f'{where}; patch saved at {out}', applied=ok)
            self.add('lab', f'Kept: {got["said"]}' if ok else f'Committed on {branch} and saved {out}, '
                                                              f'but applying it failed: {where}')
        return got


def apply_kept(root: Path, wt: Path, patch: Path) -> tuple[str, bool]:
    """F39b: apply the kept commit (the worktree's HEAD) to the project's checked-out branch: cherry-pick it; with
    uncommitted edits there, or on a conflict, apply the patch to the working tree instead. Returns (words, ok)."""
    head = git('rev-parse', 'HEAD', cwd=wt).strip()
    on = git('rev-parse', '--abbrev-ref', 'HEAD', cwd=root, check=False).strip() or 'the checkout'
    dirty = bool(git('status', '--porcelain', '-uno', cwd=root, check=False).strip())
    why = 'it has uncommitted edits'
    if not dirty:
        r = subprocess.run(['git', 'cherry-pick', head], cwd=root, capture_output=True, text=True)
        if r.returncode == 0:
            return f'committed to your branch {on}', True
        git('cherry-pick', '--abort', cwd=root, check=False)
        why = 'committing it there conflicted'
    for three in ([], ['--3way']):
        r = subprocess.run(['git', 'apply', *three, str(patch)], cwd=root, capture_output=True, text=True)
        # T46: --3way that leaves conflict marks exits 1, yet the change is in the files, marked
        marked = bool(three) and 'with conflicts' in r.stderr.lower()
        if r.returncode == 0 or marked:
            return (f'put into your files on {on} as uncommitted edits, not committed, because {why}'
                    + (' (check the conflict marks)' if marked else '')), True
    return f'{why}, and the patch did not apply to your files: {(r.stderr or r.stdout).strip()}', False


# the chat's own session, resumed in a terminal; B21: before any Say there is none to continue, so start a new one
TERMINAL = ['sh', '-c', 'claude --continue "$@" || exec claude "$@"', 'claude', *BYPASS]

# the ttyd page: the chat's own ground and size, and no "leave this page?" when the frame changes
LOOK = ['-t', 'fontSize=13', '-t', 'disableLeaveAlert=true', '-t', 'theme={"background":"#1f1e1d","foreground":"#f3f1ea"}']


# Claude Code in the terminal runs in tmux (a server of the lab's own), so it works on while the page is closed or
# reloads, and when the lab restarts. Without tmux it runs in ttyd itself, and ends with the page.
TMUX = ['tmux', '-u', '-L', 'agent-lab', '-f', '/dev/null']


def tmux_name(cwd: Path) -> str:
    return re.sub(r'[^\w-]', '-', Path(cwd).name) + '-' + hashlib.sha256(str(cwd).encode()).hexdigest()[:6]


def in_tmux(cwd: Path, cmd: list[str]) -> list[str]:
    """This command in cwd's tmux session, or that session as it is when it runs already; `cmd` with no tmux here."""
    import shutil
    if not shutil.which('tmux'):
        return cmd
    options = ['set', '-g', 'status', 'off', ';', 'set', '-g', 'mouse', 'on', ';', 'set', '-sg', 'escape-time', '10', ';',
               'set', '-g', 'default-terminal', 'tmux-256color', ';', 'set', '-g', 'history-limit', '20000', ';',
               'set', '-g', 'window-size', 'latest', ';', 'set', '-as', 'terminal-features', ',xterm*:RGB', ';']
    return [*TMUX, 'start-server', ';', *options, 'new-session', '-A', '-s', tmux_name(cwd), '-c', str(cwd),
            '-e', 'PYTHONPATH=' + agent_env()['PYTHONPATH'], *cmd]


def tmux_say(*args) -> str:
    try:
        return subprocess.run([*TMUX, *args], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):  # no tmux: nothing runs in it
        return ''


def tmux_end(cwd: Path) -> None:
    tmux_say('kill-session', '-t', '=' + tmux_name(cwd))


def tmux_working(cwd: Path, seconds: float = 60) -> bool:
    """Its terminal wrote something in the last `seconds`: Claude Code is at work there."""
    at = tmux_say('display-message', '-p', '-t', '=' + tmux_name(cwd) + ':', '#{window_activity}')
    return at.isdigit() and time.time() - int(at) < seconds


class Terminals:
    """F27c: the chat's sessions in a ttyd terminal, as a run's chats do: one ttyd
    per session, on 127.0.0.1 and a free port of its own, started the first time it is opened and reused after. A
    session here is a chat's lab worktree: `claude --continue` there resumes the turns the chat ran in it."""

    def __init__(self, ttyd: str = 'ttyd', command=None):
        self.ttyd, self.command = ttyd, list(command) if command is not None else TERMINAL
        self.fixed = command is not None  # a command given here wins over the one open() is given
        self.procs: dict[str, tuple[subprocess.Popen, int]] = {}
        self.runs: dict[str, tuple[list[str], str]] = {}  # each one's command, and its key in server.TTYS
        self.lock = threading.Lock()

    def key(self, name: str) -> str:
        """The key of session `name`'s ttyd while it is up, else ''."""
        p = self.procs.get(name)
        return self.runs[name][1] if p and p[0].poll() is None and name in self.runs else ''

    def open(self, name: str, cwd: Path, command=None, write: bool = True, keep: bool = False) -> dict:
        """{'ok': True, 'port', 'key'} of session `name`'s ttyd, started in `cwd` when it is not up or runs another
        command; or {'ok': False, 'out'}. `write`: it takes typing; `keep`: it runs on with no page open (in_tmux).
        The key is its address in the lab (server.TTYS)."""
        import shutil
        import socket
        cmd = list(command) if command is not None and not self.fixed else self.command
        with self.lock:
            p, (was, key) = self.procs.get(name), self.runs.get(name, ([], ''))
            if p and p[0].poll() is None:
                if was == cmd:
                    return {'ok': True, 'port': p[1], 'key': key}
                p[0].terminate()
            server.TTYS.pop(key, None)
            exe = shutil.which(self.ttyd)
            if not exe:
                return {'ok': False, 'out': 'The terminal needs ttyd, which this machine lacks: install its ttyd package.'}
            with socket.create_server(('127.0.0.1', 0)) as s:
                port = s.getsockname()[1]
            err = tempfile.TemporaryFile()
            run = in_tmux(cwd, cmd) if keep and not self.fixed else cmd
            env = {k: v for k, v in agent_env().items() if k not in ('TMUX', 'TMUX_PANE')}  # the lab may run in one itself
            try:
                proc = subprocess.Popen([exe, *(['-W'] if write else []), '-p', str(port), '-i', '127.0.0.1', *LOOK, *run], cwd=cwd,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                        env=env, start_new_session=True)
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
            key = secrets.token_urlsafe(18)
            self.procs[name], self.runs[name] = (proc, port), (cmd, key)
            server.TTYS[key] = port
            return {'ok': True, 'port': port, 'key': key}

    def close(self) -> None:
        for _, key in self.runs.values():
            server.TTYS.pop(key, None)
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
        if method == 'GET' and path == '/lab/chat/status':
            return Answer.of_json(chat.status())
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
                files = body.get('files') if isinstance(body.get('files'), list) else []
                chat.say(str(body.get('text', '')), pictures=pics, files=files)
                return Answer.of_json({'ok': True})
            if path == '/lab/chat/again':
                return Answer.of_json({'ok': chat.again()})
            if path == '/lab/chat/terminal':
                wt = chat.make_worktree()
                cmd = chat.terminal_command()
                live = cmd[0] == 'tail'  # a turn is at work: its log, to watch only
                got = chat.terminals.open(wt.name, wt, cmd, write=not live, keep=not live)
                if got['ok']:  # path: through the lab (server.TTY_PATH), so it opens on any device; url: on this machine
                    got.update(url=f'http://127.0.0.1:{got["port"]}/', path=f'chat/tty/{got["key"]}/', work=live)
                return Answer.of_json(got)
            if path == '/lab/chat/attach':  # files for the terminal: saved, and the line that names them to Claude Code
                pics = body.get('pictures') if isinstance(body.get('pictures'), list) else []
                files = body.get('files') if isinstance(body.get('files'), list) else []
                saved = chat.save_pictures(pics) + chat.save_files(files)
                return Answer.of_json({'ok': bool(saved), 'say': ''.join(f'[Attached: {f}] ' for f in saved)})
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
    srv.on_close = lambda stopped: chat.end_terminal() if stopped else chat.terminals.close()  # a restart keeps claude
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
    ap.add_argument('--no-fast', dest='fast', action='store_false',
                    help='run every ask on the default model (small asks use a fast model at low effort otherwise)')
    a = ap.parse_args(argv)
    adapter = load(a.adapter)
    chat = Chat(adapter, agent=shlex.split(a.agent))
    chat.fast = a.fast
    srv, _ = serve(adapter, a.port, a.bind, a.token, chat, vary=True)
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
