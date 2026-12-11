"""The lab chat sidebar's look: agent-runner's own style tokens (its dark theme, fonts, sizes), read from its install.

agent-runner keeps its tokens in `agent_runner/page/010-shared.css` (`:root{...}` light, `:root[data-theme="dark"]{...}`
dark; docs/STYLE.md there). The sidebar takes both, light first and dark over it, so it is always dark, under its own
selector so the lab frame's own colours stay as they are. They are read from the install each time the page is
served, so they follow agent-runner's changes. Only when no agent-runner is found does a short stand-in set (its dark
values as of this writing) take their place, so the sidebar still draws.

Where agent-runner is looked for, first found wins: `AGENT_RUNNER_CHECKOUT` (a checkout), the install the
`agent-runner` command runs from, ~/repos/agent-runner.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

PART = Path('page') / '010-shared.css'
SCOPE = '#chat,#chatb'

# stands in when agent-runner is not here: the same names, its dark values
FALLBACK = ('--bg:#262624;--side:#1f1e1d;--surface:#30302e;--bubble:#3a3936;--fg:#f3f1ea;--muted:#a3a199;'
            '--faint:#7d7b74;--line:#3b3a37;--line2:#4a4945;--accent:#d97757;--accent2:#e08868;--onaccent:#ffffff;'
            '--ok:#8fb07c;--warn:#d9a54a;--bad:#e07a66;--shadow:rgba(0,0,0,.4);--lift:rgba(0,0,0,.12);'
            '--sans:"Inter",system-ui,-apple-system,"Segoe UI",sans-serif;'
            '--serif:"Source Serif 4",Georgia,"Times New Roman",serif;'
            '--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;'
            '--fs-xs:11px;--fs-s:12px;--fs-m:13px;--fs-n:14px;--fs-b:15px;--fs-l:17px;'
            '--r-s:8px;--r-m:10px;--r-l:16px;--r-xl:20px;--r-full:99px;'
            '--s1:4px;--s2:8px;--s3:12px;--s4:16px;--tap:44px;--dur:200ms;--ease:cubic-bezier(.2,.8,.2,1);'
            'color-scheme:dark')


def _installed() -> Path | None:
    """The agent_runner package the `agent-runner` command runs: its script's interpreter's site-packages."""
    cmd = shutil.which('agent-runner')
    if not cmd:
        return None
    try:
        first = Path(cmd).read_text(encoding='utf-8', errors='replace').splitlines()[0]
    except (OSError, IndexError):
        return None
    if not first.startswith('#!'):
        return None
    venv = Path(first[2:].strip().split()[0]).parent.parent
    for pkg in sorted(venv.glob('lib/python*/site-packages/agent_runner')):
        return pkg
    return None


def install() -> Path | None:
    """agent-runner's package folder (the one holding page/), or None."""
    env = os.environ.get('AGENT_RUNNER_CHECKOUT')
    for pkg in ((Path(env).expanduser() / 'agent_runner') if env else None, _installed(),
                Path.home() / 'repos' / 'agent-runner' / 'agent_runner'):
        if pkg is not None and (pkg / PART).is_file():
            return pkg
    return None


def _block(css: str, selector: str) -> str:
    """The declarations of the first `selector{...}` in css (no nested braces in a token block)."""
    m = re.search(re.escape(selector) + r'\s*\{([^{}]*)\}', css)
    return m.group(1).strip() if m else ''


def tokens(pkg: Path | None = None) -> str:
    """The sidebar's token rule: agent-runner's light tokens with its dark ones over them, else the fallback."""
    pkg = pkg if pkg is not None else install()
    light = dark = ''
    if pkg is not None:
        try:
            css = (Path(pkg) / PART).read_text(encoding='utf-8')
        except OSError:
            css = ''
        light, dark = _block(css, ':root'), _block(css, ':root[data-theme="dark"]')
    if not (light and dark):
        return f'{SCOPE}{{{FALLBACK}}}'
    return f'{SCOPE}{{{light.rstrip(";")};{dark}}}'
