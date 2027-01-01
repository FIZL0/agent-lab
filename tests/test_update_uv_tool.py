"""B24: a real uv-tool install of the lab is upgraded to a newer release tag by lab/update.py's upgrade step.

A throwaway git repository stands in for the lab's repository (tags v0.1.0 and v0.2.0); `uv tool install` puts
v0.1.0 in a temporary tool dir, and the installed Python then runs the upgrade with the code under test. Skips with
a print when uv or git is missing. LAB_UPDATE_CODE may name another lab root (used to show the v0.1.0 code failing).
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.environ.get('LAB_UPDATE_CODE') or Path(__file__).resolve().parent.parent)


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=600, **kw)


def main() -> int:
    if not shutil.which('uv') or not shutil.which('git'):
        print('skip: uv or git missing')
        return 0
    tmp = Path(tempfile.mkdtemp(prefix='lab-b24-'))
    try:
        repo = tmp / 'repo'
        (repo / 'fakelab').mkdir(parents=True)
        (repo / 'fakelab' / '__init__.py').write_text('')
        git = ['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t']
        run(['git', 'init', '-q', str(repo)])
        for v in ('0.1.0', '0.2.0'):
            (repo / 'pyproject.toml').write_text(
                f'[project]\nname = "agent-lab"\nversion = "{v}"\n[project.scripts]\nagent-lab = "fakelab:main"\n[build-system]\nrequires = ["setuptools"]\n'
                'build-backend = "setuptools.build_meta"\n[tool.setuptools]\npackages = ["fakelab"]\n')
            run(git + ['add', '-A'])
            run(git + ['commit', '-qm', v])
            run(git + ['tag', 'v' + v])
        url = f'file://{repo}'
        env = dict(os.environ, UV_TOOL_DIR=str(tmp / 'tools'), UV_TOOL_BIN_DIR=str(tmp / 'bin'))
        r = run(['uv', 'tool', 'install', '-q', f'agent-lab @ git+{url}@v0.1.0'], env=env)
        if r.returncode:
            print(f'skip: uv tool install failed here (offline?): {r.stderr.strip()[-300:]}')
            return 0
        py = str(tmp / 'tools' / 'agent-lab' / 'bin' / 'python')
        code = (f'import sys; sys.path.insert(0, {str(ROOT)!r}); from lab import update; '
                f'print("RESULT", update.pip_upgrade("v0.2.0", {url!r}))')
        r = run([py, '-c', code], env=env, cwd=str(tmp))
        print(r.stdout.strip(), r.stderr.strip()[-500:])
        got = run([py, '-c', 'from importlib import metadata; print(metadata.version("agent-lab"))'],
                  cwd=str(tmp)).stdout.strip()
        listed = run(['uv', 'tool', 'list'], env=env).stdout
        ok = 'RESULT True' in r.stdout and got == '0.2.0' and 'agent-lab v0.2.0' in listed
        print(('ok   ' if ok else 'FAIL ') + f'uv tool install upgraded to v0.2.0 (installed {got}; uv tool list: '
              f'{listed.strip()!r})')
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
