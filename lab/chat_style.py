"""The lab chat sidebar's look: style tokens (colours, fonts, sizes) read from a project's own CSS file.

The file comes from the adapter's optional `chat_style()` (a path, e.g. the project's page styles in its install, so
the sidebar follows the page's look). Its tokens are the declarations of `:root{...}` (light) and
`:root[data-theme="dark"]{...}` (dark). The sidebar takes both, light first and dark over it, so it is always dark,
under its own selector, so the lab frame's own colours stay as they are. They are read each time the page is served.

With no file, or one without those blocks, a short stand-in set of the same names takes their place, so the sidebar
still draws: the lab's look follows the style AGENTS.md names, and these are its dark values as of this writing.
"""
from __future__ import annotations

import re
from pathlib import Path

SCOPE = '#chat,#chatb'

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


def _block(css: str, selector: str) -> str:
    """The declarations of the first `selector{...}` in css (no nested braces in a token block)."""
    m = re.search(re.escape(selector) + r'\s*\{([^{}]*)\}', css)
    return m.group(1).strip() if m else ''


def tokens(css_file=None) -> str:
    """The sidebar's token rule: the file's light tokens with its dark ones over them, else the stand-in."""
    css = ''
    if css_file:
        try:
            css = Path(css_file).read_text(encoding='utf-8')
        except OSError:
            css = ''
    light, dark = _block(css, ':root'), _block(css, ':root[data-theme="dark"]')
    if not (light and dark):
        return f'{SCOPE}{{{FALLBACK}}}'
    return f'{SCOPE}{{{light.rstrip(";")};{dark}}}'


def style_file(adapter):
    """The adapter's tokens file (its `chat_style()`), or None."""
    hook = getattr(adapter, 'chat_style', None)
    if hook is None:
        return None
    try:
        return hook()
    except Exception:  # a broken hook costs the look, not the lab
        return None
