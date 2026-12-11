"""B1: a page's POSTs to the lab never fail with 'Failed to fetch' in a real headless chromium.

The page sends 200 POSTs over kept-alive connections: one after another, with short idle gaps, and in bursts of
several at once; each must get its answer, and the adapter must get each one once.

What B1 found: the lab server closes no kept-alive connection under the browser. The 'Failed to fetch' (seen about
1 run in 5 here) is headless chromium cancelling fetches itself (net::ERR_ABORTED, canceled) in the first moments
after the page's load event: those POSTs never reach chromium's network layer nor the server, and a bare stdlib
server loses them the same way. So the page waits SETTLE ms after load before it sends: then 0 lost in 30 runs.

    python3 tests/test_server_keepalive.py   (skips with a print when no headless chromium is installed)
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import inspect_pick as P  # noqa: E402
from lab import server  # noqa: E402
from lab.adapter import Adapter, Answer  # noqa: E402

T = server.TOKEN
FAILED = []
COUNT = 200
SETTLE = 500  # ms after the load event; chromium's own cancels were seen up to ~200 ms, none after 300 ms


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what + (f'\n     {detail}' if detail and not ok else ''))
    if not ok:
        FAILED.append(what)


# In the page: COUNT POSTs, in rounds of one-by-one, with idle gaps, and bursts of 8 at once. Each POST's
# answer must echo its number; a fetch that throws ('Failed to fetch') or a wrong answer is counted as lost.
SEND = """(async function (count, settle) {
  const lost = [], sleep = ms => new Promise(r => setTimeout(r, ms));
  async function one(i) {
    try {
      const r = await fetch('/api/click', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                           body: JSON.stringify({n: i, pad: 'x'.repeat(i % 7 * 300)})});
      const got = await r.json();
      if (r.status !== 200 || got.n !== i) lost.push(i + ': ' + r.status + ' ' + JSON.stringify(got));
    } catch (e) { lost.push(i + ': ' + e); }
  }
  await sleep(settle);
  let i = 0;
  while (i < count) {
    const round = i % 40;
    if (round < 15) { await one(i++); }
    else if (round < 25) { await sleep(i % 3 * 20); await one(i++); }
    else { const burst = []; for (let k = 0; k < 8 && i < count; k++) burst.push(one(i++)); await Promise.all(burst); }
  }
  return JSON.stringify(lost);
})"""

exe = P.browser()
if not exe:
    print('no headless chromium here: keep-alive check skipped')
    print('all ok')
    sys.exit(0)

tmp = Path(tempfile.mkdtemp(prefix='lab-keepalive-'))
os.environ['XDG_CACHE_HOME'] = str(tmp / 'cache')
try:
    page_dir = tmp / 'page'
    page_dir.mkdir()
    (page_dir / 'index.html').write_text('<!doctype html><html><body><h1>Clicks</h1></body></html>\n')
    seen = []

    def click(adapter, request):
        n = json.loads(request.body)['n']
        seen.append(n)
        return Answer.of_json({'n': n})

    page = Adapter(name='keepalive', page_dir=page_dir, answers={('POST', '/api/click'): click})
    srv = server.serve(page, port=0)
    try:
        pipe = P.Pipe(exe, str(tmp / 'profile'))
        try:
            pipe.open(390, 800)
            pipe.call('Network.enable')  # so a lost POST's network error can be told
            pipe.call('Page.navigate', url=f'http://127.0.0.1:{srv.server_address[1]}/?t={T}')
            pipe.wait_event('Page.loadEventFired')
            got = pipe.value(f'{SEND}({COUNT}, {SETTLE})')
            lost = json.loads(got) if got else ['no answer from the page']
            errors = sorted({e['params'].get('errorText', '') for e in pipe.events
                             if e.get('method') == 'Network.loadingFailed'})
            check(not lost, f'{COUNT} POSTs from the page: none fails',
                  f'{len(lost)} lost: {lost[:5]}; network errors: {errors}')
            check(sorted(seen) == list(range(COUNT)), 'the adapter got each POST once',
                  f'{len(seen)} got, {len(set(seen))} different')
        finally:
            pipe.close()
    finally:
        srv.stop()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

if FAILED:
    print(f'{len(FAILED)} failed')
    sys.exit(1)
print('all ok')
