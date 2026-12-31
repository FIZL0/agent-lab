"""T62: the full lab page round-trip in headless chromium with a real `claude`, for a small ask (F49c's fast model).

    LAB_REAL_AGENT=1 python3 tests/test_chat_fast_real.py

The page plays the person: it types a small ask into the chat page's box and presses Send. The real agent
(chat.AGENT) changes the heading in the lab worktree; the frame reloads and reports the new heading. It passes when
the turn ran with the fast model flags, the frame showed the change, and it prints the seconds it took (from Send
to the reloaded frame, and the claude call itself). Skips with a print without LAB_REAL_AGENT=1, claude or chromium.
"""
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

FAILED = []


def check(ok, what, detail=''):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)
        if detail:
            print('     ' + str(detail).strip().replace('\n', '\n     '))


def until(test, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        time.sleep(0.2)
    return False


def main() -> None:
    if os.environ.get('LAB_REAL_AGENT') != '1':
        print('LAB_REAL_AGENT is not 1: the real browser round-trip skipped (it costs a model turn)')
        return
    browser = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
    if not shutil.which('claude') or not browser:
        print('no claude or no chromium here: the real browser round-trip skipped')
        return
    word = 'Hi' + secrets.token_hex(3)
    with tempfile.TemporaryDirectory(prefix='lab-fast-real-', ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        root = tmp / 'proj'
        (root / 'page').mkdir(parents=True)
        # the page reports its heading; on its first load it types the ask into the chat and sends it
        (root / 'page' / 'index.html').write_text(
            '<!doctype html><html><body><h1 id="title">Old heading</h1><script>'
            'fetch("/seen?h="+encodeURIComponent(document.getElementById("title").textContent));'
            'if(!sessionStorage.played){sessionStorage.played=1;setTimeout(()=>{const P=parent.document;'
            f'P.getElementById("text").value="Change the heading text to {word}";'
            'fetch("/sent");P.getElementById("say").requestSubmit();},800);}'
            '</script></body></html>\n', encoding='utf-8')
        for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=lab', '-c', 'user.email=lab@example.invalid',
                                                     'commit', '-q', '-m', 'page']):
            subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
        seen, sent = [], []
        adapter = Adapter(page_dir=root / 'page', name='fast', answers={
            '/seen': lambda a, r: seen.append((time.time(), r.query.get('h'))) or {},
            '/sent': lambda a, r: sent.append(time.time()) or {}})
        adapter.chat_dir = lambda _root: tmp / 'labs'
        c = chat.Chat(adapter, root=root)  # the real agent: chat.AGENT
        ran = []
        inner = c.run_agent

        def run_agent(ask, wt):
            t0 = time.time()
            got = inner(ask, wt)
            ran.append((list(c.size), time.time() - t0))
            return got
        c.run_agent = run_agent
        srv, c = chat.serve(adapter, chat=c)
        proc = subprocess.Popen([browser, '--headless', '--no-sandbox', '--disable-gpu',
                                 f'--user-data-dir={tmp / "profile"}', '--window-size=1280,900',
                                 f'{c.base}/lab/chat?t={c.token}'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if not until(lambda: sent, 40):
                check(False, 'chromium opened the chat page and the page sent the ask')
                return
            got = until(lambda: any(h == word for _, h in seen), 300)
            said = [ln['text'] for ln in c.lines if ln['who'] in ('agent', 'lab')]
            print('the agent said: ' + ' | '.join(said))
            check(got, f'the frame reloaded showing the new heading {word}', seen)
            check(bool(ran) and ran[0][0] == chat.FAST, 'the small ask ran on the fast model', ran)
            if got and ran:
                back = next(t for t, h in seen if h == word)
                print(f'round-trip from Send to the reloaded frame: {back - sent[0]:.1f} s; '
                      f'the claude call itself: {ran[0][1]:.1f} s; {c.timing_line()}')
            check('Old heading' in (root / 'page' / 'index.html').read_text(), "the person's checkout is unchanged")
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
            srv.stop()
            if c.worktree is not None:
                subprocess.run(['git', 'worktree', 'remove', '--force', str(c.worktree)], cwd=root,
                               capture_output=True)


if __name__ == '__main__':
    main()
    if FAILED:
        print(f'{len(FAILED)} failed')
        sys.exit(1)
    print('all ok')
