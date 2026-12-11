"""T10: the lab chat's Mic button in a real headless chromium, with a stand-in speech recognizer in place of the
browser's (which needs a real voice and, in Chromium, Google's speech service). The stand-in hears what the test says;
the check is that the button, the box and Send handle what a recognizer gives: words go into the box after what was
typed, interim words are replaced as they firm up, Send stops listening and sends the box, and the button goes off on
an error. With no recognizer in the browser, there is no Mic button.

    python3 tests/test_dictation.py   (skips with a print when no headless chromium is installed)
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat as C  # noqa: E402
from lab import inspect_pick as P  # noqa: E402
from lab import server  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

T = server.TOKEN
FAILED = []

# The stand-in: one instance at a time on window.heard; say() fires a result event shaped as the browser's
# (results is a list of alternatives lists). stop() ends it as a real browser does: a moment later, after one last
# result with the words heard so far. fail() ends it with an error.
STAND_IN = """
window.heard=null;window.made=0;
class Hears{constructor(){this.stopped=false;this.ended=false;this.last=[];window.heard=this;window.made++;}
 start(){this.started=true;}
 stop(){this.stopped=true;setTimeout(()=>{this.say(...this.last);this.ended=true;this.onend&&this.onend();},150);}
 say(...parts){this.last=parts;this.onresult&&this.onresult({results:parts.map(t=>[{transcript:t}])});}
 fail(){this.onerror&&this.onerror({error:'no-speech'});}}
window.SpeechRecognition=Hears;
"""
NO_RECOGNIZER = 'delete window.SpeechRecognition;delete window.webkitSpeechRecognition;' \
                'window.SpeechRecognition=undefined;window.webkitSpeechRecognition=undefined;'


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what + (f'\n     {detail}' if detail and not ok else ''))
    if not ok:
        FAILED.append(what)


def until(test, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if test():
            return True
        time.sleep(0.05)
    return test()


exe = P.browser()
if not exe:
    print('no headless chromium here: dictation check skipped')
    print('all ok')
    sys.exit(0)

tmp = Path(tempfile.mkdtemp(prefix='lab-dictation-'))
os.environ['XDG_CACHE_HOME'] = str(tmp / 'cache')
try:
    page_dir = tmp / 'page'
    page_dir.mkdir()
    (page_dir / 'index.html').write_text('<!doctype html><html><body><h1>Hello</h1></body></html>\n')
    page = Adapter(name='dictation', page_dir=page_dir)
    srv, chat = C.serve(page, port=0, chat=C.Chat(page, root=tmp, agent=['true']))
    url = f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={T}'
    MIC, BOX = 'document.getElementById("mic")', 'document.getElementById("text")'
    try:
        pipe = P.Pipe(exe, str(tmp / 'profile'))
        try:
            pipe.open(1280, 900)
            stand_in = pipe.call('Page.addScriptToEvaluateOnNewDocument', source=STAND_IN)['identifier']
            pipe.call('Page.navigate', url=url)
            pipe.wait_event('Page.loadEventFired')
            check(pipe.value(f'!{MIC}.hidden'), 'with a recognizer in the browser, the Mic button shows')

            pipe.value(f'{BOX}.value="Make the title"')
            pipe.value(f'{MIC}.click()')
            rec = json.loads(pipe.value('JSON.stringify({made:window.made,started:!!(heard&&heard.started),'
                                        'lang:heard&&heard.lang,cont:heard&&heard.continuous,'
                                        'interim:heard&&heard.interimResults})'))
            check(rec['made'] == 1 and rec['started'], 'a tap on Mic starts listening', rec)
            check(rec['cont'] is True and rec['interim'] is True and bool(rec['lang']),
                  'it listens on, shows words as they come, in the browser language', rec)
            check(pipe.value(f'{MIC}.classList.contains("on")'), 'the Mic button shows it is listening')
            pipe.value('heard.say("blew")')
            check(pipe.value(f'{BOX}.value') == 'Make the title blew', 'heard words go after what was typed',
                  pipe.value(f'{BOX}.value'))
            pipe.value('heard.say("blue")')
            check(pipe.value(f'{BOX}.value') == 'Make the title blue',
                  'a later result replaces the words heard so far', pipe.value(f'{BOX}.value'))
            pipe.value('heard.say("blue"," and bigger")')
            check(pipe.value(f'{BOX}.value') == 'Make the title blue and bigger', 'later phrases are added on',
                  pipe.value(f'{BOX}.value'))
            check(not chat.lines, 'nothing is sent while dictating')

            def ended():  # the recognizer has ended and the Mic button is off
                return until(lambda: pipe.value(f'heard.ended&&!{MIC}.classList.contains("on")'), 5)

            pipe.value('document.getElementById("say").requestSubmit()')
            check(pipe.value('heard.stopped'), 'Send stops listening')
            check(ended(), 'and the Mic button goes off')
            check(until(lambda: any(ln['who'] == 'person' for ln in chat.lines)), 'Send sends the box')
            said = [ln['text'] for ln in chat.lines if ln['who'] == 'person']
            check(said == ['Make the title blue and bigger'], 'the chat gets the dictated words', said)
            check(pipe.value(f'{BOX}.value') == '',
                  "the box stays empty after Send, even when the browser's last result comes after it",
                  pipe.value(f'{BOX}.value'))

            pipe.value(f'{MIC}.click()')
            check(pipe.value('window.made') == 2 and pipe.value(f'{MIC}.classList.contains("on")'),
                  'a second tap listens again')
            pipe.value('heard.say("round")')
            pipe.value(f'{MIC}.click()')
            check(pipe.value('heard.stopped') and ended(), 'a tap while listening stops it')
            check(pipe.value(f'{BOX}.value') == 'round', 'and the words heard stay in the box to edit',
                  pipe.value(f'{BOX}.value'))
            pipe.value(f'{BOX}.value=""')
            pipe.value(f'{MIC}.click()')
            pipe.value('heard.fail()')
            check(not pipe.value(f'{MIC}.classList.contains("on")'), 'an error from the recognizer turns Mic off')
            pipe.value(f'{MIC}.click()')
            check(pipe.value('window.made') == 4 and pipe.value(f'{MIC}.classList.contains("on")'),
                  'and Mic works again after it')
            pipe.value(f'{MIC}.click()')
            ended()
            if os.environ.get('LAB_SHOTS'):  # the box with dictated words, to look at
                import base64
                pipe.value(f'{MIC}.click();heard.say("make the button round")')
                out = Path(os.environ['LAB_SHOTS']) / 'dictation.png'
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(base64.b64decode(pipe.call('Page.captureScreenshot', format='png')['data']))
                print(f'     dictation shot: {out}')
                pipe.value(f'{MIC}.click()')
                ended()

            pipe.call('Page.removeScriptToEvaluateOnNewDocument', identifier=stand_in)
            pipe.call('Page.addScriptToEvaluateOnNewDocument', source=NO_RECOGNIZER)
            pipe.call('Page.navigate', url=url)
            pipe.wait_event('Page.loadEventFired')
            check(pipe.value(f'{MIC}.hidden'), 'with no recognizer in the browser, there is no Mic button')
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
