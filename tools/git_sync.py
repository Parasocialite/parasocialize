#!/usr/bin/env python3
"""
git_sync.py - commit the CI build and push it without failing on a push race.

THE FAILURE THIS FIXES
On 2026-12-20 run 50623093341 (daily, main 33291da) committed the freshly
built pages, then ran `git pull --rebase origin main` and died on:

    CONFLICT (content): Merge conflict in data/plan.json

A scheduled daily run had committed a newer plan.json while the manual run was
building. The earlier counter failure (run 50598491833) died the same way on
data/queue.json, data/seen.json, data/sweep.json and desk/index.html. A green
build that loses its push and turns the workflow red is an automation bug, not
a reason to make someone resolve generated JSON by hand.

WHAT THIS DOES
  1. stage everything and commit (or report changed=false if nothing differs);
  2. try `git pull --rebase origin main` and `git push origin HEAD:main`;
  3. if that fails because main moved into a conflicting generated file:
       - abort the failed rebase;
       - with --rebuild-cmd: fetch origin/main, reset hard to it, re-run the
         build command (daily.py is idempotent), stage/commit, and retry the
         rebase/push once;
       - without --rebuild-cmd (or if the second push also races): leave the
         remote untouched, emit changed=false and exit 10 so the workflow can
         dispatch a fresh run instead of reporting a failed build.

Genuine failures (auth, network, a broken build command) still exit non-zero
with their full output; only recognised rebase-conflict / non-fast-forward
races take the recovery path.

Usage:
    python tools/git_sync.py --message "daily ..." --output "$GITHUB_OUTPUT"
    python tools/git_sync.py --message "daily ..." --output "$GITHUB_OUTPUT" \
        --rebuild-cmd "python tools/daily.py --zip ..."
"""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

RACE_MARKERS = (
    "conflict", "could not apply", "non-fast-forward", "fetch first",
    "[rejected]", "failed to push some refs", "cannot rebase",
    "needs merge", "unmerged files",
)
RACE_EXIT = 10


def _run(cmd, *, shell=False, check=False):
    p = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True,
                       shell=shell, env=os.environ.copy())
    if check and p.returncode != 0:
        if p.stdout:
            sys.stdout.write(p.stdout)
        if p.stderr:
            sys.stderr.write(p.stderr)
        raise SystemExit(p.returncode)
    return p


def _git(*args):
    return _run(["git", *args])


def _is_race(text: str) -> bool:
    low = str(text or "").lower()
    return any(m in low for m in RACE_MARKERS)


def _emit(output_path: str, changed: bool, deploy: bool) -> None:
    lines = [f"changed={'true' if changed else 'false'}",
             f"deploy={'true' if deploy else 'false'}"]
    if output_path:
        with open(output_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    else:
        sys.stdout.write("\n".join(lines) + "\n")


def _stage_commit(message: str) -> bool:
    _git("add", "-A")
    if _git("diff", "--cached", "--quiet").returncode == 0:
        return False
    p = _git("commit", "-m", message)
    if p.returncode != 0:
        sys.stdout.write(p.stdout)
        sys.stderr.write(p.stderr)
        raise SystemExit(p.returncode)
    return True


def _rebase_push():
    """Return (ok, output, kind) where kind is 'rebase' or 'push'."""
    p = _git("pull", "--rebase", "origin", "main")
    if p.returncode != 0:
        return False, (p.stdout or "") + (p.stderr or ""), "rebase"
    q = _git("push", "origin", "HEAD:main")
    if q.returncode != 0:
        return False, (q.stdout or "") + (q.stderr or ""), "push"
    return True, "", ""


def _abort_rebase():
    _git("rebase", "--abort")


def _rebuild_on_latest(rebuild_cmd: str, message: str) -> bool:
    _abort_rebase()
    f = _git("fetch", "origin", "main")
    if f.returncode != 0:
        sys.stderr.write(f.stdout or "")
        sys.stderr.write(f.stderr or "")
        raise SystemExit(f.returncode)
    r = _git("reset", "--hard", "origin/main")
    if r.returncode != 0:
        sys.stderr.write(r.stdout or "")
        sys.stderr.write(r.stderr or "")
        raise SystemExit(r.returncode)
    b = _run(rebuild_cmd, shell=True)
    if b.stdout:
        sys.stdout.write(b.stdout)
    if b.stderr:
        sys.stderr.write(b.stderr)
    if b.returncode != 0:
        raise SystemExit(b.returncode)
    return _stage_commit(message)


def main(argv=None) -> int:
    global ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--message", required=True)
    ap.add_argument("--repo", default=str(ROOT), help=argparse.SUPPRESS)
    ap.add_argument("--output", default="",
                    help="path to append changed=true|false (GITHUB_OUTPUT)")
    ap.add_argument("--rebuild-cmd", default="",
                    help="idempotent build command to rerun on latest main")
    ap.add_argument("--rebuild-message", default="")
    a = ap.parse_args(argv)
    ROOT = pathlib.Path(a.repo).resolve()

    if not _stage_commit(a.message):
        print("git_sync: nothing to commit")
        _emit(a.output, False, True)
        return 0

    ok, out, kind = _rebase_push()
    if ok:
        print("git_sync: committed, rebased and pushed")
        _emit(a.output, True, True)
        return 0
    if not _is_race(out):
        sys.stderr.write(out)
        return 1

    print(f"git_sync: push race during {kind}; main moved while building")
    if a.rebuild_cmd:
        print("git_sync: rebuilding once on the latest origin/main")
        rebuilt = _rebuild_on_latest(
            a.rebuild_cmd, a.rebuild_message or a.message)
        if not rebuilt:
            print("git_sync: rebuild produced no changes after reset")
            _emit(a.output, False, True)
            return 0
        ok2, out2, kind2 = _rebase_push()
        if ok2:
            print("git_sync: rebuilt commit pushed on latest main")
            _emit(a.output, True, True)
            return 0
        if not _is_race(out2):
            sys.stderr.write(out2)
            return 1
        print(f"git_sync: second push race during {kind2}")
        if kind2 == "rebase":
            _abort_rebase()
    else:
        if kind == "rebase":
            _abort_rebase()

    print("git_sync: race unresolved; remote kept intact, workflow should "
          "dispatch a fresh run")
    _emit(a.output, False, False)
    return RACE_EXIT


if __name__ == "__main__":
    raise SystemExit(main())
