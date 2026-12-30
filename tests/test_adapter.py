"""F6: the adapter interface. Loads examples/hello and gets its page, watched files, example data and answers."""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab.adapter import Adapter, Answer, Request, load  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


hello = load(ROOT / 'examples' / 'hello')
check(isinstance(hello, Adapter) and hello.name == 'hello', 'examples/hello loads as an Adapter named hello')
check((hello.page_dir / 'index.html').is_file(), 'its page dir holds index.html')
check([p.name for p in hello.watch()] == ['index.html'], 'its watched files are the page files')

data = hello.example()
check(data.get('greeting') == 'Hello from the lab', 'its example data reads from hello.json')
data['greeting'] = 'changed'
check(hello.example()['greeting'] == 'Hello from the lab', 'a change to the example data stays local')

got = hello.answer(Request('GET', '/hello'))
check(isinstance(got, Answer) and got.status == 200 and got.type == 'application/json', '/hello gets a JSON answer')
check(got.json()['items'] == ['one', 'two', 'three'], 'the answer is the example data')
check(hello.answer(Request('get', '/hello')) is not None, 'the method is matched in any case')
check(hello.answer(Request('POST', '/hello')) is None, 'POST /hello has no answer')
check(hello.answer(Request('GET', '/nope')) is None, 'an unknown request has no answer')
check([o.name for o in hello.options] == ['language'] and hello.picked == {'language': 'en'},
      'hello declares one option, language, picked en by default')
check(hello.answer(Request('GET', '/hello', options={'language': 'fr'})).json()['greeting'] == 'Bonjour du labo',
      'its answer follows the picked language')

# load(): a direct file path, inline data, function answers, and refusals
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    (tmp / 'page').mkdir()
    (tmp / 'page' / 'a.html').write_text('<p>a</p>')
    (tmp / 'adapter.py').write_text(
        'from lab.adapter import Adapter, Answer\n'
        "ADAPTER = Adapter(page_dir=__file__.rsplit('/', 1)[0] + '/page', example='just text',\n"
        "                  answers={('POST', '/say'): lambda a, r: Answer.of_json({'said': r.json()['x']}),\n"
        "                           '/maybe': lambda a, r: None,\n"
        "                           '/text': Answer.of_text('hi')})\n")
    made = load(tmp / 'adapter.py')
    check(made.example() == 'just text', 'a plain string is inline example data, not a file')
    said = made.answer(Request('POST', '/say', body=b'{"x": 5}'))
    check(said is not None and said.json() == {'said': 5}, 'a function answer reads the request body')
    check(made.answer(Request('GET', '/maybe')) is None, 'a function that returns None has no answer')
    text = made.answer(Request('GET', '/text'))
    check(text.body == b'hi' and text.type.startswith('text/plain'), 'a ready Answer is given as it is')

    class Bare(Adapter):
        def __init__(self):
            self.page_dir = tmp / 'page'
    bare = Bare()
    check(bare.example() is None and bare.answer(Request('GET', '/x')) is None,
          'a subclass that skips the base constructor still works')
    (tmp / 'bad').mkdir()
    (tmp / 'bad' / 'adapter.py').write_text('X = 1\n')
    try:
        load(tmp / 'bad')
        check(False, 'an adapter.py with no ADAPTER is refused')
    except ValueError:
        check(True, 'an adapter.py with no ADAPTER is refused')
    try:
        load(tmp / 'none')
        check(False, 'a missing adapter is refused')
    except FileNotFoundError:
        check(True, 'a missing adapter is refused')

sys.exit(1 if FAILED else 0)
