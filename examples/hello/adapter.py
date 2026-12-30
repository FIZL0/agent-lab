"""The smallest adapter: one HTML page that asks /hello, and one JSON answer to it. Its one option (F45), `language`,
shows the page in another form: the lab's options bar switches it, and the answer reads it from request.options."""
from pathlib import Path

from lab.adapter import Adapter, Option

HERE = Path(__file__).resolve().parent
GREETINGS = {'en': 'Hello from the lab', 'fr': 'Bonjour du labo', 'de': 'Hallo aus dem Labor'}


def hello(adapter, request):
    data = adapter.example(request.options)
    data['greeting'] = GREETINGS[request.options.get('language', 'en')]
    return data


ADAPTER = Adapter(
    name='hello',
    page_dir=HERE / 'page',
    example=HERE / 'hello.json',
    answers={'/hello': hello},
    options=[Option('language', ['en', 'fr', 'de'])],
)
