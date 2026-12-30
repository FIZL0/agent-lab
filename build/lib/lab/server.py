#!/usr/bin/env python3
"""The lab server: shows a project's page, fed by its adapter instead of the project's real state.

    python3 -m lab.server --adapter examples/hello [--port N] [--bind ADDR] [--token T]   open the printed /lab URL

/lab shows the page in a frame with a phone 390 / tablet 820 / wide 1280 width switch, and reloads it within about a
second when one of the adapter's watched files changes. / is the page itself. Every request the page sends is answered
by the adapter (or is one of its page files); nothing reaches or changes the project: the lab writes no file.

The token: a request gets in with `?t=<token>` or the cookie a right `?t` sets, so the page's own requests (which do
not carry `?t`) get in once the page was opened with it. A wrong or missing token gets 403. The default token 'lab' is
no secret, so a lab started with it lets in a request with no `?t` too (B10: a link from the run page carries none).
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # so `python3 lab/server.py` finds the lab package too
    sys.path.insert(0, str(ROOT))

from lab.adapter import Adapter, Answer, Request, load  # noqa: E402
from lab import sleep as lab_sleep  # noqa: E402
from lab import options as lab_options  # noqa: E402

TOKEN = 'lab'
WIDTHS = {'phone': 390, 'tablet': 820, 'wide': 1280}
LOOK = 0.3  # s between looks at the watched files
COOKIE = 'lab_t'
BASE_COOKIE = 'lab_base'  # F47: '1' while Hide changes is on: page files come from the base checkout
MAX_BODY = 10 * 1024 * 1024
# F35: the requests the Lab's pages send by themselves on a timer; they do not keep an idle Lab running
POLLS = ('/lab/print', '/lab/editing', '/chat/lines', '/chat/status', '/lab/chats', '/lab/view/screen', '/lab/sleep', '/chat/variations')
# The chats' terminals (lab/chat.py's Terminals): each ttyd listens on 127.0.0.1 only, so the lab passes it on under
# this path and it opens from any device the lab opens on. A key is random, so no other page can guess a terminal.
TTY_PATH = '/lab/chat/tty/'
TTYS: dict[str, int] = {}  # key -> the ttyd's port


def page_print(adapter: Adapter) -> str:
    """A print of the adapter's watched files as they are on disk now: their contents, and their names from the folder
    they share. Not their full paths: a chat's first message moves the page to a worktree, and the same files there are
    no change, so the frame must not reload."""
    h = hashlib.sha256()
    files = [Path(p).absolute() for p in adapter.watch()]
    top = os.path.commonpath([p.parent for p in files]) if files else ''
    for p in files:
        h.update(p.relative_to(top).as_posix().encode() + b'\0')
        try:
            h.update(p.read_bytes())
        except OSError:  # gone or unreadable right now: that is a change too
            h.update(b'\0missing')
    return h.hexdigest()[:12]


class Lab:
    """The adapter and the print of its watched files, looked at again by fresh()."""

    def __init__(self, adapter: Adapter, token: str = TOKEN):
        self.adapter = adapter
        self.token = token
        self.home = '/lab'  # where a bare / opened as a page goes (B10); the chat's is /lab/chat
        self.print = ''
        self.lock = threading.Lock()
        self.sleep = lab_sleep.Sleep()
        self.used = time.monotonic()  # F35: the last request a person made (not a page's polling); idle stop reads it
        self.fresh()

    def fresh(self) -> bool:
        """Take the print again; True when the watched files changed. While the adapter's `hold()` (optional) is true,
        as when the shown chat's agent is mid-edit, the print stays: the frame reloads once, when the work is done."""
        hold = getattr(self.adapter, 'hold', None)
        if self.print and hold is not None and hold():
            return False
        now = page_print(self.adapter)
        with self.lock:
            if now == self.print:
                return False
            self.print = now
            return True


