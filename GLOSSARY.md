# agent-lab glossary

The words for each thing in agent-lab: what the person says, what the app shows and what the code calls it, with
a plain definition and the words to avoid. Kept by `agent-runner glossary` (add, show, forget); no implementation
detail. (Format after mattpocock/skills domain-modeling, MIT.)

## Language

**Lab**:
A page of a project shown on fake example data at phone, tablet and wide widths, reloading when its files change.
_Said_: the lab
_On screen_: Lab
_In code_: lab/server.py, python3 -m lab
_Avoid_: sandbox, preview

**Adapter**:
The one file a project gives the lab: its page files, its example data and its fake answers.
_Said_: adapter
_In code_: lab/adapter.py, Adapter, adapter.py
_Avoid_: plugin, driver

**Example data**:
The fake state the page is shown on in the lab.
_Said_: fake data
_In code_: Adapter.example, example()
_Avoid_: mock data, fixtures

**Fake answer**:
What the lab sends back for a request the page makes, in place of the real server.
_Said_: fake answer
_In code_: Adapter.answers, answer()
_Avoid_: mock, stub

**Lab chat**:
The chat beside the page whose agent sees the page and changes it live.
_Said_: the chat
_On screen_: Chat
_In code_: lab/chat.py
_Avoid_: sidebar, assistant

**Chat list**:
Several lab chats at once, each its own change.
_Said_: chats
_On screen_: Chats
_In code_: lab/chats.py
_Avoid_: sessions

**Mic**:
The button that turns speech into words in the chat box.
_Said_: dictation
_On screen_: Mic
_In code_: chat.html
_Avoid_: voice input

**Keep**:
Accept what the chat's agent changed so it stays.
_Said_: keep the change
_On screen_: Keep this change
_In code_: keep()
_Avoid_: apply, commit

**Tap a part**:
Tapping a part of the page so the chat's agent knows what the ask is about.
_Said_: pick an element
_On screen_: Then tap a part of the page
_In code_: lab/inspect_pick.py
_Avoid_: inspect, select

**Sleep**:
Faking the page going to the background or the phone locking for a while, then waking.
_Said_: background the page
_In code_: lab/sleep.py, python3 -m lab.sleep
_Avoid_: suspend

**Agent's view**:
The chat agent's own headless browser that sees the person's screen: shots, taps and recordings.
_Said_: screenshot
_In code_: lab/view.py, python3 -m lab.view
_Avoid_: headless, puppeteer

**Takes**:
Several versions of one change shown side by side; More gives a second set.
_Said_: variations
_In code_: lab/variations.py
_Avoid_: variants, options
