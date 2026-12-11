"""T8: agent-runner's run page in a real browser through a fake phone lock and wake, as a person sees it in the lab.

    python3 tests/test_agent_runner_sleep.py   (skips with a print without agent-runner or headless chromium)

F17 made the adapter answer /events with a held live stream; test_agent_runner_adapter.py checks the lab cuts it on
a lock, test_sleep.py checks a tiny page through a lock in chromium. Here the run page itself is opened in the /lab
frame in headless chromium: it holds one live stream; a 5-minute lock hides it and cuts that stream on the server; it
asks the adapter for no new stream while asleep and keeps its old state; on the wake it opens a new stream by itself and
shows the state the run has now, with no lost-connection bar. The shot goes to $LAB_SHOTS when set.
"""
import base64
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from lab import server  # noqa: E402
from lab.adapter import load  # noqa: E402
from test_shots import Pipe, browser  # noqa: E402

FAILED = []
# What the run page in the frame shows, read from the frame's own document (same origin).
STATE_JS = """(function () {
  var w = document.getElementById('f').contentWindow, d = w && w.document;
  var snap = d && w.eval("typeof S === 'undefined' ? null : S.snap");  // S is the page's own top-level const
  if (!snap) return '';
  var off = d.getElementById('offline');
  return JSON.stringify({mark: snap.lab_mark || null, hidden: d.hidden,
    offline: !!off && !off.hidden, sleep: !!d.querySelector('script[src="/lab/sleep.js"]')});
})()"""


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def wait_for(ok, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ok():
            return True
        time.sleep(0.1)
    return ok()


def main() -> bool:
    """False when the check was skipped."""
    exe = browser()
    if not exe:
        print('no headless chromium here: run page sleep check skipped')
        return False
    adapter = load(ROOT / 'adapters' / 'agent_runner')
    if not adapter.found():
        print(f'no agent-runner checkout at {adapter.checkout}: run page sleep check skipped')
        return False
    # The run's state carries a mark the test moves while the page sleeps; each /events the adapter answers is counted.
    mark, asked, lock = ['before'], [0], threading.Lock()
    snapshot, answer = adapter.snapshot, adapter.answer

    def marked(key='busy'):
        return {**snapshot(key), 'lab_mark': mark[0]}

    def counted(request):
        if request.path.endswith('/events'):
            with lock:
                asked[0] += 1
        return answer(request)

    adapter.snapshot, adapter.answer = marked, counted
    srv = server.serve(adapter, port=0)
    lab = srv.lab
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    keep = os.environ.get('LAB_SHOTS')
    with tempfile.TemporaryDirectory(prefix='lab-arsleep-profile-', ignore_cleanup_errors=True) as profile:
        pipe = Pipe(exe, profile)
        state = {}

        def look():
            said = pipe.call('Runtime.evaluate', expression=STATE_JS, returnByValue=True)['result'].get('value')
            state.clear()
            state.update(json.loads(said) if said else {})
            return state

        try:
            pipe.open(1280)
            pipe.call('Page.navigate', url=f'{base}/lab?t={server.TOKEN}')
            pipe.wait_event('Page.loadEventFired')
            # the frame opens Runner Home's All projects; a run page is the busy example project's, as Home opens it
            # (Home's requests cut by the switch print a BrokenPipeError from the lab's server: harmless)
            pipe.call('Runtime.evaluate', expression=f"document.getElementById('f').src='/p/busy/?t={server.TOKEN}'")
            if not wait_for(lambda: look().get('mark') == 'before', 30):
                check(False, 'the run page in the /lab frame draws the run', state)
                return
            check(state.get('sleep'), 'the page in the frame has the lab\'s sleep script')
            check(wait_for(lambda: lab.sleep.state()['live'] == 1, 10),
                  f'the run page holds one live stream ({lab.sleep.state()["live"]})')
            time.sleep(1)  # the sleep script has looked at the lab once
            before = asked[0]
            lab.sleep.start(300, 'lock', real=60)
            check(wait_for(lambda: look().get('hidden') is True, 5), 'a fake lock hides the run page', state)
            check(wait_for(lambda: lab.sleep.state()['live'] == 0, 5),
                  'the lock cuts its live stream on the server')
            mark[0] = 'after'
            time.sleep(2)
            check(asked[0] == before, f'asleep, the page asks the adapter for no new stream ({asked[0] - before})')
            check(look().get('mark') == 'before', 'and keeps the state it had', state)
            lab.sleep.wake()
            check(wait_for(lambda: look().get('mark') == 'after', 15),
                  'on the wake it reconnects by itself and shows the run\'s state now', state)
            check(state.get('hidden') is False, 'the page is shown again')
            check(wait_for(lambda: lab.sleep.state()['live'] == 1, 5) and asked[0] > before,
                  f'one new live stream is open ({lab.sleep.state()["live"]} held, {asked[0] - before} asked)')
            time.sleep(1)
            check(not look().get('offline'), 'no lost-connection bar shows', state)
            if keep:
                out = Path(keep)
                out.mkdir(parents=True, exist_ok=True)
                png = out / 'run-page-after-wake.png'
                png.write_bytes(base64.b64decode(pipe.call('Page.captureScreenshot', format='png')['data']))
                print(f'shot: {png}')
        except Exception as e:  # noqa: BLE001 - any failure to drive the page is this check's failure
            check(False, 'the run page goes through a lock and wake in chromium', f'{type(e).__name__}: {e}')
        finally:
            lab.sleep.wake()
            pipe.close()
            srv.stop()


if __name__ == '__main__':
    ran = main()
    if FAILED:
        print(f'{len(FAILED)} failed')
        sys.exit(1)
    print('all ok' if ran else 'skipped')
