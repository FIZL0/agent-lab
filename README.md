# agent-lab

The lab: open a project's web page on fake example data, at phone / tablet / wide widths, with live reload when
its page files change, and a chat beside it whose agent sees the page and changes it live.

Any project can use it: the project gives the lab its page, its example data and its fake answers; the lab never
reaches or changes the project's real state. agent-runner is its first user (its run page).

The lab can fake the page going to the background: leave the tab or lock the phone for a chosen time, then wake.
`python3 -m lab.sleep URL` does it from a command line, for the chat's agent.

The lab chat's agent can see the person's screen in a headless browser of its own: `python3 -m lab.view URL shot` takes a screenshot at the person's width, page address and scroll; `python3 -m lab.view URL record --tap SEL` taps an element and keeps every frame painted after it, and lists the long frames (a stutter). `python3 -m lab.view URL screen` prints what the person's frame shows. When the agent edits the page, the person's frame reloads by itself.

To start the lab, run `python3 -m lab --adapter PATH` from the agent-lab folder. PATH is the project's adapter.py, or
the folder that holds it. Add `--chat` for the lab chat. `--port N` sets the port: 8790 by default, or 8791 with
`--chat`; 0 picks a free port. `--bind ADDR` sets the address, 127.0.0.1 by default. It prints the URL to open.
Example: `python3 -m lab --adapter examples/hello`.

A page with no adapter (a concept page, a mock-up): `python3 -m lab --page PATH`, where PATH is an .html file or a
folder of page files. The lab serves them as they are, with no example data and no fake answers (any other request gets
a 404). `--chat` (the page must sit in a git checkout), live reload and the phone / tablet / wide widths work as with an adapter.
Example: `agent-lab --page concept.html --chat`.

## Install

The recommended way to run the lab is the installed one, because it updates itself. Install it once, as a command
you can run from any project folder:

    pipx install git+https://github.com/FIZL0/agent-lab
    # or: uv tool install git+https://github.com/FIZL0/agent-lab

Then, from your project's folder, write an `adapter.py` (below) and run `agent-lab --adapter PATH`, with no
`--no-update`. It takes the same options as `python3 -m lab`: `agent-lab --adapter . --chat` starts the lab chat on
the adapter in this folder.

An installed lab updates itself: on start and then every hour it looks for a newer release, and when one is out and
no chat reply is in progress, it installs it and starts again. Updates arrive only when a new release tag (`vX.Y.Z`)
is published; a commit on the main branch alone changes nothing for an installed lab.

A lab run from a git checkout (`python3 -m lab ...`), or started with `--no-update` (or `AGENT_LAB_NO_UPDATE=1`, as
agent-runner's `web_lab.py` does now), never updates itself: it stays on the code it started with.

See the installed version:

    pipx list | grep agent-lab
    python3 -c "from importlib.metadata import version; print(version('agent-lab'))"

Update by hand: `pipx upgrade agent-lab` (or `uv tool upgrade agent-lab`).

## Launch it: the one way, for every project and host

From the project's folder:

    agent-lab open --adapter . --chat --tailnet

It finds the project's adapter (`adapter.py`, `lab/adapter.py` or `tools/lab/adapter.py`), starts the Lab in the
background (or finds it running), serves it over HTTPS on the tailnet with `tailscale serve`, on a port of its own
for that project (10100-10899, the same every time), and prints that `https://<machine>.<tailnet>.ts.net:<port>/...`
URL: it opens on a phone, with the page at the root of its own address. The Lab stops by itself after 15 minutes
unused, and its tailnet address goes with it; `agent-lab stop --adapter .` stops it now.

**For hosts** (agent-runner's Tools page, a project's script): run `agent-lab open --adapter <project> --chat
--tailnet --json` and link the `url` it prints (`{"url", "local", "tailnet"}`). With Tailscale not up it exits 3 and
gives the local URL. Do not put the Lab behind your own web server under a prefix: its page and the project's page
use root addresses. `lab/proxy.py` is that old way, kept only for hosts not yet moved.

## The rule

The lab never reaches or changes a project's real state. Every request the page sends is answered by the project's
adapter, from its example data. Nothing goes to the real server, files or database.

## Write an adapter

A project plugs in with one file, `adapter.py`, that defines `ADAPTER`. It gives the lab three things:
- **Page dir** (`page_dir`): the folder of the page's files. The lab serves them as they are, and reloads the page when one changes. `watch()` can name other files to watch.
- **Example data** (`example`): the fake state the page is shown on. Give the data, or the path of a JSON file.
- **Fake answers** (`answers`): one answer for each request the page sends. The key is a path (GET) or `(method, path)`. The value is JSON data, an `Answer`, or a function `(adapter, request)` that returns one. A request with no answer gets a 404.

The smallest one is `examples/hello/adapter.py`:

```python
from pathlib import Path
from lab.adapter import Adapter

HERE = Path(__file__).resolve().parent

ADAPTER = Adapter(
    name='hello',
    page_dir=HERE / 'page',
    example=HERE / 'hello.json',
    answers={'/hello': lambda adapter, request: adapter.example()},
)
```

For more, subclass `Adapter`. agent-runner's adapter, `adapters/agent_runner/`, is a full one. The lab core holds
nothing about any one project.

## A lab of a lab

`python3 -m lab --adapter adapters/agent_lab --chat` opens the lab chat on the lab itself: its page is the lab's own
chat page, chat list and frame (the files in `lab/`), showing agent-runner's run page inside. Ask the outer chat for a
change to the lab's page and watch the inner lab reload with it. The inner lab answers from example data: no chat or
agent starts inside it.

Status: the lab, the lab chat, the sleep fake, the agent's view, the example project and agent-runner's adapter are in. `python3 -m lab` starts them.
