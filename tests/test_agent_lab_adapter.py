"""F29: the lab of a lab. adapters/agent_lab serves the lab's own page (chat page, chat list, frame) on agent-runner's
adapter: its root addresses moved under /inner, fake answers to the inner lab's requests, the run page's requests
passed to agent-runner's adapter, and an edit to the lab's page files reloads it. Skips with a print when no
agent-runner checkout is here."""
import json
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chats as lab_chats  # noqa: E402
from lab import chat_style, server  # noqa: E402
from lab.adapter import Request, load  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def main() -> int:
    adapter = load(ROOT / 'adapters' / 'agent_lab')
    inner_addresses = type(adapter).page_html.__globals__['inner_addresses']
    check(adapter.name == 'agent-lab', 'the adapter loads')
    check(Path(adapter.page_dir).resolve() == (ROOT / 'lab').resolve(), "its page files are the lab's own (lab/)")
    watched = {p.name for p in adapter.watch()}
    check({'chat.html', 'chats.html'} <= watched, 'it watches chat.html and chats.html')
    try:
        runner = adapter.runner
        found = runner.found()
    except Exception as e:  # no agent-runner checkout
        found, why = False, e
    else:
        why = 'no agent-runner checkout'
    if not found:
        print(f'skip: the routes need agent-runner ({why})')
        return 1 if FAILED else 0

    page = adapter.answer(Request('GET', '/'))
    text = page.body.decode()
    check(page.type.startswith('text/html') and 'id="chat"' in text and 'id="chats"' in text,
          "/ is the inner lab chat's page, with its chat list")
    made = lab_chats.chats_html(runner.name, server.TOKEN, chat_style.style_file(runner))
    check(text == inner_addresses(made), "it is put together as the lab chat's own page is")
    check("'/lab/" not in text and '"/lab/' not in text, 'no root /lab/ address is left in it')
    check("'/inner/lab/chat/lines'" in text and "'/inner/lab/chats'" in text, 'its addresses go under /inner')
    check('src="/p/busy/?t=lab"' in text, "the inner frame shows the busy project's run page")

    lines = adapter.answer(Request('GET', '/inner/lab/chat/lines')).json()
    check(lines and lines[0]['who'] == 'person', 'the inner chat has example lines')
    check(adapter.answer(Request('GET', '/inner/lab/chats')).json()[0]['open'], 'the inner chat list is example data')
    said = adapter.answer(Request('POST', '/inner/lab/chat/say', body=json.dumps({'text': 'hi'}).encode()))
    check(said.json() == {'ok': True}, 'a message to the inner chat is taken')
    after = adapter.answer(Request('GET', '/inner/lab/chat/lines')).json()
    check(after[-2]['text'] == 'hi' and after[-1]['who'] == 'agent', 'and answered with a fixed line: no agent starts')
    tap = adapter.answer(Request('POST', '/inner/lab/chat/tap', body=b'{"path":"button#x","text":"X"}')).json()
    check('line' in tap, 'a tap gets a line')
    check(adapter.answer(Request('POST', '/inner/lab/chat/keep', body=b'{}')).status == 200, 'Keep it keeps nothing')
    check(adapter.answer(Request('GET', '/inner/lab/chat/variations')).json()['showing'] == 'original',
          'the variations are example data')
    check(adapter.answer(Request('GET', '/inner/lab/nope')).status == 404, 'an unknown inner route is 404')
    pr = adapter.answer(Request('GET', '/inner/lab/print')).body.decode()
    check(pr == server.page_print(runner), "the inner print is the run page's")
    check(adapter.answer(Request('GET', '/inner/lab/sleep.js')).status == 200, 'the inner sleep script is answered')
    run = adapter.answer(Request('GET', '/p/busy/'))
    check(run is not None and run.type.startswith('text/html'), "the run page is agent-runner's adapter's")
    snap = adapter.answer(Request('GET', '/p/busy/snapshot'))
    check(snap is not None and snap.status == 200, "the run page's requests go to agent-runner's adapter")

    # an edit to the page files (a chat worktree's copy) changes the print and the page
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / 'lab'
        shutil.copytree(ROOT / 'lab', copy, ignore=shutil.ignore_patterns('__pycache__'))
        adapter.page_dir = copy
        before = server.page_print(adapter)
        f = copy / 'chat.html'
        f.write_text(f.read_text(encoding='utf-8').replace('Ask for a change', 'Ask the inner lab'), encoding='utf-8')
        check(server.page_print(adapter) != before, 'editing chat.html changes the print: the inner lab reloads')
        check('Ask the inner lab' in adapter.answer(Request('GET', '/')).body.decode(),
              "the inner page is made from the edited chat.html")
        adapter.page_dir = ROOT / 'lab'

    # over HTTP, inside the outer lab chat: / is the inner lab, the outer chat's own routes stay its own
    chats = lab_chats.Chats(adapter, agent=['true'])
    srv, _ = lab_chats.serve(adapter, 0, '127.0.0.1', server.TOKEN, chats)
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        with urllib.request.urlopen(base + '/?t=lab', timeout=20) as r:
            check('/inner/lab/chat/lines' in r.read().decode(), 'the outer lab serves the inner lab at /')
        with urllib.request.urlopen(base + '/lab/chat/lines?t=lab', timeout=20) as r:
            check(json.loads(r.read()) == [], "the outer chat's lines are its own")
        with urllib.request.urlopen(base + '/inner/lab/chat/lines?t=lab', timeout=20) as r:
            check(json.loads(r.read())[0]['who'] == 'person', "the inner chat's lines are the example's")
    finally:
        srv.stop()
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
