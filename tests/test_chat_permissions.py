"""B27: lab chats start Claude Code with permissions bypassed, as agent-runner starts its agents: no tool prompts."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lab import chat as C  # noqa: E402

fails = 0


def check(name, ok):
    global fails
    print(('ok   ' if ok else 'FAIL ') + name)
    fails += not ok


def bypass(argv):
    s = ' '.join(argv)
    return 'bypassPermissions' in s and 'acceptEdits' not in s and 'skipDangerousModePermissionPrompt' in s


check('the Say agent bypasses permissions', bypass(C.AGENT))
check('the terminal before any Say bypasses permissions', bypass(C.TERMINAL))
sc = C.Chat.__new__(C.Chat)
sc.agent, sc.session, sc.busy = list(C.AGENT), 'abc', False
sc.terminal_brief = lambda: 'brief'
check('the terminal of a claude chat bypasses permissions', bypass(sc.terminal_command()))
sc.agent = ['echo']
check('the terminal resuming a session bypasses permissions', bypass(sc.terminal_command()))
sys.exit(1 if fails else 0)
