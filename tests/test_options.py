"""F45: the options bar. An adapter declaring a 3-choice option and an on/off one: example() and answer() get the
chosen value, /lab/options reads and sets it, the page gets window.LAB_OPTIONS, and the frame carries the bar."""
import json
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import server  # noqa: E402
from lab.adapter import Adapter, Option, Request  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


with tempfile.TemporaryDirectory() as tmp:
    page = Path(tmp)
    (page / 'index.html').write_text('<html><head><title>p</title></head><body>p</body></html>')
    ad = Adapter(page_dir=page, name='forms',
                 example=lambda opts: {'form': opts['form'], 'dark': opts['dark']},
                 answers={'/form': lambda a, r: {'form': r.options['form']}},
                 options=[Option('form', ['full', 'lite', 'web']), Option('dark')])
    check(ad.picked == {'form': 'full', 'dark': False}, 'the defaults: the first choice, and off')
    check(ad.example() == {'form': 'full', 'dark': False}, 'example() gets the default values')
    ad.pick({'form': 'lite', 'nope': 1})
    check(ad.example()['form'] == 'lite', 'example() gets the chosen value')
    check(ad.answer(Request('GET', '/form')).json() == {'form': 'lite'}, 'answer() gets the chosen value')
    ad.pick({'form': 'bogus'})
    check(ad.picked['form'] == 'lite', 'a value not among the choices is refused')

    srv = server.serve(ad, port=0)
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    try:
        def get(path, data=None):
            req = urllib.request.Request(base + path, data=data, method='POST' if data is not None else 'GET',
                                         headers={'Sec-Fetch-Dest': 'iframe', 'Cookie': 'lab_frame=1'})
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.read().decode('utf-8')
        st = json.loads(get('/lab/options'))
        check([o['name'] for o in st['options']] == ['form', 'dark'] and st['options'][0]['choices'] == ['full', 'lite', 'web'],
              '/lab/options lists the options and their choices')
        st = json.loads(get('/lab/options', json.dumps({'form': 'web', 'dark': True}).encode()))
        check(st['picked'] == {'form': 'web', 'dark': True}, 'POST /lab/options picks the values')
        check(json.loads(get('/form')) == {'form': 'web'}, 'a page request is answered with the picked value')
        check('window.LAB_OPTIONS={"form": "web", "dark": true}' in get('/index.html'),
              'the page gets the picked values as window.LAB_OPTIONS')
        frame = get('/lab')
        check('id="opts"' in frame and "/lab/options" in frame and 'localStorage' in frame,
              'the frame carries the options bar, kept in the browser across restarts')
    finally:
        srv.stop()

    class Wrap(Adapter):  # like the chat's adapter: holds the project's as `inner`
        def __init__(self, inner):
            self.inner, self.page_dir = inner, inner.page_dir

        def answer(self, request):
            return self.inner.answer(request)
    srv = server.serve(Wrap(ad), port=0)
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{srv.server_address[1]}/lab/options', timeout=10) as r:
            check(len(json.loads(r.read())['options']) == 2, 'a wrapping adapter (the chat) shows the inner options')
        with urllib.request.urlopen(f'http://127.0.0.1:{srv.server_address[1]}/form', timeout=10) as r:
            check(json.loads(r.read()) == {'form': 'web'}, 'and its answers get the inner pick')
    finally:
        srv.stop()

    # the bar renders the 3-choice option: in a headless browser when there is one
    import shutil
    chrome = next((shutil.which(n) for n in ('chromium', 'chromium-browser', 'google-chrome') if shutil.which(n)), None)
    if not chrome:
        print('skip: no headless browser to render the bar')
    else:
        import subprocess
        ad.pick({'form': 'lite'})
        srv = server.serve(ad, port=0)
        try:
            out = subprocess.run([chrome, '--headless', '--disable-gpu', '--no-sandbox', '--virtual-time-budget=3000',
                                  '--dump-dom', f'http://127.0.0.1:{srv.server_address[1]}/lab'],
                                 capture_output=True, text=True, timeout=60).stdout
            check('data-opt="form"' in out and '<option value="1" selected' in out.replace('selected=""', 'selected')
                  and '>web</option>' in out, 'the bar renders the 3-choice option with the picked one selected')
        except subprocess.TimeoutExpired:
            print('skip: the headless browser did not answer')
        finally:
            srv.stop()

sys.exit(1 if FAILED else 0)
