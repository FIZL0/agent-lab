"""The lab behind a host web server: the host passes requests under a prefix on to a lab it starts on demand.

The old way (F37): a host now runs `agent-lab open --adapter <project> --chat --tailnet --json` and links the URL it
prints (README, "Launch it"). Under a prefix, a project's page that uses root addresses breaks. Kept for hosts not yet moved.

The lab listens on 127.0.0.1 only, so a phone never reaches it. A host web server (a project's own run page, say)
makes one Proxy and calls its route() first for every request; route() answers what is under the prefix:

    <prefix>            the lab's page; opened with the host's token, it sets a cookie that lets in the lab's own requests
    <prefix>/x/<rest>   passed on to the lab as /<rest>, streamed back (live reloads, event streams)

    proxy = Proxy(lambda: lab_command(adapter_folder), secret=host_token)       # once
    if proxy.route(handler, allowed=handler_has_the_token): return              # in the host's handler

Every request needs the host's token (the host says so with `allowed`) or the proxy's cookie, which is made from the
host's token and never gives it away. The lab's page uses addresses from its root ('/lab/print', '/?t='); they are
turned into ones under <prefix>/x/ that are relative, so the page works also when the host itself sits under another
prefix. Only the lab's page is rewritten: the project's page, shown in its frame, has to use relative addresses itself.

Nothing here knows a project: the host says how the lab starts (`command`), with lab_command() for lab/server.py.
"""
from __future__ import annotations

import atexit
import hmac
import http.client
import json
import re
import subprocess as sp
import sys
import threading
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

ROOT = Path(__file__).resolve().parent.parent
LAB_TOKEN = 'lab'  # lab/server.py's TOKEN
COOKIE = 'lab_proxy'
PAGE = '/lab'  # the lab's own page, as lab/server.py serves it
START_WAIT = 20  # s for the lab to print its address
MAX_BODY = 10 * 1024 * 1024
HOP = {'connection', 'keep-alive', 'transfer-encoding', 'te', 'trailer', 'upgrade', 'proxy-authorization',
       'proxy-authenticate', 'host', 'cookie', 'x-token', 'authorization'}
NOT_BACK = HOP | {'set-cookie'}  # the lab's own cookie stays with the lab: the proxy lets the browser in
# a whole quoted root address: '/' then a path or query, no space, backslash or '//' (so a regex or a label stays)
_ROOT_ADDRESS = re.compile(r'''(["'])/([A-Za-z0-9_.~?-][^"'\s\\]*)\1''')


def lab_command(adapter, token: str = LAB_TOKEN) -> tuple[list[str], Path]:
    """How to start lab/server.py for this adapter (its adapter.py or folder) on a free port: (argv, cwd)."""
    return ([sys.executable, '-m', 'lab.server', '--adapter', str(Path(adapter).resolve()), '--port', '0',
             '--bind', '127.0.0.1', '--token', token], ROOT)


def port_of(line: str) -> int:
    """The port in the lab's first line ('lab: http://127.0.0.1:PORT/lab?t=lab'); 0 when there is none."""
    try:
        return int(line.strip().rsplit(':', 1)[1].split('/')[0])
    except (IndexError, ValueError):
        return 0


def rewrite(page: str, prefix: str = '/lab') -> str:
    """The lab page's root addresses ('/lab/print', "/?t=lab"), made relative to the page's own address <prefix>:
    '<last part of prefix>/x/lab/print'. A lone '/' and '//host' addresses stay."""
    rel = prefix.rstrip('/').rsplit('/', 1)[-1] + '/x/'
    return _ROOT_ADDRESS.sub(lambda m: m.group(1) + rel + m.group(2) + m.group(1), page)


def target(rest: str, query: str, token: str = LAB_TOKEN) -> str:
    """The lab's address for <prefix>/x/<rest>. Its t is always the lab's own token: the proxy has let the request in
    already, a host may have put its own token in place of the page's t=lab, and the browser's lab cookie is not
    passed on."""
    q = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k != 't']
    return '/' + rest.lstrip('/') + '?' + urlencode([('t', token)] + q)


def lab_key(secret: str) -> str:
    """The cookie's value: made from the host's token, so it lets in the lab only and never gives the token away."""
    return hmac.new(secret.encode(), b'agent-lab proxy', 'sha256').hexdigest()


