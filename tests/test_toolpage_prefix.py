#!/usr/bin/env python3
"""B15: the lab chat opened through a run page's tool link, <run page>/toolpage/<PORT>/ (agent-runner's
web_toolpage.py, on an https run page), works: every request the lab and the page send stays under that prefix, so
none reaches the real run page; the frame shows the page once (not the lab inside the lab) and the chat connects
and answers. A small proxy here plays the run page: /toolpage/<PORT>/<rest> goes to the lab as /<rest> (without
?t=), anything else gets a real run page's answer. The browser part runs in headless chromium; it skips with a print
when there is none."""
import http.client
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat as C  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

FAILED = []
HOP = {'connection', 'keep-alive', 'transfer-encoding', 'te', 'trailer', 'upgrade', 'proxy-authorization',
       'proxy-authenticate', 'host'}


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def until(f, secs):
    end = time.time() + secs
    while time.time() < end:
        if f():
            return True
        time.sleep(0.1)
    return False


def run_page(lab_port: int):
    """A stand-in for the run page: (server, the paths that escaped the /toolpage/<port>/ prefix)."""
    escaped = []
    prefix = f'/toolpage/{lab_port}'

    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass

        def go(self):
            u = urlsplit(self.path)
            n = int(self.headers.get('Content-Length') or 0)
            data = self.rfile.read(n) if n else None
            if not (u.path == prefix or u.path.startswith(prefix + '/')):
                if u.path != '/favicon.ico':  # the browser's own, at the origin's root whatever the page says
                    escaped.append(u.path)
                body = json.dumps({'ok': False, 'out': 'no such project: busy'}).encode()
                self.send_response(404)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != 't']
            target = (u.path[len(prefix):] or '/') + (('?' + urlencode(q)) if q else '')
            conn = http.client.HTTPConnection('127.0.0.1', lab_port, timeout=60)
            conn.request(self.command, target, body=data,
                         headers={k: v for k, v in self.headers.items() if k.lower() not in HOP})
            r = conn.getresponse()
            self.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            if r.getheader('Content-Length') is None:
                self.send_header('Connection', 'close')
                self.close_connection = True
            self.end_headers()
            try:
                while chunk := r.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except OSError:
                self.close_connection = True
            finally:
                conn.close()

        do_GET = do_POST = do_HEAD = go

    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, escaped


# the frame's page plays the person: it reports whether it is the page itself (not a lab frame), then sends an ask
PAGE = ('<!doctype html><html><body><h1 id="hi">Hi</h1><script>const P=parent.document;'
        'fetch("ping?s=page&labs="+P.querySelectorAll("#lab").length+"&mine="+document.querySelectorAll("nav").length);'
        'setTimeout(()=>{P.getElementById("text").value="make it blue";P.getElementById("say").requestSubmit();},800);'
        '</script></body></html>\n')


def http_checks(port: int, lab_port: int):
    """The redirect of a bare / opened as a page stays under the prefix."""
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    c.request('GET', f'/toolpage/{lab_port}/?t=runpage', headers={'Sec-Fetch-Dest': 'document', 'Accept': 'text/html'})
    r = c.getresponse()
    r.read()
    loc = r.getheader('Location') or ''
    check(r.status == 302 and not loc.startswith('/'), f'/ opened as a page goes on with a relative address: {loc!r}')


def main():
    tmp = Path(tempfile.mkdtemp(prefix='lab-toolpage-'))
    d = tmp / 'page'
    d.mkdir()
    (d / 'index.html').write_text(PAGE)
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
        subprocess.run(['git', *args], cwd=d, check=True, capture_output=True)
    seen = []
    page = Adapter(name='hello', page_dir=d, answers={'/ping': lambda a, r: seen.append(dict(r.query)) or {}})
    agent = [sys.executable, '-c', 'print("blue now")']
    lab, chat = C.serve(page, port=0, chat=C.Chat(page, root=d, agent=agent))
    lab.lab.home = '/lab/chat'  # as `python3 -m lab --chat` sets it
    lab_port = lab.server_address[1]
    proxy, escaped = run_page(lab_port)
    port = proxy.server_address[1]
    browser = None
    try:
        http_checks(port, lab_port)
        chromium = shutil.which('chromium') or shutil.which('chromium-browser') or shutil.which('google-chrome')
        if not chromium:
            print('skip the browser checks: no chromium here')
        else:
            browser = subprocess.Popen([chromium, '--headless', '--no-sandbox', '--disable-gpu',
                                        f'--user-data-dir={tmp / "profile"}', '--window-size=1280,900',
                                        f'http://127.0.0.1:{port}/toolpage/{lab_port}/?t=runpage'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not until(lambda: seen or escaped, 30):
                print('skip the browser checks: chromium opened nothing in 30s')
            else:
                until(lambda: seen, 10)
                check(bool(seen), f'the frame shows the page, its requests reach the lab: {seen}')
                check(bool(seen) and seen[0].get('labs') == '1' and seen[0].get('mine') == '0',
                      f'one lab around the page, no lab inside the frame: {seen[:1]}')
                check(until(lambda: any(ln['who'] == 'agent' for ln in chat.lines), 20),
                      f'the chat sends the ask and the agent answers: {list(chat.lines)}')
                time.sleep(1)
            check(not escaped, f'no request leaves the /toolpage/{lab_port}/ prefix: {sorted(set(escaped))}')
    finally:
        if browser:
            browser.terminate()
            try:
                browser.wait(10)
            except subprocess.TimeoutExpired:
                browser.kill()
        proxy.shutdown()
        lab.stop()
    if FAILED:
        print(f'{len(FAILED)} failed')
        return 1
    print('all tool page prefix checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
