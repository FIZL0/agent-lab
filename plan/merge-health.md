# Merge health: answer (R3)

Answer: look into the failed merges on agent-runner (omarchy-corsairai).

Finding (from agent-runner's own plan/merge-health.md, R34): most failed merges there come from CHANGELOG.md conflicts
(98 of 105 "Automatic merge failed" repair sections), because every `done --changelog` inserts first under Unreleased.
The repair session cannot fix that (121 "committed nothing"). Fix already queued there: union merge for CHANGELOG.md or
keep-both resolution. Remaining failures are real test failures (smaller share).
Nothing changes in agent-lab; no further task filed here.
