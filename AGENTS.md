# runner-lab: rules for agents

Python 3, standard library only (no dependencies), like agent-runner. Browser parts are plain HTML/CSS/JS.

- The lab is project-neutral: nothing agent-runner-specific in its core. A project plugs in through an adapter
  (its page, its example data, its fake answers to the page's requests).
- The lab never reaches or changes a project's real state: every request the page sends is answered by the adapter.
- Tests: `tests/test_*.py`, plain prints, exit 1 on failure.
- Its look follows agent-runner's style (agent-runner's docs/STYLE.md).

Tasks: this repo is worked by agent-runner. Use the agent-runner skill (or run `agent-runner guide`): queue work with `agent-runner plan add`, never edit the plan's TODO.md by hand, never merge task/* or wip/* branches. Asked to do something now? Use `agent-runner take "what" --kind K` (a worktree of your own; `--here` brings edits already made along); never edit the main checkout.
