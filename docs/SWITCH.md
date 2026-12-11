# Switch-over: agent-runner uses agent-lab

**Recommendation: find agent-lab by a path setting.** No submodule, no pip install. agent-runner keeps its small run-page
relay (`web_lab.py`) and starts `python3 -m lab` from the folder the setting names. Everything else of its own lab goes.

## Why a path setting

- Both repos are standard library only and have no install step. A path keeps that.
- The lab is a dev tool. Only the person who works on the run page needs it; users of agent-runner never do.
- The lab already finds agent-runner the same way (`AGENT_RUNNER_CHECKOUT`, else `~/repos/agent-runner`).
  Doing the same in the other direction is one idea, not two.
- The lab changes often while the run page is being tuned. A path always runs the checkout you are editing.
  A pinned copy would need a bump after each lab change.

## The three ways, compared

| Way | For | Against |
|---|---|---|
| **Path setting** (pick) | no install, always current, mirrors how the lab finds agent-runner | the person must have agent-lab cloned; a missing path must say so plainly |
| Git submodule | one clone gets both | pins a commit, so each lab fix is a bump commit in agent-runner; agent-runner's worktrees (one per task) would each need the submodule fetched; the lab edits agent-runner's page, so the two repos would point at each other |
| pip install from git | one command | the lab runs from a folder (`python3 -m lab --adapter PATH`), and `adapters/` and `examples/` are not a package; making them one is work for no gain; adds an install step both repos avoid; a stale installed copy hides lab edits |

## The setting

- `AGENT_LAB` in the environment, else `lab_path` under a `[lab]` table in `runner.local.toml`, else `~/repos/agent-lab`.
  (The environment name mirrors the lab's `AGENT_RUNNER_CHECKOUT`.)
- It names the agent-lab folder: the one that holds `lab/` and `adapters/agent_runner/`.
- `here()` in `web_lab.py` becomes: that folder has `lab/__main__.py` and `adapters/agent_runner/adapter.py`, and
  this checkout has `agent_runner/web.py`. So `/lab/here` still tells the Devices page whether to show the link.

## What changes in agent-runner

Stays, with small edits:

- `agent_runner/web_lab.py` (the run page's relay, F709). It is an agent-runner feature that uses the lab.
  - `start()` runs `python3 -m lab --adapter <lab>/adapters/agent_runner --chat --port 0` with `cwd` the lab folder
    and `AGENT_RUNNER_CHECKOUT` set to this checkout. Today it runs `tools/lab_chat.py` in this checkout.
  - It reads the first printed line, `lab chat: http://host:PORT/lab/chat?t=...`, for the port. The lab already prints
    it, and `--port 0` works (F11).
  - `LAB_TOKEN` stays `lab`; the lab's frame token is its own default. `rewrite()` and the cookie stay.
  - The `SCRIPT` constant goes.
- `agent_runner/web.py`: the import and the two `web_lab.route(...)` calls (lines ~86, 189, 329). **No change.**
- `agent_runner/page/150-shared.js` (`loadLab`, the Devices link): **no change**.
- `tests/test_web_lab.py`: stays as it is.
- `tests/test_lab_proxy.py`: stays, with two edits. It starts the real lab through `web_lab.start(ROOT)`, and it does
  `import lab` from `tools/` for `lab.TOKEN` (line ~62). Both change: start from the lab path, use the literal token `lab`
  (or `web_lab.LAB_TOKEN`). A third edit: make it skip with a print when agent-lab is missing.

Goes (all of it is in agent-lab now):

| In agent-runner | Now in agent-lab |
|---|---|
| `tools/lab.py` | `lab/` core and `adapters/agent_runner/` |
| `tools/lab_chat.py` | `lab/chat.py`, `lab/chat.html` |
| `tests/test_lab.py` | `tests/test_server.py`, `tests/test_agent_runner_adapter.py` |
| `tests/test_lab_chat.py` | `tests/test_chat.py` |
| `tests/test_lab_shots.py` | `tests/test_shots.py` |
| `tests/fixtures/lab/busy.json` | `adapters/agent_runner/busy.json` |

Nothing goes away in `web.py` itself: the lab patched it from outside (the `/goals` stub lived in `tools/lab.py`, so it
goes with that file). Also search `docs/` and the README for mentions of `tools/lab.py` and update them.

## Order of work

1. F11 is in: `python3 -m lab --adapter adapters/agent_runner --chat` starts the lab chat on the run page. Nothing else to wait for.
2. In agent-runner, one task: add the path setting and re-point `web_lab.py` at `python3 -m lab`. Keep `tools/lab*.py` for now.
3. Run the lab through the run page once by hand (Devices, lab link) and see the same page as before.
4. In agent-runner, one task: delete `tools/lab.py`, `tools/lab_chat.py`, their four tests and the fixture. Run its gate.
5. Add one line to agent-runner's docs: the lab lives in agent-lab, and how to set its path.

Steps 2 and 4 are separate so the old tool works until the new path is proved.

## Risks

- The lab must keep printing `lab chat: URL` on its first line and keep `--port 0`; the relay depends on it.
- The lab's addresses start at the root (`/lab/...`, `/?t=`); the relay turns them into relative ones. The lab must not
  change them without telling this relay.
- Without agent-lab on the machine the Devices page hides the lab link; it must not error.
- agent-runner's tests must not need agent-lab to pass: they skip with a print when it is missing.

## Not checked

- No agent-runner code was run or changed. The list above comes from reading `web.py`, `web_lab.py`, `tools/`, `tests/`
  and the lab's `docs/MOVE.md`.
- Line numbers in agent-runner's `web.py` are from today's main checkout and will drift.
- Checked again on 2026-12-11 (F19) against both main checkouts: the files, names, line numbers, the lab's
  `lab chat: URL` line, `--port 0`, its default token `lab` and `AGENT_RUNNER_CHECKOUT` all match.
- Where this file came from: R2 wrote it (commits f564ecb, ade6fc4), then took it off main again (173aba4) to wait on
  a branch wip/R2. That branch was never kept, and this file was all R2 wrote beyond its findings. F19 brought it back
  from ade6fc4. (R2's brief called the repo runner-lab; it is agent-lab.)
