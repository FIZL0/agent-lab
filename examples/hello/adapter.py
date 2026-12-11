"""The smallest adapter: one HTML page that asks /hello, and one JSON answer to it."""
from pathlib import Path

from lab.adapter import Adapter

HERE = Path(__file__).resolve().parent

ADAPTER = Adapter(
    name='hello',
    page_dir=HERE / 'page',
    example=HERE / 'hello.json',
    answers={'/hello': lambda adapter, request: adapter.example()},
)
