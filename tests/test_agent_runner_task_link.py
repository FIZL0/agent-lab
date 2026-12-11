"""T4: a #task-ID link opens that task's sheet in agent-runner's run page, served by the lab on the busy example run.

    python3 tests/test_agent_runner_task_link.py   (skips with a print without agent-runner or headless chromium)

F16's headless screenshot could not show this: the example project's walkthrough card covered the page. Here the
walkthrough is turned off the way a person's Skip keeps it off (its per-browser 'ar-walk:<project>' key), then the
page is opened at #task-<a queued task>. The page must go to Work, open that task, fetch its words from the
adapter's /task answer and draw them. The shot goes to $LAB_SHOTS when set, else it is removed after a clean run.
"""
import base64
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from lab import server  # noqa: E402
from lab.adapter import Request, load  # noqa: E402
from test_shots import OVERFLOW_JS, Pipe, browser, png_size  # noqa: E402

FAILED = []
WIDTHS = {'phone': 390, 'wide': 1280}
# What the page shows, read in it: its view, the open task, the words it fetched, the open row's text, the walkthrough.
STATE_JS = """(function () {
  var walk = document.getElementById('walk'), id = %(id)s;
  var row = [].slice.call(document.querySelectorAll('[data-task]')).filter(function (x) {
    return x.dataset.task === id && x.getAttribute('aria-expanded') === 'true'; })[0];
  var note = row && row.parentNode.querySelector('.tasknote[data-k="text:' + id + '"]');
  var r = row && row.getBoundingClientRect();
  return JSON.stringify({view: S.view, open: S.taskOpen, words: S.tasks[id] || null,
    walk: !!walk && !walk.hidden, sheet: note ? note.innerText : null,
    shown: !!r && r.width > 0 && r.top >= 0 && r.bottom <= innerHeight});
})()"""
# Brings the open task's row to the top of the view, for a shot of its sheet.
SCROLL_JS = """[].slice.call(document.querySelectorAll('[data-task]')).filter(function (x) {
  return x.dataset.task === %(id)s && x.getAttribute('aria-expanded') === 'true'; }).forEach(function (x) {
  x.scrollIntoView({block: 'start'}); })"""
# Where the open task's row is now (its top in the view and the page's scroll), to wait for the scroll to settle.
ROW_AT_JS = """(function () {
  var row = [].slice.call(document.querySelectorAll('[data-task]')).filter(function (x) {
    return x.dataset.task === %(id)s && x.getAttribute('aria-expanded') === 'true'; })[0];
  return row ? Math.round(row.getBoundingClientRect().top) + '|' + Math.round(scrollY) : '';
})()"""
# Turns the walkthrough off as its Skip does, under the key the page itself reads (065-walk.js's walkState).
# It answers the key it set, or '' while the page does not know its project yet (no Home key, no snapshot).
WALK_OFF_JS = """(function () {
  var key = HKEY || (S.snap && S.snap.project) || '';
  if (key) localStorage.setItem(walkKey(key), JSON.stringify({off: true}));
  return key;
})()"""


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def title_of(words, task):
    """The task's title from its words' first line ('- [ ] **ID** title | files: ...'), at most 40 characters."""
    first = words.splitlines()[0] if words else ''
    title = re.sub(r'^\s*-\s*\[.\]\s*', '', first)
    title = re.sub(r'^\*\*' + re.escape(task) + r'\*\*\s*', '', title)
    return re.split(r'\s+\|\s+', title)[0][:40]


