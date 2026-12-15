"""What a project gives the lab: the adapter.

A project plugs into the lab through one adapter. The adapter says:
- `page_dir`: the folder of the project's page files, served as they are;
- `watch()`: the files whose change reloads the page (by default every file in `page_dir`);
- `example()`: its example data, the fake state the page is shown on;
- `answer(request)`: a fake answer to each request the page sends, or None for "not mine" (the lab says 404).

The lab never reaches the project's real state: every request the page sends is answered here.

A project's adapter lives in a file `adapter.py` that defines `ADAPTER` (an Adapter); `load(path)` reads it. See examples/hello/ for the smallest one.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Request:
    """A request the page sent: method, path (no query), query parameters, body bytes."""
    method: str
    path: str
    query: dict = field(default_factory=dict)
    body: bytes = b''

    def json(self):
        """The body read as JSON (None when empty)."""
        return json.loads(self.body) if self.body else None


@dataclass
class Answer:
    """A fake answer: status, content type, body bytes."""
    status: int = 200
    type: str = 'application/json'
    body: bytes = b''

    @classmethod
    def of_json(cls, data, status: int = 200) -> 'Answer':
        return cls(status, 'application/json', json.dumps(data).encode('utf-8'))

    @classmethod
    def of_text(cls, text: str, status: int = 200, type: str = 'text/plain; charset=utf-8') -> 'Answer':
        return cls(status, type, text.encode('utf-8'))

    def json(self):
        return json.loads(self.body)


class Adapter:
    """A project's adapter. Subclass it, or give `page_dir`, `example` and `answers` to the constructor.

    `answers` maps (method, path) to an Answer, a JSON-able value, or a function (adapter, request) -> Answer;
    a bare path key means GET. A function that returns None has no answer for that request.
    `example` is the data itself, or a Path to a JSON file holding it.
    """

    name = 'project'
    page_dir: Path
    _example = None
    _answers: dict = {}

    def __init__(self, page_dir=None, example=None, answers=None, name: str | None = None):
        if page_dir is not None:
            self.page_dir = Path(page_dir)
        self._example = example
        self._answers = {}
        for key, value in (answers or {}).items():
            self._answers[('GET', key) if isinstance(key, str) else (key[0].upper(), key[1])] = value
        if name:
            self.name = name

    def watch(self) -> list[Path]:
        """The files whose change reloads the page: every file under page_dir, sorted."""
        return sorted(p for p in Path(self.page_dir).rglob('*') if p.is_file())

    def example(self):
        """The example data the page is shown on: a fresh copy each call, so a change stays local."""
        data = self._example
        if isinstance(data, Path):
            return json.loads(Path(data).read_text(encoding='utf-8'))
        return json.loads(json.dumps(data)) if data is not None else None

    def answer(self, request: Request) -> Answer | None:
        """The fake answer to a page request, or None when the adapter has none."""
        got = self._answers.get((request.method.upper(), request.path))
        if got is None:
            return None
        if callable(got):
            got = got(self, request)
            if got is None:
                return None
        return got if isinstance(got, Answer) else Answer.of_json(got)


def load(path) -> Adapter:
    """The adapter in `path` (an adapter.py, or a folder holding one)."""
    path = Path(path)
    if path.is_dir():
        path = path / 'adapter.py'
    if not path.is_file():
        raise FileNotFoundError(f'no adapter at {path}')
    root = str(Path(__file__).resolve().parent.parent)  # so the adapter's `from lab.adapter import ...` works
    if root not in sys.path:
        sys.path.insert(0, root)
    spec = importlib.util.spec_from_file_location(f'lab_adapter_{abs(hash(str(path.resolve())))}', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, 'ADAPTER'):
        raise ValueError(f'{path} defines no ADAPTER')
    got = mod.ADAPTER
    if not isinstance(got, Adapter):
        raise TypeError(f'{path} gave {type(got).__name__}, not a lab Adapter')
    return got


class StaticPage(Adapter):
    """F30: a page with no adapter (agent-lab --page PATH): its files served as they are, no example data, no fake
    answers. PATH is a folder of page files, or one .html file: then its folder is page_dir and / is that file."""

    def __init__(self, path):
        path = Path(path).resolve()
        if path.is_dir():
            self.file = None
            super().__init__(page_dir=path, name=path.name)
        elif path.is_file():
            self.file = path
            super().__init__(page_dir=path.parent, name=path.stem)
        else:
            raise FileNotFoundError(f'no page at {path}')

    def answer(self, request: Request) -> Answer | None:
        if self.file is not None and request.method.upper() == 'GET' and request.path == '/':
            # T25: read it from the current page_dir, which the chat moves to its lab worktree, where the agent edits
            return Answer(200, 'text/html; charset=utf-8', (Path(self.page_dir) / self.file.name).read_bytes())
        return None
