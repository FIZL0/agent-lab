"""F10: lab/proxy.py behind a small host web server: the lab started on demand, requests under /lab/x/ passed on behind
the host's token and the proxy's cookie, and the lab page's root addresses made relative. Ported from agent-runner's
tests/test_web_lab.py and tests/test_lab_proxy.py."""
import http.client
import json
import sys
import tempfile
import textwrap
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit
import threading

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import proxy  # noqa: E402

HELLO = ROOT / 'examples' / 'hello'
HOST_TOKEN = 'hosttoken'
fails = 0


def check(name, ok):
    global fails
    print(('ok   ' if ok else 'FAIL ') + name)
    fails += not ok


# the address rules, no server needed (from test_web_lab.py)
check('the page\'s own t=lab', proxy.target('', 't=lab') == '/?t=lab')
check('a host\'s token in t is replaced by the lab\'s', proxy.target('', 't=HOSTTOKEN') == '/?t=lab')
check('other words stay', proxy.target('', 't=HOSTTOKEN&a=1') == '/?t=lab&a=1')
check('no t: the lab\'s token is added', proxy.target('lab/print', '') == '/lab/print?t=lab')
check('a query without t keeps its words', proxy.target('events', 'since=3') == '/events?t=lab&since=3')
check('the port is read from the lab\'s first line', proxy.port_of('lab: http://127.0.0.1:8123/lab?t=lab\n') == 8123)
check('no port in a line: 0', proxy.port_of('Traceback (most recent call last):') == 0)
page = """<iframe src="/?t=lab"></iframe><script>fetch('/lab/print');x.split('/');y='//cdn.example/a.js'</script>"""
got = proxy.rewrite(page)
check('root addresses become relative under lab/x/',
      'src="lab/x/?t=lab"' in got and "fetch('lab/x/lab/print')" in got)
check('a lone / and //host stay', "split('/')" in got and "'//cdn.example/a.js'" in got)
other = "x.replace('/a b', '');r=new RegExp('/\\\\d+');"
check('a quoted text with a space or a backslash stays', proxy.rewrite(other) == other)
check('under another prefix, its last part leads', "fetch('play/x/lab/print')" in proxy.rewrite(page, '/p/play'))
src = (ROOT / 'lab' / 'proxy.py').read_text(encoding='utf-8')
check('no agent-runner imports', 'agent_runner' not in src)


class Host(BaseHTTPRequestHandler):
    """The host web server: its own token in ?t, the proxy first, its own 404 for the rest."""
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def _handle(self):
        q = parse_qs(urlsplit(self.path).query)
        if self.server.proxy.route(self, allowed=q.get('t') == [HOST_TOKEN]):
            return
        self.send_response(404)
        self.send_header('Content-Length', '4')
        self.end_headers()
        self.wfile.write(b'host')

    do_GET = do_HEAD = do_POST = _handle


def host(px):
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Host)
    srv.daemon_threads = True
    srv.proxy = px
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def get(port, path, method='GET', headers=None, body=None, read=True):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=40)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    data = r.read() if read else r.read1(4096)
    c.close()
    return r, data


# a fake lab: echoes what reached it, and an event stream with no Content-Length
FAKE = textwrap.dedent('''
    import json, sys, time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *a): pass
        def do_GET(self):
            if self.path.startswith('/events'):
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                self.wfile.write(b'data: hi\\n\\n'); self.wfile.flush(); time.sleep(0.3)
                self.close_connection = True
                return
            n = int(self.headers.get('Content-Length') or 0)
            body = json.dumps({'path': self.path, 'method': self.command, 'body': self.rfile.read(n).decode(),
                               'headers': {k.lower(): v for k, v in self.headers.items()}}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Set-Cookie', 'lab_t=lab; Path=/')
            self.end_headers()
            self.wfile.write(body)
        do_POST = do_GET
    s = ThreadingHTTPServer(('127.0.0.1', 0), H)
    print('lab: http://127.0.0.1:%d/lab?t=lab' % s.server_address[1], flush=True)
    s.serve_forever()
''')

tmp = Path(tempfile.mkdtemp(prefix='lab-proxy-test-'))
(tmp / 'fake_lab.py').write_text(FAKE, encoding='utf-8')
(tmp / 'silent.py').write_text('print("no address here", flush=True)\n', encoding='utf-8')

