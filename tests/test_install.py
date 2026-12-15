"""F25: agent-lab installs into a fresh venv and its `agent-lab` command starts the lab on examples/hello."""
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    try:
        import setuptools  # noqa: F401  the build needs it; no network to fetch it
    except ImportError:
        print('test_install: skipped (no setuptools to build with)')
        return 0
    tmp = Path(tempfile.mkdtemp(prefix='lab-install-'))
    proc = None
    try:
        env_dir = tmp / 'venv'
        venv.EnvBuilder(with_pip=True, system_site_packages=True).create(env_dir)
        py = env_dir / 'bin' / 'python'
        src = tmp / 'src'  # build from a copy: the build leaves build/ and *.egg-info behind
        shutil.copytree(ROOT / 'lab', src / 'lab', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy(ROOT / 'pyproject.toml', src)
        shutil.copy(ROOT / 'README.md', src)
        r = subprocess.run([str(py), '-m', 'pip', 'install', '-q', '--no-build-isolation', '--no-deps', str(src)],
                           capture_output=True, text=True, timeout=600, cwd=tmp)
        if r.returncode:
            print('FAIL: pip install:', r.stdout, r.stderr)
            return 1
        cmd = env_dir / 'bin' / 'agent-lab'
        if not cmd.exists():
            print('FAIL: no agent-lab command after install')
            return 1
        # from a folder that is not the checkout, so the installed copy is the one that runs
        proc = subprocess.Popen([str(cmd), '--adapter', str(ROOT / 'examples' / 'hello'), '--port', '0', '--no-update'],
                                cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        line = proc.stdout.readline().strip()
        if not line.startswith('lab: http://'):
            print('FAIL: no URL printed:', line, proc.stderr.read() if proc.poll() is not None else '')
            return 1
        url = line.split(' ', 1)[1]
        with urllib.request.urlopen(url, timeout=10) as resp:
            body = resp.read().decode()
        if resp.status != 200 or '<' not in body:
            print('FAIL: the lab page did not load:', resp.status)
            return 1
        loc = subprocess.run([str(py), '-c', 'import lab; print(lab.__file__)'], capture_output=True, text=True,
                             cwd=tmp).stdout
        if str(ROOT) in loc:
            print('FAIL: the lab ran from the checkout, not the installed copy:', loc)
            return 1
        print('ok: agent-lab installs and serves examples/hello')
        return 0
    finally:
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait(10)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
