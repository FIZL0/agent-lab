"""T1: dark-mode screenshots of examples/hello's page, served by the lab, at phone, tablet and wide widths.

    python3 tests/test_shots.py   (skips with a print when no headless chromium is installed)

Ported from agent-runner's tests/test_lab_shots.py: it belongs in the lab because serving a project's page through
its adapter is the lab's own job, and a page that spills sideways at phone width is what these shots catch.
agent-runner's shot tool is not a dependency here, so this drives chromium over its DevTools pipe
(--remote-debugging-pipe: JSON messages ended by a NUL byte on fds 3 and 4, standard library only). Each shot must
be a PNG exactly as wide as asked (the scale is fixed at 1), and the page must not reach past the right edge.

The shots go to $LAB_SHOTS when it is set; there the shot from the run before is kept as <name>-before.png, so a
change that breaks the layout shows a before/after. Without it they go to a temporary folder, removed after a
clean run and kept (its path printed) when a check fails.
"""
import base64
import fcntl
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import inspect_pick  # noqa: E402
from lab import server  # noqa: E402
from lab.adapter import load  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
WIDTHS = {'phone': 390, 'tablet': 820, 'wide': 1280}
HEIGHT = 900
LOAD_WAIT = 20  # seconds at most for chromium to start or the page to load
BROWSERS = ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable', 'chrome')
# Evaluated in the page: "<scroll width>|<window width>|<elements past the right edge>" (as agent-runner's shot).
OVERFLOW_JS = """(function () {
  var w = innerWidth, d = document.documentElement, out = [];
  document.querySelectorAll('body *').forEach(function (e) {
    var r = e.getBoundingClientRect();
    if (r.width && r.right > w + 1 && out.length < 8)
      out.push(e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + ' ' + Math.round(r.right) + 'px');
  });
  return d.scrollWidth + '|' + w + '|' + out.join(';');
})()"""
FAILED = []


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def browser():
    """The headless browser this machine has, or None."""
    for name in BROWSERS:
        if path := shutil.which(name):
            return path
    return None


def png_size(data: bytes):
    """(width, height) from a PNG's header, or None when it is not a PNG."""
    if len(data) < 24 or data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR':
        return None
    return struct.unpack('>II', data[16:24])


class Pipe:
    """A headless chromium driven over --remote-debugging-pipe, with one page attached."""

    def __init__(self, exe: str, profile: str):
        to_r, self._to_w = os.pipe()     # we write, chromium reads on fd 3
        self._from_r, from_w = os.pipe()  # chromium writes on fd 4, we read

        def fds():  # in the child: put the pipe ends on 3 and 4, by way of high numbers so neither clobbers the other
            r, w = fcntl.fcntl(to_r, fcntl.F_DUPFD, 10), fcntl.fcntl(from_w, fcntl.F_DUPFD, 10)
            os.dup2(r, 3)
            os.dup2(w, 4)

        self.proc = subprocess.Popen(
            [exe, '--headless', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
             '--force-dark-mode', f'--user-data-dir={profile}', '--remote-debugging-pipe', 'about:blank'],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            pass_fds=(3, 4), preexec_fn=fds)  # 3 and 4 are kept open past the child's fd cleanup
        os.close(to_r)
        os.close(from_w)
        os.set_blocking(self._from_r, False)
        self._buf, self._id, self.events, self.session = b'', 0, [], None

    def _read(self, deadline: float) -> dict:
        while b'\0' not in self._buf:
            if time.monotonic() > deadline:
                raise TimeoutError('chromium did not answer in time')
            try:
                chunk = os.read(self._from_r, 65536)
            except BlockingIOError:
                time.sleep(0.02)
                continue
            if not chunk:
                raise EOFError('chromium closed its pipe')
            self._buf += chunk
        msg, self._buf = self._buf.split(b'\0', 1)
        return json.loads(msg)

    def call(self, method: str, session: bool = True, **params) -> dict:
        self._id += 1
        msg = {'id': self._id, 'method': method, 'params': params}
        if session and self.session:
            msg['sessionId'] = self.session
        os.write(self._to_w, json.dumps(msg).encode() + b'\0')
        deadline = time.monotonic() + LOAD_WAIT
        while True:
            got = self._read(deadline)
            if got.get('id') == self._id:
                if 'error' in got:
                    raise RuntimeError(f'{method}: {got["error"]}')
                return got.get('result', {})
            self.events.append(got)

    def wait_event(self, method: str) -> None:
        deadline = time.monotonic() + LOAD_WAIT
        while True:
            if any(e.get('method') == method for e in self.events):
                self.events = [e for e in self.events if e.get('method') != method]
                return
            self.events.append(self._read(deadline))

    # The lab Pipe's load(url): the load event, then a 500 ms settle, so a test's first click or post does not hit
    # headless chromium's net::ERR_ABORTED. Both read only what this class has too (_from_r, _buf, events, call).
    settle = inspect_pick.Pipe.settle
    load = inspect_pick.Pipe.load

    def open(self, width: int) -> None:
        target = self.call('Target.createTarget', session=False, url='about:blank')['targetId']
        self.session = self.call('Target.attachToTarget', session=False, targetId=target, flatten=True)['sessionId']
        self.call('Emulation.setDeviceMetricsOverride', width=width, height=HEIGHT, deviceScaleFactor=1, mobile=False)
        self.call('Emulation.setEmulatedMedia', features=[{'name': 'prefers-color-scheme', 'value': 'dark'}])
        self.call('Page.enable')

    def close(self) -> None:
        try:
            self.call('Browser.close', session=False)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
        os.close(self._to_w)
        os.close(self._from_r)


