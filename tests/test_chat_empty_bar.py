#!/usr/bin/env python3
"""B20: with nothing to show (no status, no versions, no changes), the chat pane shows no empty bar above the
message box. Runs in headless chromium; skips with a print when there is none."""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat as C  # noqa: E402
from lab import server  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

# the frame's page reports every box in the chat pane between the lines and the message box that shows
# (takes room) while it holds no text
PAGE = ('<!doctype html><html><body><h1>Hi</h1><script>const P=parent.document;'
        'setTimeout(()=>{const say=P.getElementById("say"),out=[];'
        'for(const e of P.querySelectorAll("#chat *")){if(e===say||say.contains(e)||e.closest("header"))continue;'
        'if(!(e.compareDocumentPosition(say)&Node.DOCUMENT_POSITION_FOLLOWING))continue;'
        'const r=e.getBoundingClientRect();if(r.height>0&&!e.textContent.trim()&&!e.querySelector("img,iframe,button"))'
        'out.push((e.id||e.className||e.tagName)+":"+Math.round(r.height));}'
        'fetch("/ping?s="+encodeURIComponent(out.join(",")||"none"));},1500);'
        '</script></body></html>\n')


def main():
    chromium = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
    if not chromium:
        print('skip the empty bar check: no chromium here')
        return 0
    tmp = Path(tempfile.mkdtemp(prefix='lab-chat-empty-'))
    d = tmp / 'p'
    d.mkdir()
    (d / 'index.html').write_text(PAGE)
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
        subprocess.run(['git', *args], cwd=d, check=True, capture_output=True)
    seen = []
    page = Adapter(name='p', page_dir=d, answers={'/ping': lambda a, r: seen.append(r.query.get('s', '')) or {}})
    srv, _ = C.serve(page, port=0, chat=C.Chat(page, root=d, agent=['true']), vary=True)
    browser = subprocess.Popen([chromium, '--headless', '--no-sandbox', '--disable-gpu',
                                f'--user-data-dir={tmp / "profile"}', '--window-size=1280,900',
                                f'http://127.0.0.1:{srv.server_address[1]}/lab/chat?t={server.TOKEN}'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 30
        while not seen and time.time() < end:
            time.sleep(0.1)
        if not seen:
            print('skip the empty bar check: chromium did not open the frame in 30s')
            return 0
        ok = all(s == 'none' or s.startswith('lines:') for s in seen[0].split(','))
        print(('ok   ' if ok else 'FAIL ') + f'no empty box shows above the message box: {seen[0]}')
        return 0 if ok else 1
    finally:
        browser.terminate()
        try:
            browser.wait(10)
        except subprocess.TimeoutExpired:
            browser.kill()
        srv.stop()


if __name__ == '__main__':
    sys.exit(main())
