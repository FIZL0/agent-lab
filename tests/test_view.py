"""F3: the chat's agent sees the person's screen (lab/view.py): a screenshot and a recording of a tapped action at the
person's width and state, and a page edit reloads the person's frame.

    python3 tests/test_view.py   (the browser checks skip with a print when no headless chromium is installed)

The page is a small one made here: a task list whose close button keeps the main thread busy for 300 ms (a stutter
the recording must catch), a link that changes the address's #, and a button that opens a sheet only the script
knows about (what --replay brings back). The person's browser is a second headless chromium on the lab chat page.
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

from lab import chat, view  # noqa: E402
from lab.adapter import Adapter, Request  # noqa: E402

FAILED = []
PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>tasks</title><style>body{font:16px system-ui;margin:0}li{padding:12px;transition:opacity .3s}
.sheet #sheet{display:block}#sheet{display:none;position:fixed;inset:40% 0 0;background:#ccd}</style></head><body>
<h1>Tasks</h1><a id="two-link" href="#two">two</a><button id="open">open sheet</button>
<ul id="tasks"><li id="t1">one <button class="close">close</button></li>
<li id="t2">two <button class="close">close</button></li><li id="t3">three <button class="close">close</button></li></ul>
<div id="sheet">a sheet</div><p id="mark">MARK</p>
<script>
document.getElementById('open').onclick=()=>document.body.classList.add('sheet');
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>{const t=performance.now();
 while(performance.now()-t<300){}  /* the stutter: the main thread is busy */
 b.parentElement.remove();});
</script></body></html>"""


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read()


def until(fn, seconds=10.0):
    """fn()'s value once it is true, or its last value after `seconds`."""
    deadline = time.monotonic() + seconds
    while True:
        got = fn()
        if got or time.monotonic() > deadline:
            return got
        time.sleep(0.2)


def no_browser_checks(tmp: Path) -> None:
    s = view.Screen()
    check(s.get()['seen'] is False and s.get()['width'] == 390, 'no report yet: the phone screen, not seen')
    got = s.set({'layout': 'tablet', 'width': 820.4, 'height': 700, 'path': '/?t=lab#two', 'scroll': [0, 120],
                 'dark': 1, 'clicks': ['#open'], 'other': 'dropped'})
    check(got['seen'] and got['width'] == 820 and got['dark'] is True and 'other' not in got,
          'a report is kept, its numbers made whole', got)
    for bad in ({'width': 'wide'}, {'width': 20}, {'scroll': 'x'}):
        try:
            s.set(bad)
            check(False, f'a bad report is refused: {bad}')
        except ValueError:
            check(True, f'a bad report is refused: {bad}')
    check(s.set({'path': 'http://elsewhere/'})['path'] == '/', 'a path that is not the lab page becomes /')
    check(view.page_url('http://h:1', 'tok', '/x?a=1&t=lab#two') == 'http://h:1/x?a=1&t=tok#two',
          "the view's address keeps the path and # and takes its own token")
    check(view.lab_base('http://h:1/lab/chat?t=k') == ('http://h:1', 'k') and view.lab_base('h:2') == ('http://h:2', 'lab'),
          'the lab address and token are read from any lab URL')
    line = view.screen_line(s.set({'layout': 'tablet', 'width': 820, 'height': 700, 'path': '/#two',
                                   'clicks': ['#open']}))
    check('/#two' in line and 'tablet' in line and '820x700' in line and '`#open`' in line,
          "the prompt's line says the person's page, layout, size and clicks", line)

    page = tmp / 'unit' / 'page'
    page.mkdir(parents=True)
    (page / 'index.html').write_text(PAGE, encoding='utf-8')
    inner = Adapter(page_dir=page, answers={'/hello': {'x': 1}}, name='tasks')
    a = view.ViewAdapter(inner)
    check(a.answer(Request('GET', '/hello')).json() == {'x': 1}, "the project's answers still come through")
    check(a.answer(Request('POST', '/lab/view/screen', body=b'[1]')).status == 400, 'a report that is no object: 400')
    a.answer(Request('POST', '/lab/view/screen', body=json.dumps({'width': 500, 'height': 600}).encode()))
    check(a.answer(Request('GET', '/lab/view/screen')).json()['width'] == 500, 'GET /lab/view/screen gives the report')
    check(b'/lab/view/screen' in a.answer(Request('GET', '/lab/view.js')).body, '/lab/view.js is served')

    srv, c = chat.serve(inner, chat=chat.Chat(inner, root=tmp / 'unit', agent=['true']))
    try:
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        html = get(f'{base}/lab/chat?t=lab').decode()
        check(html.rstrip().endswith('labUrl("/lab/view.js")+\'"><\\/script>\')</script></body></html>'),
              'the lab chat page loads view.js last (through labUrl, B15)')
        req = urllib.request.Request(f'{base}/lab/view/screen?t=lab', method='POST', data=json.dumps(
            {'layout': 'wide', 'width': 1280, 'height': 800, 'path': '/#t3'}).encode())
        get(req)
        p = c.prompt('fix the stutter', [])
        check('python3 -m lab.view ' + c.url in p and 'record --tap' in p and '--replay' in p
              and '/#t3 at the wide layout' in p,
              "the agent's prompt has the person's screen and the view's commands", p)
    finally:
        srv.stop()
    r = subprocess.run([sys.executable, '-m', 'lab.view', 'http://127.0.0.1:9', 'shot', '--swipe', '1,2,3'],
                       cwd=ROOT, capture_output=True, text=True, timeout=60)
    check(r.returncode == 2 and '--swipe takes' in r.stderr, 'a --swipe without four numbers is refused', r.stderr)


