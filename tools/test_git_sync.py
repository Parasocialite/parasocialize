# -*- coding: utf-8 -*-
"""test_git_sync.py - synthetic git races prove the workflow commit helper.

Creates a temporary bare remote and two clones. No network, no repository
writes. Covers: non-conflicting remote move, conflicting generated JSON with
rebuild-and-retry, conflicting JSON without rebuild returning race code 10,
and the nothing-to-commit path.
"""
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
HELPER = ROOT / "tools" / "git_sync.py"


def fail(msg):
    sys.exit("FAIL: " + msg)


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stdout}\n{p.stderr}")
    return p.stdout.strip()


def setup(tmp):
    tmp = pathlib.Path(tmp)
    remote = tmp / "remote.git"
    git(tmp, "init", "--bare", str(remote))
    a = tmp / "a"
    b = tmp / "b"
    git(tmp, "clone", str(remote), str(a))
    git(tmp, "clone", str(remote), str(b))
    for c in (a, b):
        git(c, "config", "user.name", "Test")
        git(c, "config", "user.email", "test@example.org")
        git(c, "checkout", "-B", "main")
    (a / "data").mkdir()
    (a / "data" / "plan.json").write_text("plan=initial\n", encoding="utf-8")
    (a / "data" / "other.txt").write_text("other=initial\n", encoding="utf-8")
    (a / "rebuild.py").write_text(
        "from pathlib import Path\n"
        "p=Path('data/plan.json')\n"
        "p.write_text(p.read_text(encoding='utf-8').strip()+'-rebuilt\\n', encoding='utf-8')\n"
        "Path('rebuilt.txt').write_text('yes\\n', encoding='utf-8')\n",
        encoding="utf-8")
    git(a, "add", "-A")
    git(a, "commit", "-m", "initial")
    git(a, "push", "-u", "origin", "main")
    git(b, "pull", "--rebase", "origin", "main")
    return remote, a, b


def run_helper(a, *extra):
    out = pathlib.Path(a) / "gh_output.txt"
    if out.exists():
        out.unlink()
    cmd = [sys.executable, "-X", "utf8", str(HELPER), "--repo", str(a),
           "--message", "test build", "--output", str(out), *extra]
    p = subprocess.run(cmd, text=True, capture_output=True)
    changed = None
    deploy = None
    if out.exists():
        pairs = {}
        for line in out.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                pairs[k.strip()] = v.strip()
        changed = pairs.get("changed")
        deploy = pairs.get("deploy")
    return p, changed, deploy


def test_no_conflict():
    with tempfile.TemporaryDirectory() as tmp:
        remote, a, b = setup(tmp)
        (a / "data" / "other.txt").write_text("other=from-A\n", encoding="utf-8")
        (b / "data" / "plan.json").write_text("plan=from-B\n", encoding="utf-8")
        git(b, "add", "-A")
        git(b, "commit", "-m", "B")
        git(b, "push", "origin", "main")
        p, changed, deploy = run_helper(a)
        if p.returncode != 0 or changed != "true" or deploy != "true":
            fail(f"non-conflicting race failed: rc={p.returncode} changed={changed} deploy={deploy}\n{p.stdout}\n{p.stderr}")
        git(a, "fetch", "origin", "main")
        if "from-A" not in (b / "data" / "other.txt").read_text(encoding="utf-8"):
            # pull B to inspect the pushed remote tree
            git(b, "pull", "--rebase", "origin", "main")
            if "from-A" not in (b / "data" / "other.txt").read_text(encoding="utf-8"):
                fail("A's non-conflicting change was not pushed")


def test_conflict_rebuild():
    with tempfile.TemporaryDirectory() as tmp:
        remote, a, b = setup(tmp)
        (a / "data" / "plan.json").write_text("plan=from-A\n", encoding="utf-8")
        (b / "data" / "plan.json").write_text("plan=from-B\n", encoding="utf-8")
        git(b, "add", "-A")
        git(b, "commit", "-m", "B plan")
        git(b, "push", "origin", "main")
        cmd = f'"{sys.executable}" rebuild.py'
        p, changed, deploy = run_helper(a, "--rebuild-cmd", cmd,
                                        "--rebuild-message", "test rebuild")
        if p.returncode != 0 or changed != "true" or deploy != "true":
            fail(f"conflict rebuild failed: rc={p.returncode} changed={changed} deploy={deploy}\n{p.stdout}\n{p.stderr}")
        git(b, "pull", "--rebase", "origin", "main")
        plan = (b / "data" / "plan.json").read_text(encoding="utf-8")
        if plan.strip() != "plan=from-B-rebuilt":
            fail(f"rebuilt plan did not win on top of B: {plan!r}")
        if not (b / "rebuilt.txt").exists():
            fail("rebuild output missing from remote")
        log = git(b, "log", "--oneline", "-3")
        if "test rebuild" not in log or "B plan" not in log:
            fail(f"history lost a commit: {log}")


def test_conflict_no_rebuild_returns_race():
    with tempfile.TemporaryDirectory() as tmp:
        remote, a, b = setup(tmp)
        (a / "data" / "plan.json").write_text("plan=from-A2\n", encoding="utf-8")
        (b / "data" / "plan.json").write_text("plan=from-B2\n", encoding="utf-8")
        git(b, "add", "-A")
        git(b, "commit", "-m", "B2 plan")
        git(b, "push", "origin", "main")
        p, changed, deploy = run_helper(a)
        if p.returncode != 10 or changed != "false" or deploy != "false":
            fail(f"no-rebuild race expected rc10/false/false, got rc={p.returncode} changed={changed} deploy={deploy}\n{p.stdout}\n{p.stderr}")
        git(b, "pull", "--rebase", "origin", "main")
        if (b / "data" / "plan.json").read_text(encoding="utf-8").strip() != "plan=from-B2":
            fail("race path modified remote unexpectedly")


def test_nothing_to_commit():
    with tempfile.TemporaryDirectory() as tmp:
        remote, a, b = setup(tmp)
        git(a, "pull", "--rebase", "origin", "main")
        p, changed, deploy = run_helper(a)
        if p.returncode != 0 or changed != "false" or deploy != "true":
            fail(f"nothing-to-commit failed: rc={p.returncode} changed={changed} deploy={deploy}\n{p.stdout}\n{p.stderr}")


def main():
    test_no_conflict()
    test_conflict_rebuild()
    test_conflict_no_rebuild_returns_race()
    test_nothing_to_commit()
    print("  ok   git_sync: non-conflicting race pushes; conflicting generated JSON rebuilds on latest main")
    print("  ok   git_sync: unresolved race returns 10/changed=false; no-change run is a no-op")
    print("\ngit sync tests hold")


if __name__ == "__main__":
    main()
