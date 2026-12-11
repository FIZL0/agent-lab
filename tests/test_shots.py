"""T1: dark-mode screenshots of examples/hello's page, served by the lab, at phone, tablet and wide widths.

    python3 tests/test_shots.py   (skips with a print when no headless chromium is installed)

Ported from agent-runner's tests/test_lab_shots.py. agent-runner's shot tool is not a dependency here, so this
drives chromium's own `--headless --screenshot` (standard library only). The shots go to a fresh temporary
folder, or to $LAB_SHOTS when it is set (the shot from the run before is then kept as <name>-before.png, so a
change that breaks the layout shows a before/after). Each must be a PNG exactly as wide as asked.
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import server  # noqa: E402
from lab.adapter import load  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
WIDTHS = {'phone': 390, 'tablet': 820, 'wide': 1280}
HEIGHT = 900
BROWSERS = ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable', 'chrome')
FAILED = []


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + detail.strip().replace('\n', '\n     '))


def browser():
    """The headless browser this machine has, or None."""
    for name in BROWSERS:
        if path := shutil.which(name):
            return path
    return None


def png_size(path: Path):
    """(width, height) from a PNG's header, or None when it is not a PNG."""
    head = path.read_bytes()[:24]
    if len(head) < 24 or head[:8] != b'\x89PNG\r\n\x1a\n' or head[12:16] != b'IHDR':
        return None
    return struct.unpack('>II', head[16:24])


def shoot(exe: str, url: str, out: Path, width: int, profile: str):
    """Run one headless chromium screenshot; (exit code, its output)."""
    cmd = [exe, '--headless', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
           f'--user-data-dir={profile}', f'--window-size={width},{HEIGHT}',
           '--force-dark-mode', '--blink-settings=preferredColorScheme=0',
           '--virtual-time-budget=3000', f'--screenshot={out}', url]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return -1, 'chromium took over 60 s'
    return p.returncode, p.stdout + p.stderr


def main() -> int:
    exe = browser()
    if not exe:
        print('no headless chromium here: lab shots skipped')
        return 0
    keep = os.environ.get('LAB_SHOTS')
    out_dir = Path(keep) if keep else Path(tempfile.mkdtemp(prefix='lab-shots-'))
    out_dir.mkdir(parents=True, exist_ok=True)
    srv = server.serve(load(HELLO), port=0)
    try:
        url = f'http://127.0.0.1:{srv.server_address[1]}/?t={server.TOKEN}'
        for name, width in WIDTHS.items():
            png = out_dir / f'{name}.png'
            if png.exists():
                os.replace(png, out_dir / f'{name}-before.png')
            with tempfile.TemporaryDirectory(prefix='lab-shot-profile-') as profile:
                code, said = shoot(exe, url, png, width, profile)
            size = png_size(png) if png.exists() else None
            check(code == 0 and size is not None, f'{name}: screenshot written ({png})', said)
            check(size is not None and size[0] == width, f'{name}: shot is {width} px wide (got {size})')
    finally:
        srv.stop()
    if not keep:
        print(f'shots in {out_dir} (set LAB_SHOTS=<folder> to keep them in a folder of your own)')
    return 0


if __name__ == '__main__':
    main()
    if FAILED:
        print(f'{len(FAILED)} failed')
        sys.exit(1)
    print('all ok')