def browser_checks(exe: str, tmp: Path) -> None:
    root = tmp / 'proj'
    page = root / 'page'
    page.mkdir(parents=True)
    (page / 'index.html').write_text(PAGE, encoding='utf-8')
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=lab', '-c', 'user.email=lab@example.invalid',
                                                 'commit', '-q', '-m', 'page']):
        subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
    adapter = Adapter(page_dir=page, name='tasks')
    adapter.chat_dir = lambda _root: tmp / 'labs'  # the lab worktree goes in the test's folder
    srv, c = chat.serve(adapter, chat=chat.Chat(adapter, root=root, agent=['true']))
    wt = c.make_worktree()  # as the chat does before the agent's first turn: the lab now shows the worktree's page
    check(Path(adapter.page_dir) == wt / 'page', "the lab shows the lab worktree's page", adapter.page_dir)
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    person = view.Browser(exe)
    try:
        person.open(1280, 900)
        person.go(f'{base}/lab/chat?t=lab')
        person.js("document.querySelector('[data-w=tablet]').click()")
        person.js("document.getElementById('f').contentWindow.location.hash='#two'")
        person.js("document.getElementById('f').contentDocument.getElementById('open').click()")
        screen = until(lambda: (lambda s: s if s['width'] == 820 and s['path'].endswith('#two') and s['clicks']
                                else None)(json.loads(get(f'{base}/lab/view/screen?t=lab'))))
        check(bool(screen) and screen['layout'] == 'tablet' and screen['clicks'] == ['#open'],
              "the person's frame reports its layout, width, # and clicks", screen)
        if not screen:
            return
        # a screenshot at the person's width, from the command line as the agent runs it
        out = tmp / 'shot.png'
        r = subprocess.run([sys.executable, '-m', 'lab.view', c.url, 'shot', '--out', str(out)], cwd=ROOT,
                           capture_output=True, text=True, timeout=120)
        size = view.png_size(out.read_bytes()) if out.is_file() else None
        check(r.returncode == 0 and size == (820, screen['height']),
              f"`lab.view shot` writes a PNG of the person's screen, 820 x {screen['height']} (got {size})",
              r.stdout + r.stderr)
        # the person's script-only state comes back with --replay, and a tap first
        with view.Browser(exe) as b:
            view.open_screen(b, base, 'lab', screen, replay=True)
            check(b.js("document.body.classList.contains('sheet') && location.hash") == '#two',
                  "--replay opens the person's sheet on the same address")
        tapped = view.shot(c.url, str(tmp / 'tapped.png'), taps=['#t1 .close'], exe=exe)
        check(tapped['width'] == 820 and Path(tapped['file']).is_file(), 'a shot after a tap', tapped)
        # a recording of a tapped action: the close's stutter shows as a long frame
        rec = view.record(c.url, '#t2 .close', seconds=1.2, out=str(tmp / 'rec'), exe=exe)
        files = [Path(f['file']) for f in rec['frames']]
        check(len(files) >= 2 and all(f.is_file() and f.stat().st_size > 0 for f in files),
              f"the recording keeps the painted frames ({len(files)})", rec['frames'][:3])
        check(len(files) >= 2 and files[0].read_bytes() != files[-1].read_bytes(),
              'the first and last frames differ (the task closed)')
        longest = rec['longest'] or {}
        check(longest.get('ms', 0) >= 250 and -50 <= longest.get('at', -999) <= 300,
              f"the 300 ms stutter is the longest frame, at the tap (got {longest})")
        check(len(rec['look']) == 2 and all(Path(f).is_file() for f in rec['look']),
              'the frames before and after the stutter are named to look at', rec['look'])
        check((tmp / 'rec' / 'record.json').is_file() and 'longest frame' in view.record_lines(rec),
              'the recording is written down and said in lines', view.record_lines(rec))
        r = subprocess.run([sys.executable, '-m', 'lab.view', c.url, 'record', '--tap', '#t3 .close', '--seconds', '0.6',
                            '--out', str(tmp / 'rec2')], cwd=ROOT, capture_output=True, text=True, timeout=120)
        check(r.returncode == 0 and 'longest frame' in r.stdout and 'look at:' in r.stdout,
              '`lab.view record --tap` prints the frames and the long ones', r.stdout + r.stderr)
        # an edit to the page reloads the person's frame
        # mid-reload the frame has no document or body for a moment: read it as empty then
        frame_text = "((document.getElementById('f').contentDocument||{}).body||{}).innerText||''"
        check('MARK' in (person.js(frame_text) or ''), "the person's frame shows the page before the edit")
        (wt / 'page' / 'index.html').write_text(PAGE.replace('MARK', 'EDITED'), encoding='utf-8')
        got = until(lambda: 'EDITED' in (person.js(frame_text) or ''), 10)
        check(bool(got), "an edit in the lab worktree reloads the person's frame within 10 s", person.js(frame_text))
        after = view.shot(c.url, str(tmp / 'after.png'), exe=exe)
        check(after['width'] == 820, "the view shows the edited page at the person's width after the reload")
        # F42: at the phone frame, a mouse drag that starts beside the phone and comes onto it is a swipe from its edge
        person.js("document.querySelector('[data-w=phone]').click()")
        live = until(lambda: person.js("(()=>{try{const t=document.getElementById('f').contentDocument.labTouch;"
                                       "return !!(t&&t.live&&t.live());}catch(e){return false;}})()"), 10)
        check(bool(live), 'the phone frame fakes touch')
        person.js("(()=>{const w=document.getElementById('f').contentWindow;w.__sw=[];"
                  "for(const t of ['touchstart','touchmove','touchend'])w.addEventListener(t,"
                  "e=>w.__sw.push([t,Math.round((e.changedTouches[0]||{}).clientX||0)]),true);})()")
        r = json.loads(person.js("JSON.stringify(document.getElementById('f').getBoundingClientRect())"))
        y = r['top'] + r['height'] / 2
        person.swipe(r['left'] - 40, y, r['left'] + 150, y, 300)
        person.pump(0.3)
        seen = json.loads(person.js("JSON.stringify(document.getElementById('f').contentWindow.__sw)") or '[]')
        kinds = [k for k, _ in seen]
        check(kinds[:1] == ['touchstart'] and 'touchmove' in kinds and kinds[-1:] == ['touchend']
              and seen[0][1] <= 1 and max(x for _, x in seen) > 100,
              'a drag from beside the phone reaches the page as a touch from its left edge', seen)
    finally:
        person.close()
        srv.stop()