FRAME = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>lab: __NAME__</title><style>
:root{--bg:#e8e8e8;--bar:#fff;--ink:#222;--line:#ccc;--accent:#2563eb}
@media (prefers-color-scheme:dark){:root{--bg:#111;--bar:#1c1c1c;--ink:#eee;--line:#333;--accent:#6aa0ff}}
body{margin:0;font:14px system-ui,sans-serif;background:var(--bg);color:var(--ink);display:flex;flex-direction:column;height:100vh}
nav{padding:6px;display:flex;flex-wrap:wrap;gap:6px;background:var(--bar);border-bottom:1px solid var(--line);align-items:center}
nav button{font:inherit;padding:4px 10px;color:inherit;background:none;border:1px solid var(--line);border-radius:6px}
nav button.on{border-color:var(--accent);color:var(--accent)}
main{flex:1;display:flex;justify-content:center;overflow:auto}
iframe{border:0;background:#fff;height:100%;max-width:100%}
</style></head><body><nav>lab: __NAME__ __BUTTONS__<button id="live" title="reload the page when it changes">live</button><button id="now" hidden>reload now</button><span id="said"></span></nav>
<main><iframe id="f" data-src="/?t=__TOKEN__"></iframe></main><script>
const W=__WIDTHS__,f=document.getElementById('f');f.src=(window.labUrl||(u=>u))(f.dataset.src);
function width(k){f.style.width=W[k]+'px';localStorage.labWidth=k;
 document.querySelectorAll('nav button[data-w]').forEach(b=>b.classList.toggle('on',b.dataset.w===k));}
document.querySelectorAll('nav button[data-w]').forEach(b=>b.onclick=()=>width(b.dataset.w));
width(W[localStorage.labWidth]?localStorage.labWidth:'phone');
const live=document.getElementById('live'),now=document.getElementById('now'),said=document.getElementById('said');
let on=localStorage.labLive!=='off',waiting=false,seen='';
function showLive(){live.textContent=on?'live':'live off';live.classList.toggle('on',on);now.hidden=on||!waiting;}
function reload(){f.contentWindow.location.reload();waiting=false;
 said.textContent='reloaded '+new Date().toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});showLive();}
live.onclick=()=>{on=!on;localStorage.labLive=on?'on':'off';if(on&&waiting)reload();showLive();};
now.onclick=reload;showLive();
async function look(){try{const p=await (await fetch('/lab/print')).text();
 const ed=await (await fetch('/lab/editing')).text();
 if(seen&&p!==seen){if(on)reload();else{waiting=true;said.textContent='changes waiting';showLive();}}
 else if(ed==='1')said.textContent='agent editing\u2026';
 else if(said.textContent==='agent editing\u2026')said.textContent=waiting?'changes waiting':'';
 seen=p;}catch(e){}setTimeout(look,500);}
look();
</script></body></html>"""


BASE_JS = """<script>(()=>{const s=__SERVED__,p=location.pathname;
const b=s!=='/'&&p.endsWith(s)?p.slice(0,p.length-s.length):s==='/'&&p.endsWith('/')?p.slice(0,-1):'';
const fix=u=>b&&typeof u==='string'&&u[0]==='/'&&u[1]!=='/'&&!u.startsWith(b+'/')?b+u:u;
window.labBase=b;window.labUrl=fix;if(!b)return;
const F=window.fetch;window.fetch=function(u,o){return F.call(this,u instanceof Request?u:fix(u),o)};
const E=window.EventSource;if(E)window.EventSource=class extends E{constructor(u,o){super(fix(u),o)}};
const X=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u,...r){return X.call(this,m,fix(u),...r)};
})()</script>"""


def base_dir(page_dir) -> Path:
    """F47: page_dir as it is in the project's own checkout, before a chat's changes: a page_dir in a lab worktree (a
    linked git worktree) maps to the same place in the checkout that owns it; anything else is itself."""
    page = Path(page_dir).resolve()
    try:
        def g(*a):
            return subprocess.run(['git', *a], cwd=page, capture_output=True, text=True, check=True).stdout.strip()
        top = Path(g('rev-parse', '--show-toplevel')).resolve()
        common = Path(g('rev-parse', '--path-format=absolute', '--git-common-dir')).resolve()
    except (OSError, subprocess.CalledProcessError):
        return page
    if common.name != '.git' or common.parent == top:
        return page
    return common.parent / page.relative_to(top)


def base_html(body: bytes, served: str) -> bytes:
    """B15: an HTML page of the lab, or the page in its frame, made to work under a prefix the lab cannot see (a run
    page's <run page>/toolpage/<PORT>/ forwards to the lab as /): a script first in it finds the prefix (location's path
    less the path the lab served) as `labBase`, gives `labUrl(address)`, and puts the prefix before root addresses
    ('/x') in fetch, EventSource and XMLHttpRequest; the lab's own <script src="/lab/..."> tags load through labUrl.
    Without a prefix it changes no address."""
    tag = BASE_JS.replace('__SERVED__', json.dumps(served).replace('<', '\\u003c')).encode('utf-8')
    body = re.sub(rb'<script src="(/lab/[\w./-]+)"></script>',
                  rb"""<script>document.write('<script src="'+labUrl("\1")+'"><\\/script>')</script>""", body)
    return _put_first(body, tag)


def _put_first(body: bytes, tag: bytes) -> bytes:
    low = body[:4096].lower()
    at = low.find(b'<head')
    if at >= 0:
        end = body.find(b'>', at)
        if end >= 0:
            return body[:end + 1] + tag + body[end + 1:]
    at = low.find(b'<html')
    if at >= 0:
        end = body.find(b'>', at)
        if end >= 0:
            return body[:end + 1] + tag + body[end + 1:]
    return tag + body


def _html(text: str) -> str:
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def frame_html(name: str = 'project', token: str = TOKEN) -> str:
    buttons = ''.join(f'<button data-w="{k}">{k} {v}</button>' for k, v in WIDTHS.items())
    buttons += lab_sleep.FRAME_BUTTONS + lab_options.FRAME_BAR
    return (FRAME.replace('__BUTTONS__', buttons).replace('__TOKEN__', quote(token, safe=''))
            .replace('</script></body>', lab_sleep.FRAME_JS + '</script></body>')
            .replace('</style>', lab_sleep.FRAME_CSS + '</style>')
            .replace('__NAME__', _html(name)).replace('__WIDTHS__', json.dumps(WIDTHS)))


class Handler(BaseHTTPRequestHandler):
    """Answers /lab, /lab/print, then the adapter, then the adapter's page files; 404 for the rest."""

    server: 'LabServer'
    protocol_version = 'HTTP/1.1'
    # TCP_NODELAY: an answer's headers and body go out in two writes, and with Nagle the body waited for the
    # client's delayed ACK, ~40 ms per request on a kept-alive connection (B5)
    disable_nagle_algorithm = True

    def log_message(self, fmt, *args) -> None:  # quiet: the lab's terminal is for its URL
        pass

    def send(self, status: int, body, type: str = 'text/plain; charset=utf-8', cookie: bool = False,
             extra=()) -> None:
        if isinstance(body, str):
            body = body.encode('utf-8')
        if status == 200 and type.startswith('text/html') and body and (
                urlsplit(self.path).path.startswith('/lab') or lab_sleep.framed(self.headers)):
            body = base_html(body, urlsplit(self.path).path or '/')
        self.send_response(status)
        self.send_header('Content-Type', type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        if cookie:
            self.send_header('Set-Cookie', f'{COOKIE}={quote(self.server.lab.token, safe="")}; Path=/; SameSite=Strict; HttpOnly')
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def _cookie_token(self) -> str | None:
        return self._cookie(COOKIE)

    def _cookie(self, name: str) -> str | None:
        for part in (self.headers.get('Cookie') or '').split(';'):
            k, _, v = part.strip().partition('=')
            if k == name:
                return v
        return None

    def _handle(self) -> None:
        url = urlsplit(self.path)
        if self.command != 'GET' or not url.path.endswith(POLLS):  # F35: a page's own polling is not use
            self.server.lab.used = time.monotonic()
        query = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            self.close_connection = True
            return self.send(400, 'bad Content-Length')
        if length > MAX_BODY:
            self.close_connection = True
            return self.send(413, 'too big')
        body = self.rfile.read(length) if length > 0 else b''
        token = self.server.lab.token
        given = query.pop('t', None)
        if given is not None and given != token:
            return self.send(403, 'wrong token')
        if given is None and token != TOKEN and self._cookie_token() != quote(token, safe=''):
            return self.send(403, 'no token: open the page with ?t=<token>')
        set_cookie = given is not None
        path = unquote(url.path) or '/'
        if path.startswith(TTY_PATH):
            return self._tty(path[len(TTY_PATH):], url.query)
        if path == '/' and given is None and self.command in ('GET', 'HEAD') and self._top_page():
            # B10: a bare / opened as a page (the run page's Lab link) gets the lab's frame, not the page alone
            # B15: relative, so a prefix in front of the lab (a run page's /toolpage/<PORT>/) is kept
            return self.send(302, '', extra=[('Location', self.server.lab.home.lstrip('/'))])
        if self.command in ('GET', 'HEAD'):
            if path == '/lab':
                return self.send(200, frame_html(self.server.lab.adapter.name, token), 'text/html; charset=utf-8', set_cookie,
                                 [('Set-Cookie', lab_sleep.frame_cookie())])
            if path == '/lab/print':
                return self.send(200, self.server.lab.print, cookie=set_cookie)
            if path == '/lab/editing':  # F46: '1' while the shown chat's agent is mid-edit and the reload is held
                hold = getattr(self.server.lab.adapter, 'hold', None)
                return self.send(200, '1' if hold is not None and hold() else '0', cookie=set_cookie)
        if path == '/lab/options' and self.command in ('GET', 'HEAD', 'POST'):  # F45: the options bar
            adapter = lab_options.owner(self.server.lab.adapter)
            if self.command == 'POST':
                try:
                    adapter.pick(json.loads(body or b'{}'))
                except (ValueError, AttributeError):
                    return self.send(400, 'options: a JSON object of name: value')
            return self.send(200, json.dumps(lab_options.state(adapter)), 'application/json', set_cookie)
        method = 'GET' if self.command == 'HEAD' else self.command
        sleep = self.server.lab.sleep
        got = lab_sleep.route(sleep, method, path, body)
        if got is not None:
            return self.send(got.status, got.body, got.type, set_cookie)
        if 'text/event-stream' in (self.headers.get('Accept') or ''):
            sleep.wait_awake(self.server.stopped)  # a live stream while the phone is locked: answered at the wake
        try:
            picked = lab_options.owner(self.server.lab.adapter).picked
            got = self.server.lab.adapter.answer(Request(method, path, query, body, picked))
            if got is not None and getattr(got, 'type', '').startswith('text/event-stream') and sleep.cuts():
                sleep.wait_awake(self.server.stopped)
                got = self.server.lab.adapter.answer(
                    Request(method, path, query, body, picked))  # the state at the wake
        except Exception as e:  # an adapter bug: say it, keep serving
            return self.send(500, f'the adapter failed: {type(e).__name__}: {e}')
        if got is not None:
            if not isinstance(got, Answer):
                got = Answer.of_json(got)
            if isinstance(got, lab_sleep.Live):
                cookie = [('Set-Cookie', f'{COOKIE}={quote(token, safe="")}; Path=/; SameSite=Strict; HttpOnly')]
                return lab_sleep.stream(self, got, sleep, cookie if set_cookie else ())
            return self.send(got.status, self._framed(got.body, got.type), got.type, set_cookie)
        if method == 'GET':
            file = self._page_file(path)
            if file is not None:
                kind = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
                if kind.startswith('text/') or kind in ('application/javascript', 'application/json'):
                    kind += '; charset=utf-8'
                return self.send(200, self._framed(file.read_bytes(), kind), kind, set_cookie)
        return self.send(404, 'not found', cookie=set_cookie)

    def _tty(self, rest: str, query: str) -> None:
        """Pass a request on to a chat's ttyd: its page and token as they are, its websocket byte for byte."""
        key, _, sub = rest.partition('/')
        port = TTYS.get(key)
        if self.command != 'GET' or port is None:
            return self.send(404, 'no such terminal')
        where = '/' + quote(sub) + (f'?{query}' if query else '')
        if 'websocket' not in (self.headers.get('Upgrade') or '').lower():
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            try:
                conn.request('GET', where)
                r = conn.getresponse()
                status, kind, body = r.status, r.getheader('Content-Type') or 'text/plain', r.read()
            except (OSError, http.client.HTTPException):
                return self.send(502, 'the terminal does not answer')
            finally:
                conn.close()
            return self.send(status, body, kind)
        # a terminal takes typing, so only the lab's own page may open its socket (a browser always sends Origin)
        origin = urlsplit(self.headers.get('Origin') or '').netloc
        if not origin or origin not in (self.headers.get('Host'), self.headers.get('X-Forwarded-Host')):
            return self.send(403, 'not from this lab')
        head = [f'GET {where} HTTP/1.1', f'Host: 127.0.0.1:{port}', 'Upgrade: websocket', 'Connection: Upgrade']
        for name in ('Sec-WebSocket-Key', 'Sec-WebSocket-Version', 'Sec-WebSocket-Protocol', 'Sec-WebSocket-Extensions'):
            if self.headers.get(name):
                head.append(f'{name}: ' + ' '.join(self.headers[name].split()))
        try:
            up = socket.create_connection(('127.0.0.1', port), timeout=10)
            up.sendall(('\r\n'.join(head) + '\r\n\r\n').encode('latin-1'))
            up.settimeout(None)
        except OSError:
            return self.send(502, 'the terminal does not answer')
        self.close_connection = True

        def hang_up() -> None:
            for s in (up, self.connection):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        def back() -> None:
            try:
                while data := up.recv(65536):
                    if data[0] & 0x0f not in (0x09, 0x0a):  # what the agent writes is use too; ttyd's pings are not
                        self.server.lab.used = time.monotonic()
                    self.connection.sendall(data)
            except OSError:
                pass
            hang_up()

        t = threading.Thread(target=back, name='lab-tty', daemon=True)
        t.start()
        try:
            while data := self.rfile.read1(65536):
                if data[0] & 0x0f != 0x0a:  # F35: typing is use; the browser's own pongs are not
                    self.server.lab.used = time.monotonic()
                up.sendall(data)
        except (OSError, ValueError):
            pass
        hang_up()
        t.join(5)
        up.close()

    def _top_page(self) -> bool:
        """A page the browser opens by itself, not in the lab's frame. Sec-Fetch-Dest says so when sent; over plain
        http on a tailnet address it is not (no secure context, B14), so then: an HTML navigation whose Referer is not
        this lab's own host (the Tools page's link, a typed address)."""
        dest = self.headers.get('Sec-Fetch-Dest')
        if dest:
            return dest == 'document'
        if 'text/html' not in (self.headers.get('Accept') or ''):
            return False
        return urlsplit(self.headers.get('Referer') or '').netloc != (self.headers.get('Host') or '')

    def _framed(self, body, kind: str):
        """The page as served: an HTML page opened from the /lab frame gets the sleep's script first, and (F45) an
        adapter with options gives its HTML pages window.LAB_OPTIONS, the picked values."""
        owner = lab_options.owner(self.server.lab.adapter)
        if kind.startswith('text/html') and owner.options and lab_sleep.framed(self.headers):
            body = lab_options.inject(body.encode('utf-8') if isinstance(body, str) else body, owner.picked)
        if kind.startswith('text/html') and lab_sleep.framed(self.headers):
            return lab_sleep.inject(body.encode('utf-8') if isinstance(body, str) else body)
        return body

    def _page_file(self, path: str) -> Path | None:
        """The page file at this URL path (/ is index.html), or None; never one outside page_dir."""
        base = Path(self.server.lab.adapter.page_dir).resolve()
        if self._cookie(BASE_COOKIE) == '1':  # F47: Hide changes
            base = base_dir(base)
        rel = path.lstrip('/')
        try:
            file = (base / rel).resolve()
            if file.is_dir():
                file = file / 'index.html'
            if file != base and base not in file.parents:
                return None
            return file if file.is_file() else None
        except (OSError, ValueError):  # a name no file can have (a NUL byte, too long)
            return None

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _handle


class LabServer(ThreadingHTTPServer):
    """The lab's HTTP server: `.lab`, `.stopped` (set by stop()), `.stop()`."""

    daemon_threads = True

    def __init__(self, addr, lab: Lab):
        super().__init__(addr, Handler)
        self.lab = lab
        self.stopped = threading.Event()

    on_close = None  # called when the lab closes, for a stop or a restart: `on_close(stopped)`

    def server_close(self) -> None:
        super().server_close()
        go, self.on_close = self.on_close, None
        if go is not None:
            go(self.stopped.is_set())

    def stop(self) -> None:
        self.stopped.set()
        self.shutdown()
        self.server_close()


def serve(adapter: Adapter, port: int = 0, bind: str = '127.0.0.1', token: str = TOKEN) -> LabServer:
    """Start the lab for this adapter in daemon threads; returns the server. Its watched files are looked at every
    LOOK s."""
    lab = Lab(adapter, token)
    srv = LabServer((bind, port), lab)
    threading.Thread(target=srv.serve_forever, name='lab-serve', daemon=True).start()

    def watch() -> None:
        while not srv.stopped.wait(LOOK):
            try:
                lab.fresh()
            except Exception:  # an adapter's watch() failing must not end the watching
                pass

    threading.Thread(target=watch, name='lab-watch', daemon=True).start()
    return srv


def code_print() -> str:
    """The print of the lab's own code: it changes when a fix lands in the lab's checkout. B18: every file under lab/
    and adapters/ (not only lab/*.py: B16 changed only .html/.js), and the checkout's commit."""
    files = [p for d in ('lab', 'adapters') for p in sorted((ROOT / d).rglob('*'))
             if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc']
    marks = [f'{p.relative_to(ROOT)}:{p.stat().st_mtime_ns}' for p in files]
    try:
        head = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        head = ''
    return ';'.join([head, *marks])


def restart_on_code_change(srv: LabServer, busy=None, save=None) -> None:
    """B11: a long-running lab (the run's Lab tool) kept serving the code it started with after a fix merged. Watch
    the lab's own code; once it changes, start again with the same command, on the same port, so the fix is live.
    `busy()`: a chat's agent is at work, so wait (a restart then loses its answer); `save()`: keep the chats first."""
    first = code_print()

    def watch() -> None:
        while not srv.stopped.wait(1):
            try:
                if code_print() == first:
                    continue
            except OSError:  # a file being replaced: look again
                continue
            time.sleep(0.5)  # let the rest of the change land
            if busy is not None and busy():
                continue
            if save is not None:
                try:
                    save()
                except Exception as e:  # the restart goes on: the last regular save stands
                    print(f'lab: cannot save chats: {e}', file=sys.stderr, flush=True)
            srv.server_close()
            os.execv(sys.executable, [sys.executable] + sys.orig_argv[1:])

    threading.Thread(target=watch, name='lab-code-watch', daemon=True).start()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--adapter', type=Path, required=True, help="the project's adapter.py, or the folder holding it")
    ap.add_argument('--port', type=int, default=8790)
    ap.add_argument('--bind', default='127.0.0.1')
    ap.add_argument('--token', default=TOKEN)
    a = ap.parse_args(argv)
    srv = serve(load(a.adapter), a.port, a.bind, a.token)
    restart_on_code_change(srv)
    print(f'lab: http://{a.bind}:{srv.server_address[1]}/lab?t={quote(a.token, safe="")}', flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
