#!/usr/bin/env python3
"""F35: saved Labs: agent-lab open starts a Lab in the background, one per project, which stops by itself when idle,
keeps its chats on disk, leaves no record behind, and updates a checkout to its newest commit before starting."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lab import labs, update  # noqa: E402
from lab.adapter import load  # noqa: E402

failed = 0


def check(what, ok):
    global failed
    print(('ok   ' if ok else 'FAIL ') + what)
    if not ok:
        failed += 1


def git(*args, cwd):
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def wait_until(test, limit=30.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.2)
    return False


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    env = dict(os.environ, AGENT_LAB_HOME=str(tmp / 'home'), AGENT_LAB_NO_UPDATE='1')
    hello = (ROOT / 'examples' / 'hello').resolve()
    page = tmp / 'page.html'
    page.write_text('<!doctype html><p>plain page</p>')

    # two projects at once, each stops by itself after 3 s unused
    url1 = labs.open_lab('--adapter', hello, 'one', idle=3, env=env, do_update=False)
    url2 = labs.open_lab('--page', page, 'default', idle=3, env=env, do_update=False)
    check('open prints a URL for each project', url1.startswith('http://') and url2.startswith('http://'))
    body = urllib.request.urlopen(url1.replace('/lab?', '/?'), timeout=10).read()
    check('the Lab answers', len(body) > 0)
    rec1 = labs.running(labs.project_dir(hello, env))
    rec2 = labs.running(labs.project_dir(page, env))
    check('both are running', bool(rec1 and rec2) and rec1['pid'] != rec2['pid'])
    check('open again gives the running one', labs.open_lab('--adapter', hello, 'one', idle=3, env=env,
                                                            do_update=False) == url1)
    names = [(i['lab'], i['running']) for i in labs.list_labs(env)]
    check('labs lists both, running', ('one', True) in names and ('default', True) in names)

    # one Lab runs per project: opening another name stops the first
    url3 = labs.open_lab('--adapter', hello, 'two', idle=3, env=env, do_update=False)
    check('the other name was stopped', not labs.alive(rec1['pid']))
    rec3 = labs.running(labs.project_dir(hello, env))
    check('the new name runs', bool(rec3) and rec3['lab'] == 'two' and url3)

    gone = wait_until(lambda: not labs.alive(rec3['pid']) and not labs.alive(rec2['pid']), 30)
    check('idle Labs stop by themselves', gone)
    check('no running record left', not (labs.project_dir(hello, env) / 'running.json').exists()
          and not (labs.project_dir(page, env) / 'running.json').exists())
    check('saved Labs stay', {i['lab'] for i in labs.list_labs(env)} == {'one', 'two', 'default'})
    check('reopen works', labs.open_lab('--adapter', hello, 'one', idle=3, env=env, do_update=False).startswith('http'))
    rec = labs.running(labs.project_dir(hello, env))
    labs.stop_pid(rec['pid'])
    check('stop leaves no record', labs.running(labs.project_dir(hello, env)) is None)

    # a stale record (a dead process) is removed when seen
    pdir = labs.project_dir(page, env)
    dead = subprocess.Popen(['true'])
    dead.wait()
    labs.write_running(pdir, {'pid': dead.pid, 'port': 1, 'url': 'x', 'lab': 'default'})
    check('a stale record is removed', labs.running(pdir) is None and not (pdir / 'running.json').exists())

    # chats kept on disk
    from lab import chats as lab_chats
    a = lab_chats.Chats(load(hello), agent=['true'])
    a.chats[0].lines.append({'who': 'person', 'text': 'make it blue'})
    a.chats[0].title = 'Blue'
    a.new().lines.append({'who': 'person', 'text': 'second'})
    labs.save_chats(a, tmp / 'chats.json')
    b = lab_chats.Chats(load(hello), agent=['true'])
    n = labs.restore_chats(b, tmp / 'chats.json')
    check('chats come back', n == 2 and b.chats[0].title == 'Blue' and b.chats[1].lines[0]['text'] == 'second'
          and b.open.id == a.open.id)
    check('a new chat after restore gets a new id', b.new().id not in {'c1', 'c2'})

    # the checkout is brought to its newest commit
    origin, clone = tmp / 'origin', tmp / 'clone'
    origin.mkdir()
    git('init', '-q', '-b', 'main', cwd=origin)
    git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'a', cwd=origin)
    git('clone', '-q', str(origin), str(clone), cwd=tmp)
    check('a current checkout stays', update.update_checkout(clone) == 'current')
    git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'b', cwd=origin)
    check('a new commit is taken', update.update_checkout(clone) == 'updated'
          and git('rev-parse', 'HEAD', cwd=clone) == git('rev-parse', 'HEAD', cwd=origin))
    check('not a checkout is left alone', update.update_checkout(tmp / 'home') == 'not a checkout')
    check('the update is off with AGENT_LAB_NO_UPDATE', update.update_before_start({'AGENT_LAB_NO_UPDATE': '1'}) == 'off')

    # the server counts a person's requests as use, not a page's polling
    from lab import server
    srv = server.serve(load(hello))
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    srv.lab.used = 0.0
    urllib.request.urlopen(base + '/lab/print?t=lab', timeout=10).read()
    check('polling is not use', srv.lab.used == 0.0)
    urllib.request.urlopen(base + '/?t=lab', timeout=10).read()
    check('opening the page is use', srv.lab.used > 0.0)
    srv.stop()

print('FAILED' if failed else 'all ok')
sys.exit(1 if failed else 0)
