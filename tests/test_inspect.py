"""F14: the inspect picker of the lab chat (lab/inspect_pick.py, lab/inspect_pick.js): with Pick on, hovering the page
in the lab frame outlines the element with its size; a click picks it, the chat shows it as a chip ("the Needs you
card"), and the agent's next prompt gets its selector, its styles and a crop screenshot.

    python3 tests/test_inspect.py   (the browser part skips with a print when no headless chromium is installed)
"""
import base64
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat as C  # noqa: E402
from lab import inspect_pick as P  # noqa: E402
from lab import server  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

T = server.TOKEN
FAILED = []


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def until(test, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if test():
            return True
        time.sleep(0.1)
    return test()


def png_size(data: bytes):
    if len(data) < 24 or data[:8] != b'\x89PNG\r\n\x1a\n':
        return None
    return struct.unpack('>II', data[16:24])


# --- the chip's words
check(P.chip_name({'label': 'Needs you', 'tag': 'section', 'classes': ['card']}) == 'the Needs you card',
      'a section with class card and heading Needs you is "the Needs you card"')
check(P.chip_name({'label': 'Send', 'tag': 'button'}) == 'the Send button', 'a button by its words')
check(P.chip_name({'label': 'Save button', 'tag': 'button'}) == 'the Save button', 'the kind is not said twice')
check(P.chip_name({'tag': 'h1'}) == 'the heading', 'with no words, the kind alone')
check(P.chip_name({'tag': 'div', 'role': 'dialog', 'label': 'Settings'}) == 'the Settings dialog', 'a role names it')
check(P.chip_name({'tag': 'blink'}) == 'the part', 'an unknown tag is a part')
check(P.kind({'tag': 'div', 'classes': ['run-card']}) == 'card' and P.kind({'tag': 'div', 'classes': ['taskCards']}) ==
      'card', 'a class word names the kind (run-card, taskCards)')
check([P.kind({'tag': 'div', 'classes': [c]}) for c in ('tablet', 'arrow', 'subtitle', 'sidebar')] == ['part'] * 4,
      'a word only inside a class name does not (tablet, arrow, subtitle, sidebar)')
check(len(P.chip_name({'label': 'x' * 90, 'tag': 'p'})) < 60, 'a long label is cut')
check(P.page_url('http://127.0.0.1:9/lab?t=a%20b') == 'http://127.0.0.1:9/?t=a%20b', "the page's URL from the lab's")
d = P.detail({'selector': 'main > section.card:nth-of-type(2)', 'rect': {'x': 1, 'y': 2, 'w': 30, 'h': 20},
              'width': 390, 'styles': {'color': 'rgb(1, 2, 3)', 'padding': '24px'}}, 'the Needs you card', '/x.png')
check('`main > section.card:nth-of-type(2)`' in d and '30x20 px at 1,2' in d and '390 px wide' in d and
      'color: rgb(1, 2, 3); padding: 24px' in d and '/x.png' in d, 'the agent gets selector, box, styles and crop', d)
check('no crop screenshot: why' in P.detail({}, 'the part', '', 'why'), 'with no crop, the agent is told why')

tmp = Path(tempfile.mkdtemp(prefix='lab-inspect-'))
os.environ['XDG_CACHE_HOME'] = str(tmp / 'cache')
try:
    page_dir = tmp / 'page'
    page_dir.mkdir()
    (page_dir / 'index.html').write_text(
        '<!doctype html><html><head><style>body{margin:0;font:16px sans-serif}'
        '.card{margin:40px 20px;padding:24px;border-radius:12px;background:#f4e9e1;color:#222}</style></head><body>'
        '<main><section class="card"><h2>Other</h2></section>'
        '<section class="card" id="needs"><h2>Needs you</h2><p>Two tasks wait for you</p></section></main>'
        '<script>document.addEventListener("click",()=>fetch("/clicked"))</script></body></html>\n')
    clicked = []
    page = Adapter(name='inspect', page_dir=page_dir, answers={'/clicked': lambda a, r: clicked.append(1) or {}})

    # --- the route, with a fake crop: the chip lands in the chat and the detail waits for the agent's next turn
    shots = []

    def fake(url, p, out):
        shots.append((url, p.get('selector')))
        check(chat.lines and chat.lines[-1]['who'] == 'pick' and 'still being taken' in chat.prompt('x'),
              'the chip shows before the crop is taken, and a turn sent meanwhile gets its coming path')
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b'\x89PNG\r\n\x1a\n')
        return ''

    chat = C.Chat(page, root=tmp, agent=['true'])
    chat.url = 'http://127.0.0.1:1/lab?t=lab'
    got = P.pick(chat, {'selector': 'section#needs', 'tag': 'section', 'classes': ['card'], 'label': 'Needs you'},
                 shoot=fake)
    check(got['chip'] == 'the Needs you card' and chat.lines[-1] == {**chat.lines[-1], 'who': 'pick',
                                                                       'text': 'the Needs you card'},
          'a pick adds the chip line to the chat')
    check(shots == [('http://127.0.0.1:1/?t=lab', 'section#needs')], 'the crop is asked of the page, by selector')
    check(Path(got['crop']).is_file() and got['crop'] in chat.prompt('make it nicer'),
          "the crop's path goes in the agent's prompt", chat.prompt('x'))
    check('`section#needs`' in chat.prompt('x') and 'Picked the Needs you card' in chat.prompt('x'),
          "the selector and the chip go in the agent's prompt")
    got = P.pick(chat, {'tag': 'p'}, shoot=lambda u, p, o: 'no headless chromium on this machine')
    check(got['crop'] == '' and 'no crop screenshot: no headless chromium' in chat.prompt('x'),
          'with no crop the chip still lands and the prompt says why')
    check('id="pickb"' not in C.chat_html('x') and "pb.id='pickb'" in C.chat_html('x'),
          'the chat page carries the picker')

    srv, chat = C.serve(page, port=0, chat=C.Chat(page, root=tmp, agent=['true']))
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    try:
        req = urllib.request.Request(f'{base}/lab/chat/pick?t={T}', data=b'[1]',
                                     headers={'Content-Type': 'application/json'})
        try:
            urllib.request.urlopen(req, timeout=10)
            check(False, 'a pick that is not a JSON object is refused')
        except urllib.error.HTTPError as e:
            check(e.code == 400, 'a pick that is not a JSON object is refused')

        # --- in chromium: hover outlines with the size, a click picks; the crop is a real one
        exe = P.browser()
        if not exe:
            print('skip the browser pick check: no headless chromium here')
        else:
            profile = tmp / 'profile'
            pipe = P.Pipe(exe, str(profile))
            try:
                pipe.open(1280, 900)
                pipe.call('Page.navigate', url=f'{base}/lab/chat?t={T}')
                pipe.wait_event('Page.loadEventFired')
                F = 'document.getElementById("f")'
                ready = until(lambda: pipe.value(f'!!{F}.contentDocument.querySelector("#needs")'), 20)
                check(ready, 'the page opened in the lab frame')
                pos = json.loads(pipe.value(
                    f'(function(){{const f={F}.getBoundingClientRect(),'
                    f'c={F}.contentDocument.querySelector("#needs").getBoundingClientRect(),'
                    f'h={F}.contentDocument.querySelector("#needs h2").getBoundingClientRect();'
                    'return JSON.stringify({x:f.x+c.x+6,y:f.y+c.y+6,w:c.width,h:c.height,'
                    'hx:f.x+h.x+10,hy:f.y+h.y+h.height/2})})()'))

                def move(x, y):
                    pipe.call('Input.dispatchMouseEvent', type='mouseMoved', x=x, y=y)
                    time.sleep(0.2)

                BOX = f'{F}.contentDocument.getElementById("lab-pick-box")'
                move(pos['x'], pos['y'])
                check(not pipe.value(f'!!{BOX}&&{BOX}.style.display!=="none"'), 'with Pick off, hovering outlines nothing')
                pipe.value('document.getElementById("pickb").click()')
                check(pipe.value('document.getElementById("pickb").classList.contains("on")'), 'Pick switches on')
                move(pos['hx'], pos['hy'])  # over the heading first, then the card's own padding
                check('h2' in (pipe.value(f'{F}.contentDocument.getElementById("lab-pick-size").textContent') or ''),
                      'hovering the heading outlines the heading')
                move(pos['x'], pos['y'])
                outline = json.loads(pipe.value(
                    f'(function(){{const b={BOX},r=b.getBoundingClientRect();return JSON.stringify({{shown:'
                    f'b.style.display,w:Math.round(r.width),h:Math.round(r.height),'
                    f'size:{F}.contentDocument.getElementById("lab-pick-size").textContent}})}})()'))
                check(outline['shown'] == 'block' and outline['w'] == round(pos['w']) and
                      outline['h'] == round(pos['h']), 'hovering the card outlines the card', outline)
                check(outline['size'] == f'section#needs.card  {round(pos["w"])} × {round(pos["h"])}',
                      'the outline shows the element and its size', outline['size'])
                move(5, 5)  # out of the frame, onto the lab's bar
                check(pipe.value(f'{BOX}.style.display') == 'none', 'leaving the frame hides the outline')
                move(pos['x'], pos['y'])
                if os.environ.get('LAB_SHOTS'):  # the hover outline, to look at
                    out = Path(os.environ['LAB_SHOTS']) / 'inspect-hover.png'
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(base64.b64decode(pipe.call('Page.captureScreenshot', format='png')['data']))
                    print(f'     hover shot: {out}')
                n = len(clicked)
                for kind in ('mousePressed', 'mouseReleased'):
                    pipe.call('Input.dispatchMouseEvent', type=kind, x=pos['x'], y=pos['y'], button='left',
                              clickCount=1)
                check(until(lambda: any(ln['who'] == 'pick' for ln in chat.lines), 40), 'a click picks the element')
                chips = [ln['text'] for ln in chat.lines if ln['who'] == 'pick']
                check(chips == ['the Needs you card'], f'the chat shows the chip: {chips}')
                time.sleep(0.3)
                check(len(clicked) == n, 'the click went to the picker, not to the page')
                check(not pipe.value('document.getElementById("pickb").classList.contains("on")') and
                      pipe.value(f'{BOX}.style.display') == 'none', 'after a pick the picker is off and the outline gone')
                shown = until(lambda: pipe.value(
                    'Array.from(document.querySelectorAll("#lines .pick")).map(p=>p.textContent).join()')
                    == 'the Needs you card', 5)
                check(shown, 'the chip is drawn in the chat sidebar')
                if os.environ.get('LAB_SHOTS'):  # the chip in the chat, to look at
                    out = Path(os.environ['LAB_SHOTS']) / 'inspect-chip.png'
                    out.write_bytes(base64.b64decode(pipe.call('Page.captureScreenshot', format='png')['data']))
                    print(f'     chip shot: {out}')
                check(until(lambda: 'still being taken' not in chat.prompt('x'), 40), 'the crop is taken')
                said = chat.prompt('make it look better')
                check('selector `section#needs`' in said and 'background-color: rgb(244, 233, 225)' in said and
                      'border-radius: 12px' in said, "the agent gets the element's selector and styles", said)
                crop = said.split('crop screenshot: ', 1)[-1].split(' ', 1)[0]
                data = Path(crop).read_bytes() if crop.endswith('.png') and Path(crop).is_file() else b''
                size = png_size(data)
                check(size is not None and abs(size[0] - (round(pos['w']) + 2 * P.PAD)) <= 1 and
                      abs(size[1] - (round(pos['h']) + 2 * P.PAD)) <= 1,
                      f'the agent gets a crop of just the card ({size}, card {pos["w"]}x{pos["h"]})', said)
                pipe.value('document.getElementById("pickb").click()')
                pipe.value('document.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape"}))')
                check(not pipe.value('document.getElementById("pickb").classList.contains("on")'), 'Esc stops picking')
                pipe.value('document.getElementById("pickb").click();document.getElementById("tapb").click()')
                check(pipe.value('document.getElementById("tapb").classList.contains("on")&&'
                                 '!document.getElementById("pickb").classList.contains("on")'),
                      'turning Tap on turns Pick off')
                pipe.value('document.getElementById("pickb").click()')
                check(pipe.value('!document.getElementById("tapb").classList.contains("on")&&'
                                 'document.getElementById("pickb").classList.contains("on")'),
                      'and turning Pick on turns Tap off')
            finally:
                pipe.close()
    finally:
        srv.stop()
finally:
    if FAILED:
        print(f'kept {tmp}')
    else:
        shutil.rmtree(tmp, ignore_errors=True)

if FAILED:
    print(f'{len(FAILED)} failed')
    sys.exit(1)
print('all ok')
