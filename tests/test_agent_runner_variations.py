"""T37: Compare (a variation beside the original) on agent-runner's run page, whose adapter joins the page from its parts
(agent_runner/web_page.html and agent_runner/page/*). F13 only tried the hello page, served file by file.

A small stand-in checkout of agent-runner (a frame and two parts) and a stand-in agent that recolours one part keep it
off the real checkout and off any model. It passes when a variation's address (/lab/chat/variation/A/, what Compare
opens) serves the run page joined from that variation's own parts, the original's address the original's, and the
person's frame (/p/busy/) stays as it was.
"""
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'adapters' / 'agent_runner'))

from lab import chat as C, server, variations as V  # noqa: E402
from adapter import AgentRunnerAdapter  # noqa: E402

T = server.TOKEN
FAILED = []
FRAME = ('<!doctype html><html><head><style>\n/*PAGE_PARTS:css*/\n</style><script>var p="/*PAGE_PRINT*/";</script>'
         '</head><body><h1 id="top">Run</h1><script>\n/*PAGE_PARTS:logic*/\n/*PAGE_PARTS:js*/\n</script></body></html>\n')
AGENT = [sys.executable, '-c',
         'import re, sys; n = re.search(r"This is variation (\\w+)", sys.argv[-1]).group(1); '
         'p = "agent_runner/page/010-shared.css"; t = open(p).read(); '
         'open(p, "w").write(t.replace("color:black", "color:var-" + n)); print("made " + n)']


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def get(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read().decode('utf-8')


def until(test, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if test():
            return True
        time.sleep(0.05)
    return test()


with tempfile.TemporaryDirectory(prefix='lab-ar-variations-', ignore_cleanup_errors=True) as tmp:
    co = Path(tmp) / 'agent-runner'
    (co / 'agent_runner' / 'page').mkdir(parents=True)
    (co / 'agent_runner' / 'web_page.html').write_text(FRAME)
    (co / 'agent_runner' / 'page' / '010-shared.css').write_text('h1{color:black}\n')
    (co / 'agent_runner' / 'page' / '010-shared.js').write_text('var shared=1;\n')
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'b']):
        subprocess.run(['git', *args], cwd=co, check=True, capture_output=True)
    ad = AgentRunnerAdapter(checkout=co)
    ad._themes = ''  # no agent-runner code to run in the stand-in checkout
    srv, chat, vs = V.serve(ad, port=0, chat=C.Chat(ad, agent=AGENT), count=2)
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        vs.make('how could we make the heading look better', wait=True)
        check(until(lambda: len(vs.state()['items']) == 2 and not vs.state()['busy']), 'two variations are made')
        a = get(f'{base}/lab/chat/variation/A/?t={T}')
        b = get(f'{base}/lab/chat/variation/B/?t={T}')
        o = get(f'{base}/lab/chat/variation/original/?t={T}')
        check('id="top"' in a and 'color:var-A' in a and 'var shared=1' in a,
              "Compare's A is the run page joined from A's own parts")
        check('color:var-B' in b and 'color:var-A' not in b, "B's address shows B's parts, not A's")
        check('color:black' in o and 'color:var-' not in o, "the original's address shows the original's parts")
        frame = get(f'{base}/p/busy/?t={T}')
        a_run = get(f'{base}/lab/chat/variation/A/p/busy/?t={T}')
        check('color:var-A' in a_run and '/*HOME_PAGE*/' not in a_run,
              "Compare at the frame's path (/p/busy/) shows A's run page there")
        js = (ROOT / 'lab' / 'variations.js').read_text()
        check("l.pathname.slice(1)+l.hash" in js, "Compare opens the variation at the frame's own path")
        check('color:black' in frame and 'color:var-' not in frame, "the person's frame keeps the original")
        snap = json.loads(get(f'{base}/lab/chat/variation/A/snapshot?t={T}'))
        check(isinstance(snap, dict) and 'page' in snap, "the variation's page still gets the adapter's answers")
    finally:
        srv.shutdown()
        vs.drop()

if FAILED:
    print(f'{len(FAILED)} failed')
    sys.exit(1)
print('all passed')
