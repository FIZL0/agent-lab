# agent-lab

The lab: open a project's web page on fake example data, at phone / tablet / wide widths, with live reload when
its page files change, and a chat beside it whose agent sees the page and changes it live.

Any project can use it: the project gives the lab its page, its example data and its fake answers; the lab never
reaches or changes the project's real state. agent-runner is its first user (its run page).

The lab can fake the page going to the background: leave the tab or lock the phone for a chosen time, then wake.
`python3 -m lab.sleep URL` does it from a command line, for the chat's agent.

To start the lab, run `python3 -m lab --adapter PATH` from the agent-lab folder. PATH is the project's adapter.py, or
the folder that holds it. Add `--chat` for the lab chat. `--port N` sets the port: 8790 by default, or 8791 with
`--chat`; 0 picks a free port. `--bind ADDR` sets the address, 127.0.0.1 by default. It prints the URL to open.
Example: `python3 -m lab --adapter examples/hello`.

Status: being moved out of agent-runner (`tools/lab.py`, `tools/lab_chat.py`, `agent_runner/web_lab.py`).