LIVE_STUB = """
const els={};function el(id){return els[id]||(els[id]={id,hidden:false,textContent:'',dataset:{},
 classList:{s:new Set(),toggle(c,v){v?this.s.add(c):this.s.delete(c)}}});}
const reloads=[];
const document={getElementById:el,querySelectorAll:()=>[]};
{const e=el('f');e.style={};e.dataset.src='/';e.contentWindow={location:{reload:()=>reloads.push(1)}};}
const window={};const localStorage=JSON.parse(process.argv[1]||'{}');
let print='a',editing='0';const timers=[];
async function fetch(u){return {text:async()=>u==='/lab/print'?print:editing};}
function setTimeout(fn){timers.push(fn);}
async function tick(){const fn=timers.shift();if(fn)await fn();}
"""
LIVE_RUN = """
(async()=>{await tick0;
 const out={liveText:el('live').textContent};
 editing='1';await tick();out.editing=el('said').textContent;
 print='b';editing='0';await tick();out.reloads=reloads.length;out.said=el('said').textContent;
 out.nowHidden=el('now').hidden;if(!el('now').hidden)el('now').onclick();out.reloads2=reloads.length;
 console.log(JSON.stringify(out));})();
"""


def live_checks() -> None:
    """F46: the frame's Live switch: its markup, the off state holding the reload, and the agent-editing status."""
    import shutil
    from lab import server
    html = server.frame_html('t')
    check('id="live"' in html and 'id="now" hidden' in html, 'the frame bar has the Live switch and a hidden reload-now')
    node = shutil.which('node')
    if not node:
        print('no node here: the Live switch script checks skipped')
        return
    js = server.FRAME.split('<script>', 1)[1].split('</script>', 1)[0].replace('__WIDTHS__', '{"phone":390}')
    js = js.replace('\nlook();', '\nconst tick0=look();')
    prog = LIVE_STUB + js + LIVE_RUN
    for store, want_reload in (('{}', 1), ('{"labLive":"off"}', 0)):
        r = subprocess.run([node, '-e', prog, store], capture_output=True, text=True, timeout=30)
        try:
            out = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, f'the Live script runs ({store})', r.stderr)
            continue
        check(out['editing'] == 'agent editing\u2026', f'agent editing… shows while the edit is held ({store})', out)
        check(out['reloads'] == want_reload, f'a change reloads only when live is on ({store})', out)
        if want_reload:
            check(out['liveText'] == 'live' and out['said'].startswith('reloaded '), 'live on: reloaded HH:MM', out)
        else:
            check(out['liveText'] == 'live off' and out['said'] == 'changes waiting' and not out['nowHidden']
                  and out['reloads2'] == 1, 'live off: changes waiting, reload now reloads', out)


def main() -> None:
    live_checks()
    with tempfile.TemporaryDirectory(prefix='lab-view-test-', ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        no_browser_checks(tmp)
        exe = view.browser()
        if not exe:
            print('no headless chromium here: the view browser checks skipped')
            return
        browser_checks(exe, tmp)


if __name__ == '__main__':
    main()
    if FAILED:
        print(f'{len(FAILED)} failed')
        sys.exit(1)
    print('all ok')