def shoot(exe: str, url: str, width: int):
    """(PNG bytes, (scroll width, window width, elements past the right edge)) of the page at this width."""
    with tempfile.TemporaryDirectory(prefix='lab-shot-profile-', ignore_cleanup_errors=True) as profile:
        pipe = Pipe(exe, profile)
        try:
            pipe.open(width)
            pipe.load(url)  # the settle lets the page's first fetches draw
            said = pipe.call('Runtime.evaluate', expression=OVERFLOW_JS, returnByValue=True)['result']['value']
            scroll, inner, past = said.split('|', 2)
            png = base64.b64decode(pipe.call('Page.captureScreenshot', format='png')['data'])
            return png, (int(scroll), int(inner), [x for x in past.split(';') if x])
        finally:
            pipe.close()


def main() -> None:
    exe = browser()
    if not exe:
        print('no headless chromium here: lab shots skipped')
        return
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
            try:
                data, (scroll, inner, past) = shoot(exe, url, width)
            except Exception as e:  # noqa: BLE001 - any failure to shoot is this check's failure
                check(False, f'{name}: screenshot taken', f'{type(e).__name__}: {e}')
                continue
            png.write_bytes(data)
            size = png_size(data)
            check(size is not None and size[0] == width, f'{name}: {png} is {width} px wide (got {size})')
            check(scroll <= inner and not past, f'{name}: nothing past the right edge (page {scroll} px in {inner} px)',
                  'past the edge: ' + ', '.join(past))
    finally:
        srv.stop()
    # The edge check itself: a page wider than the phone must be caught.
    try:
        _, (scroll, inner, past) = shoot(exe, 'data:text/html,<div id="wide" style="width:600px">x</div>', 390)
        check(scroll > inner and any(p.startswith('div#wide') for p in past),
              'a 600 px page at 390 px is caught past the right edge', f'{scroll} {inner} {past}')
    except Exception as e:  # noqa: BLE001
        check(False, 'a 600 px page at 390 px is caught past the right edge', f'{type(e).__name__}: {e}')
    if keep:
        return
    if FAILED:  # leave the shots to look at
        print(f'shots kept in {out_dir}')
    else:
        shutil.rmtree(out_dir)
        print('shots removed (set LAB_SHOTS=<folder> to keep them)')


if __name__ == '__main__':
    main()
    if FAILED:
        print(f'{len(FAILED)} failed')
        sys.exit(1)
    print('all ok')
