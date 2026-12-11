"""F5: agent-runner's example world. All projects lists three example projects (busy, quiet, off: no run up), each opens
at /p/KEY/, and the busy one has a chat for each chat variation the run page draws. Every chat's feed, history, /live
and terminal answer is fetched through the lab server; none reads as ended but the ended example. The terminal pages
(ttyd's page, the frame script and the lab's socket) need an agent-runner checkout and ttyd: without them that part
skips with a print."""
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab.adapter import load  # noqa: E402
from lab.server import serve  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


adapter = load(ROOT / 'adapters' / 'agent_runner')
srv = serve(adapter, 0)
base = f'http://127.0.0.1:{srv.server_address[1]}'


def get(path, data=None):
    sep = '&' if '?' in path else '?'
    req = urllib.request.Request(base + path + sep + 't=lab', data=data,
                                 headers={'Content-Type': 'application/json'} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8')


def get_json(path, data=None):
    status, text = get(path, data)
    try:
        return status, json.loads(text)
    except ValueError:
        return status, None


try:
    # All projects
    status, home = get_json('/projects')
    keys = [p['key'] for p in (home or {}).get('projects', [])]
    check(status == 200 and home['ok'] and keys == ['busy', 'quiet', 'off'],
          'All projects lists the three example projects: busy, quiet, off')
    states = {p['key']: p['state'] for p in home['projects']}
    check(states == {'busy': 'running', 'quiet': 'idle', 'off': 'off'}, 'they are running, idle and off (no run up)')
    check(all(p['page'] == f'p/{p["key"]}/' for p in home['projects']), 'each one opens at p/KEY/')
    check(all(isinstance(p['today'], dict) and 'landed' in p['today'] for p in home['projects']),
          'each row has what All projects draws (today\'s landed and failed)')
    status, missing = get_json('/p/nowhere/snapshot')
    check(status == 404, 'a project that is not an example is not served')

    snaps = {}
    for key in keys:
        status, snaps[key] = get_json(f'/p/{key}/snapshot')
        check(status == 200 and snaps[key]['up'] == (key != 'off'), f'/p/{key}/snapshot is its run, up: {key != "off"}')
    check(get_json('/snapshot')[1]['sessions'] == snaps['busy']['sessions'], 'the root\'s snapshot is the busy one')

    # every chat variation, in the busy project
    world = adapter.world
    kinds = {}
    for name in [s['name'] for s in snaps['busy']['sessions'] if s['name'][0] == 'c']:
        got = world.chat('busy', name)
        kinds.setdefault(got[1], name)
    want = ('plain', 'question', 'answered', 'sheet', 'agents', 'long', 'error', 'starting', 'resuming', 'ended',
            'dictated', 'picture', 'concept')
    check(all(k in kinds for k in want), 'the busy project has a chat for each variation: ' + ', '.join(want))

    for key in keys:
        for s in snaps[key]['sessions']:
            name = s['name']
            kind = world.chat(key, name)[1]
            status, feed = get_json(f'/p/{key}/feed/{name}')
            check(status == 200 and feed['ok'] and feed['entries'], f'{key} {name} ({kind}): its feed has entries')
            status, hist = get_json(f'/p/{key}/history/{name}')
            check(status == 200 and hist['ok'] and hist['entries'], f'{key} {name}: its history has entries')
            info = world.terminal(key, name, 'lab')
            check('not a session' not in info.get('out', ''), f'{key} {name}: it is a session of the example world')
            ended = not info['ok'] and not info.get('live') and not info.get('resume')
            check(ended == (kind == 'ended'), f'{key} {name}: it reads as ended only if it is the ended example')

    def live(name):
        return get_json(f'/p/busy/live/{name}')[1]

    q = live(kinds['question'])
    check(q['ok'] and q['ask'] and len(q['ask']['options']) == 3, 'the waiting question has three answer buttons')
    check(any(c['chat'] == kinds['question'] for c in snaps['busy']['chat_needs']),
          'the waiting question is under Needs you too')
    a = live(kinds['answered'])
    check(a['ask'] is None and a['answered'], 'the answered question is answered, with no open question')
    sh = live(kinds['sheet'])
    check(sh['ask'] and sh['ask'].get('page'), 'the pick sheet\'s question frames its page')
    status, page = get(f'/p/busy/{sh["ask"]["page"]}')
    check(status == 200 and 'Pick sheet' in page, 'the pick sheet\'s page is served')
    ag = live(kinds['agents'])
    check(ag['status'] == 'busy' and sum(t['kind'] == 'agent' for t in ag['tasks']) == 2
          and any(t['kind'] == 'shell' for t in ag['tasks']), 'the subagents chat works with 2 agents and a shell')
    check(any(e['kind'] == 'tool' for e in get_json(f'/p/busy/feed/{kinds["agents"]}')[1]['entries']),
          'its feed has tool calls')
    check(len(get_json(f'/p/busy/feed/{kinds["long"]}')[1]['entries'][-1]['text']) > 1500, 'the long reply is long')
    check(any(e['kind'] == 'note' and e['what'] == 'error' for e in
              get_json(f'/p/busy/history/{kinds["error"]}')[1]['entries']), 'the error chat\'s history has an error')
    check(live(kinds['starting'])['status'] == 'busy', 'the starting chat is working')
    check(world.terminal('busy', kinds['resuming'], 'lab').get('resume'), 'the resuming chat resumes when opened')
    check(any(e['kind'] == 'you' and e['images'] for e in
              get_json(f'/p/busy/history/{kinds["picture"]}')[1]['entries']), 'the picture chat has a picture')
    check(any('concept/K9' in e['text'] for e in get_json(f'/p/busy/feed/{kinds["concept"]}')[1]['entries']),
          'the concept chat links its concept page')
    status, page = get('/p/busy/concept/K9')
    check(status == 200 and 'Concept K9' in page, 'the concept page is served')
    check(world.screens('busy').get(kinds['concept']) and
          any('\0page/' in r[3] for r in world.screens('busy')[kinds['concept']]),
          'its screen\'s link is made whole in the page (the project\'s address)')

    # taps that start or resume are held, so the page keeps drawing Starting… and Resuming…; nothing else is run
    for name in ('new_control', 'quick_ask', 'resume_chat'):
        status, got = get_json('/p/busy/act', json.dumps({'name': name, 'args': {}}).encode())
        check(status == 200 and got['hold'] and not got['ok'], f'POST /act {name} is held: nothing runs')
    status, _ = get_json('/p/busy/act', b'{"name": "drop", "args": {"tid": "F1"}}')
    check(status == 404, 'POST /act of anything else runs nothing: no answer')

    # the terminal pages
    checkout = Path(os.environ.get('AGENT_RUNNER_CHECKOUT') or Path.home() / 'repos' / 'agent-runner')
    if not (checkout / 'agent_runner' / 'session_frame.py').is_file() or not shutil.which('ttyd'):
        print(f'skip: no agent-runner checkout at {checkout} or no ttyd, so the terminal pages are not made')
    else:
        status, info = get_json(f'/p/busy/terminal/{kinds["plain"]}')
        check(status == 200 and info['ok'] and info['path'] == f't/lab/{kinds["plain"]}/',
              'a live chat\'s terminal is at t/lab/NAME/')
        status, page = get(f'/p/busy/t/lab/{kinds["plain"]}/')
        check(status == 200 and 'window.WebSocket=LabSocket' in page and 'window.arLine' in page,
              'its page is ttyd\'s, with the lab\'s socket and the frame script')
        check(page.index('LabSocket') < page.index('window.arLine'), 'the lab\'s socket goes in ahead of the frame script')
        check(f'"{kinds["plain"]}"' in page and '__LAB_CHAT_NAME__' not in page, 'the page carries the chat\'s name')
        check('Can we rename greet' in page, 'the page holds the chat\'s screen')
        check(get_json(f'/p/busy/t/lab/{kinds["plain"]}/token')[1] == {'token': ''}, 'ttyd\'s token is answered')
        status, info = get_json(f'/p/busy/terminal/{kinds["ended"]}')
        check(status == 200 and not info['ok'] and not info['resume'], 'the ended chat has no terminal')
finally:
    srv.stop()

sys.exit(1 if FAILED else 0)
