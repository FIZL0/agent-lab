"""B5: a POST on a kept-alive connection is answered fast. The answer's headers and body used to go out in two
writes, and Nagle's wait for the delayed ACK held the body back ~40 ms each time."""
import http.client
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import server  # noqa: E402
from lab.adapter import Adapter, Answer  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
LIMIT = 0.020  # s, for each POST
COUNT = 50
FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


adapter = Adapter(name='latency', page_dir=HELLO / 'page', example=HELLO / 'hello.json',
                  answers={('POST', '/echo'): lambda a, r: Answer.of_json({'got': r.json()}, 200)})
srv = server.serve(adapter, port=0)
try:
    conn = http.client.HTTPConnection('127.0.0.1', srv.server_address[1], timeout=10)
    times, bad = [], []
    for i in range(COUNT + 1):  # the first one opens the connection and is not timed
        start = time.perf_counter()
        conn.request('POST', f'/echo?t={server.TOKEN}', body=b'{"n": %d}' % i,
                     headers={'Content-Type': 'application/json'})
        r = conn.getresponse()
        body = r.read()
        took = time.perf_counter() - start
        if r.status != 200 or b'"n": %d' % i not in body:
            bad.append((i, r.status, body[:80]))
        if i:
            times.append(took)
    conn.close()
    check(not bad, f'each POST gets its own answer back ({bad[:2]})')
    times.sort()
    print(f'     {COUNT} kept-alive POSTs: median {times[COUNT // 2] * 1000:.1f} ms, slowest {times[-1] * 1000:.1f} ms')
    check(times[-1] < LIMIT, f'each of {COUNT} kept-alive POSTs takes under {LIMIT * 1000:.0f} ms')
finally:
    srv.stop()

if FAILED:
    print(f'{len(FAILED)} failed')
    sys.exit(1)
print('all ok')
