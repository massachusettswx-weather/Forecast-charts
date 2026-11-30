#!/usr/bin/env python3
"""
The run store must always land in the repository.

On 30 November 2026 the "Commit the run store" step of the chart workflow
was refused:

    ! [rejected]  main -> main (fetch first)

The step swallowed the error ("push failed (permissions?)"), so the store
silently stopped advancing in the repository.  The workflow now retries the
push on top of the remote - a RESET onto the remote, not a rebase - and
this test proves that:

  1. the refused push is detected;
  2. the retry puts this run's store files on top of the remote;
  3. the OTHER run's commit is still in the history (nothing is lost);
  4. the push then goes through.

It runs the same shell commands the workflow runs, on two clones of one
bare repository.  Run it directly:

    python scripts/test_store_push.py
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# the commands the workflow's "Commit the run store" step runs, verbatim
RETRY = [
    "git fetch origin main",
    "git reset --mixed origin/main",
    "git add -A data/store",
    ('git diff --staged --quiet || git commit -m "charts: retry"'),
]


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr)


def clone(url, path):
    run(f'git init --bare -q {url}', os.path.dirname(url))
    run(f"git clone -q {url} {path}", os.path.dirname(url))
    run("git config user.name test", path)
    run("git config user.email test@test", path)


def main():
    tmp = tempfile.mkdtemp(prefix="store-push-")
    try:
        url = os.path.join(tmp, "remote.git")
        a = os.path.join(tmp, "a")
        b = os.path.join(tmp, "b")

        # the bare remote, and two clones of it
        run(f"git init --bare -q {url}", tmp)
        # the repository's branch is main (not the default master), so
        # the test pushes and fetches exactly what the workflow does
        run("git symbolic-ref HEAD refs/heads/main", url)
        for p in (a, b):
            run(f"git clone -q {url} {p}", tmp)
            run("git config user.name test", p)
            run("git config user.email test@test", p)
            run("git symbolic-ref HEAD refs/heads/main", p)

        # both clones start with the store they are going to change
        for p in (a, b):
            os.makedirs(os.path.join(p, "data", "store"), exist_ok=True)
            with open(os.path.join(p, "data", "store", "latest.json"), "w") as fh:
                fh.write('{"cycle": "2026112900"}')
            run("git add -A data/store", p)
            run('git commit -q -m "seed"', p)
        rc, _ = run("git push -q origin main", a)
        assert rc == 0, "the seed push failed"
        run("git fetch -q origin", b)
        run("git reset -q --hard origin/main", b)

        # run A commits and pushes its store
        with open(os.path.join(a, "data", "store", "latest.json"), "w") as fh:
            fh.write('{"cycle": "2026112918", "who": "a"}')
        run("git add -A data/store", a)
        run('git commit -q -m "charts: run A"', a)
        rc, _ = run("git push -q origin main", a)
        assert rc == 0, "run A's push failed"

        # run B commits its own store and is refused, because A moved main
        with open(os.path.join(b, "data", "store", "latest.json"), "w") as fh:
            fh.write('{"cycle": "2026112918", "who": "b"}')
        run("git add -A data/store", b)
        run('git commit -q -m "charts: run B"', b)
        rc, out = run("git push origin main", b)
        assert rc != 0, "run B's push should have been refused"
        assert "rejected" in out, f"unexpected refusal: {out}"
        print("ok  the second push is refused, as expected")

        # the recovery: reset onto the remote and push again
        for cmd in RETRY:
            rc, out = run(cmd, b)
            assert rc == 0, f"recovery step failed: {cmd}\n{out}"
        rc, out = run("git push -q origin main", b)
        assert rc == 0, f"the retry push failed:\n{out}"
        print("ok  the retry push goes through")

        # run A's commit is still in the history - nothing was lost
        log = run("git log --format=%s", b)[1]
        assert "charts: run A" in log, f"run A's commit was lost:\n{log}"
        print("ok  the other run's commit is still in the history")

        # and this run's store file is the one on the remote
        show = run("git show origin/main:data/store/latest.json", b)[1]
        assert '"who": "b"' in show, f"the remote does not carry this run's store:\n{show}"
        print("ok  the remote carries this run's store")

        print("\nok  the store push recovers from a refused push")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