def look(exe, base, task, width, title):
    """(state the page reports, PNG bytes, overflow) of the page opened at #task-<task> with the walkthrough off.

    It waits on what the page does, not on fixed sleeps: for the open sheet to show `title` (its words come from a
    fetch after the first draw, then are drawn), and after the scroll for the row to stop moving."""
    with tempfile.TemporaryDirectory(prefix='lab-tasklink-profile-', ignore_cleanup_errors=True) as profile:
        pipe = Pipe(exe, profile)
        try:
            pipe.open(width)
            pipe.call('Page.navigate', url=base)  # the page's own origin first, to set its walkthrough key
            pipe.wait_event('Page.loadEventFired')
            key, deadline = '', time.monotonic() + 15
            while not key and time.monotonic() < deadline:  # until the page knows its project (Home key or snapshot)
                key = pipe.call('Runtime.evaluate', expression=WALK_OFF_JS, returnByValue=True)['result'].get('value')
                key or time.sleep(0.25)
            if not key:
                raise RuntimeError('the page never named its project, so its walkthrough could not be turned off')
            pipe.call('Page.navigate', url='about:blank')  # leave it, so the link below is a fresh load
            pipe.wait_event('Page.loadEventFired')
            pipe.call('Page.navigate', url=f'{base}#task-{task}')
            pipe.wait_event('Page.loadEventFired')
            state, deadline = {}, time.monotonic() + 30
            while time.monotonic() < deadline:  # until the words are fetched and the open sheet draws them
                said = pipe.call('Runtime.evaluate', expression=STATE_JS % {'id': json.dumps(task)},
                                 returnByValue=True)['result'].get('value')
                state = json.loads(said) if said else {}
                if (state.get('words') or {}).get('text') and title and title in (state.get('sheet') or ''):
                    break
                time.sleep(0.1)
            scroll, inner, past = pipe.call('Runtime.evaluate', expression=OVERFLOW_JS,
                                            returnByValue=True)['result']['value'].split('|', 2)
            pngs = [base64.b64decode(pipe.call('Page.captureScreenshot', format='png')['data'])]
            pipe.call('Runtime.evaluate', expression=SCROLL_JS % {'id': json.dumps(task)})  # a second shot at the sheet
            at, same, deadline = None, 0, time.monotonic() + 15
            while same < 3 and time.monotonic() < deadline:  # until the row reads the same place three times running
                now = pipe.call('Runtime.evaluate', expression=ROW_AT_JS % {'id': json.dumps(task)},
                                returnByValue=True)['result'].get('value')
                same = same + 1 if now and now == at else 0
                at = now
                time.sleep(0.05)
            pngs.append(base64.b64decode(pipe.call('Page.captureScreenshot', format='png')['data']))
            return state, pngs, (int(scroll), int(inner), [x for x in past.split(';') if x])
        finally:
            pipe.close()


def main() -> None:
    exe = browser()
    if not exe:
        print('no headless chromium here: task link check skipped')
        return
    adapter = load(ROOT / 'adapters' / 'agent_runner')
    if not adapter.found():
        print(f'no agent-runner checkout at {adapter.checkout}: task link check skipped')
        return
    busy = adapter.example()
    running = {s.get('task') for s in busy['sessions']}
    task = next((q['id'] for q in busy['queue'] if q['id'] not in running), None)  # one in Up next, not in a slot
    check(task is not None, 'the busy example run has a queued task no slot holds')
    if task is None:
        return
    got = adapter.answer(Request('GET', f'/task/{task}'))
    want = json.loads(got.body).get('text') if got else None
    want_title = title_of(want or '', task)
    keep = os.environ.get('LAB_SHOTS')
    out_dir = Path(keep) if keep else Path(tempfile.mkdtemp(prefix='lab-tasklink-'))
    out_dir.mkdir(parents=True, exist_ok=True)
    srv = server.serve(adapter, port=0)
    try:
        # the busy example project's run page (the lab's root is Runner Home's All projects)
        base = f'http://127.0.0.1:{srv.server_address[1]}/p/busy/?t={server.TOKEN}'
        for name, width in WIDTHS.items():
            try:
                state, data, (scroll, inner, past) = look(exe, base, task, width, want_title)
            except Exception as e:  # noqa: BLE001 - any failure to open the page is this check's failure
                check(False, f'{name}: page opened at #task-{task}', f'{type(e).__name__}: {e}')
                continue
            png = out_dir / f'task-link-{name}.png'
            png.write_bytes(data[0])
            (out_dir / f'task-link-{name}-sheet.png').write_bytes(data[1])
            size = png_size(data[0])
            check(size is not None and size[0] == width, f'{name}: {png} is {width} px wide (got {size})')
            check(not state.get('walk'), f'{name}: no walkthrough card over the page')
            check(state.get('view') == 'plan', f'{name}: the link opens Work (view {state.get("view")!r})')
            check(task in (state.get('open') or {}).values(), f'{name}: task {task} is the open one',
                  state.get('open'))
            words = (state.get('words') or {}).get('text') or ''
            check(bool(words) and words == want, f'{name}: its words are the adapter\'s /task answer',
                  f'got {words[:200]!r}, want {str(want)[:200]!r}')
            title = title_of(words, task)  # its title, without the line's markdown and fields
            check(bool(title) and title in (state.get('sheet') or ''), f'{name}: the open sheet shows them',
                  f'looked for {title!r} in {state.get("sheet")!r}')
            print(f'note {name}: the open task is {"" if state.get("shown") else "not "}in view without a scroll')
            check(scroll <= inner and not past, f'{name}: nothing past the right edge (page {scroll} px in {inner} px)',
                  'past the edge: ' + ', '.join(past))
    finally:
        srv.stop()
    if keep:
        return
    if FAILED:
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
