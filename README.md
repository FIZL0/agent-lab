# agent-lab

The lab: open a project's web page on fake example data, at phone / tablet / wide widths, with live reload when
its page files change, and a chat beside it whose agent sees the page and changes it live.

Any project can use it: the project gives the lab its page, its example data and its fake answers; the lab never
reaches or changes the project's real state. agent-runner is its first user (its run page).

The lab can fake the page going to the background: leave the tab or lock the phone for a chosen time, then wake.
`python3 -m lab.sleep URL` does it from a command line, for the chat's agent.

Status: being moved out of agent-runner (`tools/lab.py`, `tools/lab_chat.py`, `agent_runner/web_lab.py`).
