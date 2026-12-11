# The move: agent-runner's lab into runner-lab

Source (in agent-runner): `tools/lab.py` (F704a), `tools/lab_chat.py` (F704b), `agent_runner/web_lab.py` (F709), and
tests `test_lab.py`, `test_lab_chat.py`, `test_lab_proxy.py`, `test_lab_shots.py`, `test_web_lab.py`, plus the fixture
`tests/fixtures/lab/busy.json`.

Short answer:
- Most of the lab is already project-neutral: the frame, width switch, reload watcher, chat pane, agent turn loop.
- What ties it to agent-runner is *how it gets the page and the fake answers*: it patches `agent_runner.web` in place.
- The move is: core talks to an **adapter** (page files, snapshot, fake answers); agent-runner's adapter wraps `web`.
- `web_lab.py` (the run page's proxy to the lab) is agent-runner-only and stays in agent-runner.

Legend: **core** = runner-lab core; **adapter** = agent-runner's adapter (in runner-lab's `adapters/agent-runner/`, per AGENTS.md's layout);
**stays** = remains in agent-runner.

## tools/lab.py

| Item | Goes to | Why / what it needs from agent-runner |
|---|---|---|
| `ROOT`, `sys.path.insert` | adapter | the checkout to serve; core takes the project root as an argument |
| `FIXTURE` (path) | adapter | the example data's place; core takes `--fixture` |
| `TOKEN = 'lab'` | core | lab's own token for its frame; the adapter's server must accept it |
| `WIDTHS` | core | phone 390 / tablet 820 / wide 1280; also in test_lab_shots |
| `LOOK` | core | poll interval for page files |
| `page_print()` | core, with the file list from the adapter | hashes page files. Needs: `web.PAGE_DIR`, `web_page.html` beside `web.py`. The adapter gives "the files to watch" |
| `Lab` (class) | split | **core**: fixture load, `lock`, `print`, `fresh()` change detection, `snapshot()` copy. **adapter**: what "reload the page" means: it sets `W.PAGE_TEXT`, `W.PAGE_PRINT`, `web_urls.PAGE_TEXT`, `web_urls.PAGE_PRINT` from `W.PAGE.read_text`. Also `snapshot()` stamps `page=W.PAGE_PRINT`, `boot=W.BOOT`, `restart_needed=''` (adapter) |
| `FRAME`, `frame_html()` | core | pure HTML/JS: width buttons, iframe at `/?t=TOKEN`, polls `/lab/print`. The iframe's start URL is an adapter setting |
| `serve()` | split | **core**: the `/lab` and `/lab/print` routes, the watch thread, the stop event. **adapter**: patches `W.Handler.do_GET`, calls `W.serve(TOKEN, port, bind, snap=...)`, calls `srv.snaps.fresh()` on change. Core wants an adapter that returns a server with `.stopped`, `.stop()`, `.server_address`. The `/goals` stub is a *fake answer*: **adapter** |
| `make_fixture()` | adapter | builds the busy snapshot from agent-runner's demo project: needs `demo.make`, `state.init`, `W.run_snapshot` and knows the snapshot's keys (`queue`, `needs`, `sessions`, `concepts`, `needs_digest`). Core only gets a "make example data" hook |
| `Lab.__init__`, inner `do_get` and `watch` of `serve()` | with their parent row | they are part of it, placed as it is |
| `main()` | core (cli), adapter picks the project | args `--port`, `--bind`, `--fixture`, `--make-fixture`. Default port 8790 |

## tools/lab_chat.py

| Item | Goes to | Why / what it needs from agent-runner |
|---|---|---|
| `W = L.W`, `web_urls = L.web_urls`, `ROOT = L.ROOT` | adapter | lab_chat reuses lab's `web` handle and checkout root; in core both come from the adapter |
| `Chat.__init__`, inner `go` of `say()`, inner `do_get` and `do_post` of `serve()` | with their parent row | they are part of it, placed as it is |
| `AGENT` | core | `claude -p --permission-mode acceptEdits`; overridable (tests pass a fake) |
| `PLAN` | adapter | `run plan add F`: files a task; the project's own task tool |
| `tap_line()` | core | formats a tapped element: pure |
| `Chat` (class): `add`, `tap`, `say`, `changed` | core | lines, taps, queue of messages, one agent at a time. `changed()` stages with `git add -A -- agent_runner`: the folder name is an **adapter** setting |
| `Chat.make_worktree()` | core, folder from the adapter | `git worktree add -b lab/<time>` under `.runner/lab/`; then `point()` (adapter) |
| `Chat.prompt()` | split | core wraps the taps and the ask. The first sentence (only `agent_runner/page/` and `web_page.html`; read `docs/STYLE.md`) is **adapter** text |
| `Chat.keep()` | split | core: commit, `git format-patch`, save patch, file a task, report. **adapter**: the task text, `--files`, `--pri normal`, the patch folder `.runner/lab/` and the plan command |
| `point()` | adapter | rebinds `W.PAGE_DIR`, `W.PAGE = W.PageFile(...)`, `web_urls.PAGE_DIR`, `web_urls.PAGE` (and `L.W.PAGE_DIR`, the same module, so no effect). This is the main thing agent-runner's `web` must offer: a way to be re-pointed at another page folder |
| `CHAT` (HTML/CSS/JS), `chat_html()` | core | tap mode, chat lines, Keep it. Needs only the frame's ids `f`, `lab` |
| `serve()` | split | **core**: routes `/lab/chat`, `/lab/chat/lines`, `/lab/chat/tap\|say\|keep`. **adapter**: replaces `L.page_print`, wraps `W.Handler.do_GET` and `do_POST` |
| `_print()` | adapter | hashes `W.PAGE_DIR` and `W.PAGE.frame` (near copy of `page_print`, but it watches `W.PAGE.frame`, which follows `point()` into the lab worktree, where `page_print` watches the `web_page.html` beside `web.py`: merge both into one core function fed by the adapter's file list, or it watches the wrong file) |
| `main()` | core (cli) | default port 8791 |

## agent_runner/web_lab.py

All of it **stays in agent-runner**: it is the run page's own proxy, so a phone can reach a lab that only listens on
127.0.0.1. It is an agent-runner feature that *uses* the lab, not part of it. Two points for the lab core:
- It starts the lab as a subprocess and reads its printed `lab chat: http://host:PORT/lab/chat` line for the port.
  Core must keep that line and `--port 0`.
- It relies on the lab's root addresses (`'/lab/…'`, `"/?t=`), which `rewrite()` turns into relative ones. Core must
  keep using these, or the adapter owns the rewrite.

| Item | Goes to | Needs |
|---|---|---|
| `LAB_TOKEN`, `COOKIE`, `SCRIPT`, `HOP` | stays | `LAB_TOKEN` must equal the core's `TOKEN`; `SCRIPT` is the new launch path |
| `root()` | stays | `state.C.root` |
| `here()` | stays | checks `tools/lab_chat.py` and `agent_runner/web.py` exist; points at the new launch after the move |
| `_lock`, `_lab` | stays | the running labs, one per checkout (`Popen`, port) |
| `start()`, `stop_all()` | stays | `subprocess`, `atexit` |
| `rewrite()` | stays | the lab's address forms (above) |
| `cookie_ok()`, `lab_key()` | stays | `h.server.token`, `h.headers` |
| `route()` | stays | `h.allowed()`, `h.unread()`, `h.refuse()`, `h.send()`; hooked from `web.py` (GET line 189, POST line 329) |
| `target()` | stays | pure |
| `_page()`, `_forward()` | stays | `http.client`, handler's `send_response` etc. |

## What each needs from agent-runner

- **`web`**: `PAGE_DIR`, `PAGE` (a `PageFile` with `.read_text` and `.frame`), `PAGE_TEXT`, `PAGE_PRINT`, `BOOT`,
  `Handler` (`do_GET`, `do_POST`, `send`), `serve(token, port, bind, snap=)`, a server with `.snaps.fresh()`,
  `.stopped`, `.stop()`, and `run_snapshot()` (only for making the fixture).
- **`web_urls`**: `PAGE_TEXT`, `PAGE_PRINT`, `PAGE_DIR`, `PAGE` (it keeps its own copies, so they are set too).
- **`state`**: only `web_lab` (`state.C.root`) and `make_fixture` (`state.init`). The core needs none.
- **`demo`**: `make_fixture` only.
- **Task tool**: `run plan add F … --files … --pri normal` (adapter).

## Tests

| Test | Goes to | Note |
|---|---|---|
| `test_lab.py` | core, with the agent-runner adapter | page served with fixture, `/snapshot`, `/goals`, reload by a changed print. Uses `lab.W.PAGE_PRINT`: adapter name |
| `test_lab_chat.py` | core, with the agent-runner adapter | tap, say with a fake agent, reload, Keep it, patch, task filed. Needs a git repo and a fake `plan` |
| `test_lab_shots.py` | core, with the agent-runner adapter | screenshots at 3 widths via `agent_runner.shot`: needs a shot tool from the adapter |
| (small helpers `get`, `post`, `check`, `main` inside these tests) | go with their test file | |
| `test_lab_proxy.py` | stays | tests `web_lab` through `W.serve`, but starts the real lab (`tools/lab_chat.py`) and imports `tools/lab.py` for `lab.TOKEN`: after the move it must follow `SCRIPT` to runner-lab and take the token from there |
| `test_web_lab.py` | stays | tests `web_lab.target` only |
| `tests/fixtures/lab/busy.json` | adapter | agent-runner's snapshot shape |

## Open points for the build

- `lab.py` patches `W.Handler.do_GET` on the class, which is global to the process. The adapter should give a
  handler hook instead, so two labs in a process do not clash.
- After the move, agent-runner has to either call runner-lab (`SCRIPT` in `web_lab`) or keep a thin launcher.
- `Chat.prompt` and `Chat.keep` are the places where agent-runner words live in the core: make them adapter methods.
