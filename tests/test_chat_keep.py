#!/usr/bin/env python3
"""F39a: Keep it in a repo run by a task runner (it has runner.toml) and an adapter with no file_task files a
runner task with the kept patch, lab branch and files; the chat says the task id; the branch and patch are recorded
as kept. Uses a temp repo and a stub runner."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import chat as C  # noqa: E402
from lab.adapter import Adapter  # noqa: E402

FAILED = []


def check(ok, what):
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        FAILED.append(what)


def main():
    tmp = Path(tempfile.mkdtemp(prefix='lab-keep-'))
    os.environ['XDG_CACHE_HOME'] = str(tmp / 'cache')
    d = tmp / 'p'
    (d / 'page').mkdir(parents=True)
    (d / 'page' / 'index.html').write_text('<h1>Hi</h1>\n')
    (d / 'runner.toml').write_text('')
    for args in (['init', '-q'], ['add', '-A'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base']):
        subprocess.run(['git', *args], cwd=d, check=True, capture_output=True)
    args_file = tmp / 'args.txt'
    stub = tmp / 'runner'
    stub.write_text('#!/usr/bin/env python3\nimport sys\n'
                    f'open({str(args_file)!r}, "w").write("\\n".join(sys.argv[1:]))\n'
                    'print("added F77 to the plan")\n')
    stub.chmod(0o755)
    os.environ['AGENT_LAB_RUNNER'] = str(stub)
    os.environ.setdefault('GIT_AUTHOR_NAME', 't')
    os.environ.setdefault('GIT_AUTHOR_EMAIL', 't@t')
    os.environ.setdefault('GIT_COMMITTER_NAME', 't')
    os.environ.setdefault('GIT_COMMITTER_EMAIL', 't@t')
    page = Adapter(name='p', page_dir=d / 'page')
    agent = [sys.executable, '-c', 'open("page/index.html", "a").write("<p>lab</p>\\n")']
    chat = C.Chat(page, root=d, agent=agent)
    chat.say('add a line', wait=True)
    kept = chat.keep('add a line')
    got = args_file.read_text().split('\n') if args_file.exists() else []
    check(kept['ok'] and kept['filed'], 'Keep it filed a runner task')
    check(got[:3] == ['plan', 'add', 'F'] and '--files' in got and got[got.index('--files') + 1] == 'page/index.html',
          'plan add F with the changed files')
    check(any(kept['patch'] in a and chat.branch in a for a in got), 'the task text names the patch and lab branch')
    check('F77' in chat.lines[-1]['text'], 'the chat says the task id: ' + chat.lines[-1]['text'])
    branches, patches = C.kept_paths(chat.place())
    check(chat.branch in branches and kept['patch'] in patches, 'the kept branch and patch are recorded')
    check(Path(kept['patch']).is_file(), 'the patch is on disk')
    (chat.worktree / 'page' / 'index.html').write_text('again\n')
    os.environ['AGENT_LAB_RUNNER'] = f'{sys.executable} -c "import sys; print(\'no plan\'); sys.exit(3)"'
    kept = chat.keep('again')
    check(kept['ok'] and not kept['filed'] and 'no plan' in chat.lines[-1]['text'], 'a failed filing is said')
    (d / 'runner.toml').unlink()
    check(not C.runner_repo(d), 'no runner.toml: not a runner repo')
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