which = {'cmd': proxy.lab_command(HELLO)}
px = proxy.Proxy(lambda: which['cmd'], HOST_TOKEN)
srv = host(px)
P = srv.server_address[1]
try:
    # the real lab (lab/server.py) for examples/hello, from test_lab_proxy.py
    r, _ = get(P, '/lab')
    check('the lab needs the host\'s token', r.status == 403)
    r, _ = get(P, '/lab/x/lab/print')
    check('its inner addresses need the token or the cookie too', r.status == 403)
    r, _ = get(P, '/lab/x/hello', 'POST', {'Content-Type': 'application/json'}, b'{"a": 1}')
    check('a refused POST is answered (its body read)', r.status == 403)
    check('nothing started before a request got in', not px._labs)
    r, b = get(P, '/elsewhere')
    check('other paths are the host\'s', r.status == 404 and b == b'host')
    r, b = get(P, '/lab?t=' + HOST_TOKEN)
    text = b.decode()
    check('the lab page comes back (started on demand)', r.status == 200 and 'id="f"' in text and len(px._labs) == 1)
    check('its addresses are under lab/x',
          "'lab/x/lab/print'" in text and "'/lab/" not in text and 'src="lab/x/?t=' in text)
    cookie = (r.getheader('Set-Cookie') or '').split(';')[0]
    check('it sets the proxy cookie, which is not the host\'s token',
          cookie == f'{proxy.COOKIE}={proxy.lab_key(HOST_TOKEN)}' and HOST_TOKEN not in cookie)
    h = {'Cookie': cookie}
    r, b = get(P, '/lab/x/lab/print', headers=h)
    check('the reload print passes through', r.status == 200 and len(b.strip()) == 12)
    r, b = get(P, '/lab/x/?t=' + HOST_TOKEN, headers=h)
    check('the framed page passes through, the host\'s token swapped for the lab\'s',
          r.status == 200 and b'<html' in b.lower())
    # F18: the hello page asks 'hello' by a relative address; from /lab/x/ that is /lab/x/hello
    framed_at = '/lab/x/?t=' + HOST_TOKEN
    asks = urljoin(framed_at, 'hello')
    check('the hello page asks hello by a relative address, which resolves under /lab/x/',
          b"fetch('hello')" in b and asks == '/lab/x/hello')
    r, b = get(P, asks, headers=h)
    check('the adapter\'s answer passes through', r.status == 200 and json.loads(b) == json.loads(
        (HELLO / 'hello.json').read_text(encoding='utf-8')))
    check('the lab\'s own cookie is not passed back', r.getheader('Set-Cookie') is None)
    r, b = get(P, '/lab/x/hello', 'POST', {**h, 'Content-Type': 'application/json'}, b'{"a": 1}')
    check('a POST passes through: the lab\'s own answer (hello answers GET only)', r.status == 404 and b == b'not found')
    r, _ = get(P, '/lab/x/', headers={'Cookie': f'{proxy.COOKIE}=wrong'})
    check('a wrong cookie is refused', r.status == 403)
    r, _ = get(P, '/lab/x/', headers={'Cookie': 'bad"cookie;;=='})
    check('a bad cookie header is refused', r.status == 403)
    r, _ = get(P, '/lab/x/hello', headers={**h, 'Content-Length': 'x'})
    check('a bad Content-Length gets 400', r.status == 400)
    first = next(iter(px._labs.values()))[0]
    get(P, '/lab/x/lab/print', headers=h)
    check('the running lab is used again', len(px._labs) == 1 and first.poll() is None)

    # a lab of the host's own: what reaches it, and a stream
    which['cmd'] = ([sys.executable, str(tmp / 'fake_lab.py')], tmp)
    r, b = get(P, '/lab/x/echo?t=' + HOST_TOKEN + '&a=1', 'POST',
               {**h, 'X-Token': HOST_TOKEN, 'Authorization': 'x', 'Content-Type': 'text/plain'}, b'body')
    seen = json.loads(b)
    check('another command starts its own lab', r.status == 200 and len(px._labs) == 2)
    check('the lab gets its own token, not the host\'s', seen['path'] == '/echo?t=lab&a=1')
    check('the host\'s cookie and tokens stay behind', not {'cookie', 'x-token', 'authorization'} & set(seen['headers']))
    check('the body passes through', seen['body'] == 'body' and seen['method'] == 'POST')
    r, b = get(P, '/lab/x/events', headers=h, read=False)
    check('an event stream passes through',
          r.status == 200 and (r.getheader('Content-Type') or '').startswith('text/event-stream') and b'data: hi' in b)

    which['cmd'] = ([sys.executable, str(tmp / 'silent.py')], tmp)
    r, _ = get(P, '/lab?t=' + HOST_TOKEN)
    check('a lab that prints no address: 502', r.status == 502)
    which['cmd'] = None
    r, _ = get(P, '/lab?t=' + HOST_TOKEN)
    check('no lab: 404', r.status == 404)
    labs = [p for p, _ in px._labs.values()]
    px.stop_all()
    check('stop_all ends the labs', labs and all(p.poll() is not None for p in labs) and not px._labs)
finally:
    px.stop_all()
    srv.shutdown()
    srv.server_close()
    for f in ('fake_lab.py', 'silent.py'):
        (tmp / f).unlink()
    tmp.rmdir()

sys.exit(1 if fails else 0)
