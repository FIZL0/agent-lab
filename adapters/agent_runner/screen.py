"""A chat's terminal screen, drawn the way the agent CLI draws a session.

A chat's screen is a list of lines: ('you', text) the person's message, ('say', text) the agent's words, ('tool', text)
a tool call, ('out', text) its result, ('work', text) the working line, ('err', text) an error, ('note', text) a dim
line. The prompt box and its mode line end the screen.

`rows_of` gives the screen as rows [first, rest, colour, words]: the words are wrapped in the page (lab_socket.js) to
the terminal's width, the first line after `first`, the others after `rest`, in `colour` (an SGR code, '' for none);
RULE as the words is a rule as wide as the terminal.
"""
from __future__ import annotations

DIM, BOLD = '2', '1'
GREY_BG, ORANGE, GREEN, RED = '48;5;237', '38;5;173', '38;5;71', '38;5;167'
RULE = '\0rule'
MODE = '  ⏵⏵ accept edits on (shift+tab to cycle)'


def rows_of(screen: list) -> list[list[str]]:
    rows: list[list[str]] = []
    blank = ['', '', '', '']
    for kind, what in screen:
        paras = str(what).split('\n')
        if kind in ('you', 'say', 'err', 'tool', 'work'):
            rows.append(blank)
        if kind == 'you':
            rows += [['> ' if i == 0 else '  ', '  ', GREY_BG, p] for i, p in enumerate(paras)]
        elif kind == 'say':
            rows += [['⏺ ' if i == 0 else '  ', '  ', '', p] for i, p in enumerate(paras)]
        elif kind == 'err':
            rows += [['⏺ ' if i == 0 else '  ', '  ', RED, p] for i, p in enumerate(paras)]
        elif kind == 'tool':
            rows.append(['⏺ ', '  ', BOLD, what])
        elif kind == 'out':
            rows += [['  ⎿  ' if i == 0 else '     ', '     ', DIM, p] for i, p in enumerate(paras)]
        elif kind == 'note':
            rows += [['  ', '  ', DIM, p] for p in paras]
        elif kind == 'work':
            rows.append(['✻ ', '  ', ORANGE, what])
    return rows + [blank, ['', '', DIM, RULE], ['> ', '', '', ''], ['', '', DIM, RULE], ['', '', DIM, MODE]]
