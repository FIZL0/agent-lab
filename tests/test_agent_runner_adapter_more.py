"""F16: agent-runner's adapter answers the run page's other requests (/settings, /tools, /logins, /commands,
/feed/NAME, /history/NAME, /live/NAME, /task/ID, /page-links, /access, /https-offer) from the busy example run,
with a 200 and JSON, and never from a real run. Needs no agent-runner checkout: the answers are made here."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab.adapter import Request, load  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


adapter = load(ROOT / 'adapters' / 'agent_runner')
busy = adapter.example()
chat = next(s for s in busy['sessions'] if s['name'].startswith('c'))
slot = next(s for s in busy['sessions'] if s.get('task'))
queued = busy['queue'][0]['id']
need = busy['needs'][0]['id']


def ask(path, method='GET'):
    got = adapter.answer(Request(method, path))
    if got is None:
        return None, None
    try:
        return got.status, json.loads(got.body) if got.type.startswith('application/json') else None
    except ValueError:
        return got.status, None


ASKED = ['/settings', '/tools', '/logins', '/commands', f'/feed/{chat["name"]}', f'/history/{chat["name"]}',
         f'/live/{slot["name"]}', f'/task/{queued}', '/page-links', '/access', '/https-offer']
answers = {}
for path in ASKED:
    status, data = ask(path)
    answers[path] = data
    check(status == 200 and data is not None, f'GET {path} gets a 200 with JSON')

s = answers['/settings']
check(s.get('ok') is True and len(s.get('tables', [])) >= 3 and s.get('groups'),
      '/settings holds the demo project\'s settings tables and groups')
check(answers['/tools'].get('ok') is True and isinstance(answers['/tools'].get('machines'), list), '/tools has its machines')
logins = answers['/logins']
check(logins.get('ok') is True and any(p['name'] == 'claude' for p in logins.get('providers', [])),
      '/logins lists the providers, claude among them')
cmds = answers['/commands']
check(isinstance(cmds, list) and len(cmds) > 5 and all({'name', 'desc'} <= set(c) for c in cmds),
      '/commands lists the slash commands with a name and words each')
feed = answers[f'/feed/{chat["name"]}']
check(feed.get('ok') is True and feed['name'] == chat['name'] and feed['entries'][0]['kind'] == 'you'
      and adapter.world.feed('busy', chat['name']) == feed, '/feed/NAME is that chat\'s talk, from the example world (F5)')
hist = answers[f'/history/{chat["name"]}']
check(hist.get('ok') is True and {'before', 'since', 'reset', 'more'} <= set(hist)
      and hist['entries'][0]['kind'] == 'you' and {e['kind'] for e in hist['entries']} <= {'you', 'say', 'tool', 'note'},
      '/history/NAME is a page of history entries')
live = answers[f'/live/{slot["name"]}']
check(live.get('ok') is True and live['status'] == 'busy', '/live/NAME says a running slot is at work')
task = answers[f'/task/{queued}']
check(task.get('ok') is True and f'**{queued}**' in task['text'], '/task/ID gives a queued task\'s line')
status, data = ask(f'/task/{need}')
check(status == 200 and data['ok'] and f'**{need}**' in data['text'], '/task/ID gives a Needs you task\'s line')
status, data = ask(f'/task/{slot["task"]}')
check(status == 200 and data['ok'] and slot['title'] in data['text'], '/task/ID gives a running slot\'s task')
check(answers['/access']['mode'] in answers['/access']['modes'], '/access gives a sign-in mode it offers')
check(isinstance(answers['/page-links'].get('links'), list), '/page-links gives a list of links')
check('offer' in answers['/https-offer'] and 'state' in answers['/https-offer'], '/https-offer says whether to offer')

# names and ids the example has not: the answers a run gives for them
for path in ('/feed/c999', '/history/c999', '/live/c999', '/task/Z999', '/task/nonsense'):
    status, data = ask(path)
    check(status == 200 and data.get('ok') is False, f'GET {path} (not in the example) says no, as a run does')
check(ask('/feed/')[0] is None and ask('/tools', 'POST')[0] is None, 'an empty name and a POST get no answer')

# made from the busy example, every chat and slot of it
for row in busy['sessions']:
    status, data = ask(f'/feed/{row["name"]}')
    if not (status == 200 and data['ok']):
        check(False, f'/feed/{row["name"]} answers')
        break
else:
    check(True, f'/feed/NAME answers for each of the example\'s {len(busy["sessions"])} chats and slots')

# the saved answers keep nothing of the machine they were made on
saved = (ROOT / 'adapters' / 'agent_runner' / 'answers.json').read_text(encoding='utf-8')
check(not re.search(r'"/home/|"/Users/', saved), 'answers.json names no home folder of a machine')
check(json.loads(saved)['tools']['tools'] == [], 'answers.json holds no device of a machine')

# the answers come from the adapter's files only: no run is reached
text = (ROOT / 'adapters' / 'agent_runner' / 'answers.py').read_text(encoding='utf-8')
check(not re.search(r'urllib|socket|subprocess|import agent_runner|from agent_runner', text),
      'answers.py reaches no run: no network, process or agent-runner code')

sys.exit(1 if FAILED else 0)
