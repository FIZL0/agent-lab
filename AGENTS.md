# runner-lab: rules for agents

Python 3, standard library only (no dependencies), like agent-runner. Browser parts are plain HTML/CSS/JS.

- The lab is project-neutral: nothing agent-runner-specific in its core. A project plugs in through an adapter
  (its page, its example data, its fake answers to the page's requests).
- The lab never reaches or changes a project's real state: every request the page sends is answered by the adapter.
- Tests: `tests/test_*.py`, plain prints, exit 1 on failure.
- Its look follows agent-runner's style (agent-runner's docs/STYLE.md).

Tasks: this repo is worked by agent-runner. Use the agent-runner skill (or run `agent-runner guide`): queue work with `agent-runner plan add`, never edit the plan's TODO.md by hand, never merge task/* or wip/* branches. Asked to do something now? Use `agent-runner take "what" --kind K` (a worktree of your own; `--here` brings edits already made along); never edit the main checkout.

## Agent notes

- Test (the gate): `for t in tests/test_*.py; do python3 "$t" || exit 1; done`. No build, no install step.
- Layout: `lab/` the project-neutral core, `adapters/<project>/` one per project, `examples/hello/` a tiny example
  project, `tests/test_*.py`, `docs/`.
- Source being moved: agent-runner's `tools/lab.py`, `tools/lab_chat.py`, `agent_runner/web_lab.py` and their tests in
  /home/rycs/repos/agent-runner. Read it there; never change agent-runner from a runner-lab task.
- Tests that need agent-runner or a headless browser skip with a print when it is missing, so the gate passes without them.
- Don't touch: runner.toml, `.runner/`, the plan (it lives in its own repo).