class Proxy:
    """Starts the lab on demand and passes the host's requests under `prefix` on to it.

    command: () -> (argv, cwd), or None when there is no lab to start (asked on each request, so a host whose
             project changes gets the right lab); argv starts a lab that prints its address on its first line.
    secret:  the host's token, for the cookie.
    page:    the lab's address of the page shown at <prefix>.
    """

    def __init__(self, command, secret: str, prefix: str = '/lab', cookie: str = COOKIE, page: str = PAGE,
                 lab_token: str = LAB_TOKEN):
        self.command = command
        self.secret = secret
        self.prefix = '/' + prefix.strip('/')
        self.cookie = cookie
        self.page = page
        self.lab_token = lab_token
        self._lock = threading.Lock()
        self._labs: dict = {}  # (argv, cwd) -> (Popen, port)
        self._atexit = False

    # the lab process

    def start(self) -> int:
        """The lab's port, started now when it is not running; 0 when there is no lab or it does not start."""
        how = self.command()
        if not how:
            return 0
        argv, cwd = how
        key = (tuple(argv), str(cwd))
        with self._lock:
            p, port = self._labs.get(key, (None, 0))
            if p is not None and p.poll() is None:
                return port
            try:
                p = sp.Popen(list(argv), cwd=cwd, stdout=sp.PIPE, stderr=sp.DEVNULL, stdin=sp.DEVNULL, text=True)
            except OSError:
                return 0
            got: list[str] = []
            t = threading.Thread(target=lambda: got.append(p.stdout.readline()), daemon=True)
            t.start()
            t.join(START_WAIT)
            port = port_of(got[0] if got else '')
            if not port:
                p.kill()
                p.wait()
                return 0
            if not self._atexit:
                atexit.register(self.stop_all)  # the lab ends with the host
                self._atexit = True
            self._labs[key] = (p, port)
            return port

    def stop_all(self) -> None:
        with self._lock:
            for p, _ in self._labs.values():
                if p.poll() is None:
                    p.kill()
                    p.wait()
            self._labs.clear()

    # requests

    def cookie_ok(self, h) -> bool:
        c = SimpleCookie()
        try:
            c.load(h.headers.get('Cookie') or '')
        except Exception:  # noqa: BLE001 - a bad cookie header lets nothing in
            return False
        got = c[self.cookie].value if self.cookie in c else ''
        return bool(got) and hmac.compare_digest(got.encode(), lab_key(self.secret).encode())

    def route(self, h, allowed: bool = False, method: str | None = None) -> bool:
        """Answer a request under the prefix on the host's handler `h` (a BaseHTTPRequestHandler); False, having
        answered nothing, when the path is not the proxy's. `allowed`: the request carries the host's token."""
        method = method or h.command
        path = urlsplit(h.path).path
        inner = self.prefix + '/x/'
        if path != self.prefix and not path.startswith(inner):
            return False
        if not allowed and not self.cookie_ok(h):
            self._unread(h)
            self._send(h, 403, {'ok': False, 'out': 'no token'})
            return True
        if path == self.prefix:  # the page: a body there is not passed on
            self._unread(h)
        port = self.start()
        if not port:
            if path != self.prefix:
                self._unread(h)
            if not self.command():
                self._send(h, 404, {'ok': False, 'out': 'this project has no lab'})
            else:
                self._send(h, 502, {'ok': False, 'out': 'the lab did not start'})
            return True
        if path == self.prefix:
            self._page(h, port)
        else:
            self._forward(h, method, port, target(path[len(inner):], urlsplit(h.path).query, self.lab_token))
        return True

    def _send(self, h, status: int, body: dict) -> None:
        data = json.dumps(body).encode('utf-8')
        h.send_response(status)
        h.send_header('Content-Type', 'application/json')
        h.send_header('Content-Length', str(len(data)))
        h.send_header('Cache-Control', 'no-store')
        h.end_headers()
        if h.command != 'HEAD':
            h.wfile.write(data)

    def _unread(self, h) -> None:
        """Read a request's body that is not passed on, so the connection stays in step; a bad one closes it."""
        try:
            n = int(h.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if 0 < n <= MAX_BODY:
            h.rfile.read(n)
        elif n:
            h.close_connection = True

    def _page(self, h, port: int) -> None:
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        try:
            conn.request('GET', self.page + '?' + urlencode({'t': self.lab_token}))
            r = conn.getresponse()
            body = r.read().decode('utf-8')
            status = r.status
        except (OSError, http.client.HTTPException, UnicodeDecodeError) as e:
            return self._send(h, 502, {'ok': False, 'out': f'the lab did not answer: {type(e).__name__}'})
        finally:
            conn.close()
        if status != 200:
            return self._send(h, 502, {'ok': False, 'out': f'the lab answered {status}'})
        data = rewrite(body, self.prefix).encode('utf-8')
        h.send_response(200)
        h.send_header('Content-Type', 'text/html; charset=utf-8')
        h.send_header('Content-Length', str(len(data)))
        h.send_header('Cache-Control', 'no-store')
        h.send_header('Set-Cookie', f'{self.cookie}={lab_key(self.secret)}; HttpOnly; SameSite=Strict')
        h.end_headers()
        if h.command != 'HEAD':
            h.wfile.write(data)

    def _forward(self, h, method: str, port: int, where: str) -> None:
        try:
            n = int(h.headers.get('Content-Length') or 0)
        except ValueError:
            h.close_connection = True
            return self._send(h, 400, {'ok': False, 'out': 'bad Content-Length'})
        if n > MAX_BODY or n < 0:
            h.close_connection = True
            return self._send(h, 413 if n > 0 else 400, {'ok': False, 'out': 'bad body size'})
        data = h.rfile.read(n) if n else None
        headers = {k: v for k, v in h.headers.items() if k.lower() not in HOP}
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=60)
        try:
            conn.request(method, where, body=data, headers=headers)
            r = conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            conn.close()
            return self._send(h, 502, {'ok': False, 'out': f'the lab did not answer: {type(e).__name__}'})
        try:
            h.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() not in NOT_BACK:
                    h.send_header(k, v)
            if r.getheader('Content-Length') is None:
                h.send_header('Connection', 'close')
                h.close_connection = True
            h.end_headers()
            while chunk := r.read1(65536):
                h.wfile.write(chunk)
                h.wfile.flush()
        except (OSError, http.client.HTTPException):
            h.close_connection = True
        finally:
            conn.close()
