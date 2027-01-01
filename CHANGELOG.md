# Changelog

## Unreleased

## 0.3.2

- Fixed: self-update of a pipx or uv install, whose venv has no pip (T39)
## 0.3.1

- Fixed: lab chat panel opens every chat in the chat view; the terminal shows only via the Terminal button (B25)
## 0.3.0

- Added: Lab options bar: an adapter declares options, shown as switches at the top of the lab (F45)
- Fixed: the Lab's tailnet link no longer gives 502 after the Lab restarts itself on a new port (B23)
## 0.2.0

- Added: agent-lab open --tailnet serves the Lab over HTTPS on the tailnet and prints its URL, the one way hosts launch the lab (F37)
- Fixed: Compare in the lab chat shows a variation of a page joined from parts (agent-runner's run page), at the frame's own path (T37)
- Fixed: the Lab opened from the run page's Tools page shows the page once and its chat connects (B15)
- Added: the lab chat's Changes box says what each change does and shows its diff (F33)
- Changed: README recommends the self-updating install (D3)
- Fixed: a one-file --page page now shows the chat agent's edits (T25)
- Added: the side chat's Terminal button shows the chat's agent session in a ttyd terminal (F27c)
## 0.1.0 (first release)

- Added: the lab serves a project's page with fake answers from its adapter, so page changes are tried without touching real state.
- Added: agent-lab installs as an `agent-lab` command and updates itself to new releases when idle (`--no-update` turns it off).
- Added: the lab restarts on its new code when its own code changes.
