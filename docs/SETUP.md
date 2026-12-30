# Lab

Agents use the built-in Lab tool: it serves a project's page with fake answers.
Take screenshots with `python3 -m lab.view`. The agent-runner adapter is `adapters/agent_runner`
(`python3 -m lab --chat --adapter adapters/agent_runner`).

## Lab options (show a project in its different forms)

An adapter may declare options; the lab shows them as a row of switches at the top of its frame:

```python
from lab.adapter import Adapter, Option
ADAPTER = Adapter(..., options=[Option('form', ['full', 'lite', 'web']), Option('dark')])  # no choices: on/off
```

The first choice (or off) is the default unless `default=` is given. The picked values reach the adapter as
`request.options` in an answer function, `adapter.picked`, and `example` given as a function `example(options)`;
the page gets them as `window.LAB_OPTIONS` when opened in the lab's frame, and always from `GET /lab/options`. The
chat page (`--chat`) shows the same bar. A change reloads the page; the pick is kept per lab across reloads and
restarts (in the browser). See examples/hello (its `language` option).
