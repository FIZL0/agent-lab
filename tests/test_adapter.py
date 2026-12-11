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
check(hello.start == '/', 'its frame starts at /')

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

# load(): a direct file path, make(), and refusals
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    (tmp / 'page').mkdir()
    (tmp / 'page' / 'a.html').write_text('<p>a</p>')
    (tmp / 'adapter.py').write_text(
        'from lab.adapter import Adapter, Answer\n'
        'def make():\n'
        "    return Adapter(page_dir=__file__.rsplit('/', 1)[0] + '/page', example={'n': 1},\n"
        "                   answers={('POST', '/say'): lambda a, r: Answer.of_json({'said': r.json()['x']}),\n"
        "                            '/text': Answer.of_text('hi')})\n")
    made = load(tmp / 'adapter.py')
    check(made.example() == {'n': 1}, 'make() adapters load, with inline example data')
    said = made.answer(Request('POST', '/say', body=b'{"x": 5}'))
    check(said is not None and said.json() == {'said': 5}, 'a function answer reads the request body')
    text = made.answer(Request('GET', '/text'))
    check(text.body == b'hi' and text.type.startswith('text/plain'), 'a ready Answer is given as it is')
    (tmp / 'bad').mkdir()
    (tmp / 'bad' / 'adapter.py').write_text('X = 1\n')
    try:
        load(tmp / 'bad')
        check(False, 'an adapter.py with neither ADAPTER nor make() is refused')
    except ValueError:
        check(True, 'an adapter.py with neither ADAPTER nor make() is refused')
    try:
        load(tmp / 'none')
        check(False, 'a missing adapter is refused')
    except FileNotFoundError:
        check(True, 'a missing adapter is refused')

sys.exit(1 if FAILED else 0)
