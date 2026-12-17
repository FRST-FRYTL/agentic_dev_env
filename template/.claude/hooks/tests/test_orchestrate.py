"""worktrees.py (orchestrator mode). The hint and lint tests are in test_hints_and_limits.py.

Run: uv run --with pytest pytest .claude/hooks/tests -q   (needs git)
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

SKILLS = Path(__file__).resolve().parents[2] / "skills"
# In the dev repo the skill dir name is a Jinja expression; conftest.py leaves this file out when it is absent.
SCRIPT = next(SKILLS.glob("*orchestrate*/scripts/worktrees.py"))


def g(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          capture_output=True, text=True, check=True).stdout


def wt_tool(repo, *args):
    r = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), *args], capture_output=True, text=True)
    return r


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "my repo"  # a space in the path on purpose
    r.mkdir()
    g(r, "init", "-q", "-b", "main")
    (r / "a.txt").write_text("a")
    g(r, "add", "a.txt")
    g(r, "commit", "-q", "-m", "init")
    return r


def add_wt(repo, name, commit=False):
    path = repo.parent / f"wt {name}"
    g(repo, "worktree", "add", "-q", str(path), "-b", f"feat/{name}")
    if commit:
        (path / f"{name}.txt").write_text(name)
        g(path, "add", ".")
        g(path, "commit", "-q", "-m", name)
    return path


def advance(repo):
    """A commit on main: every worktree branch made before it is now an ancestor of main (merged)."""
    (repo / f"adv{time.time_ns()}.txt").write_text("x")
    g(repo, "add", ".")
    g(repo, "commit", "-q", "-m", "advance")


def merged_wt(repo, name):
    """A worktree whose branch carries a commit that is merged into main."""
    p = add_wt(repo, name, commit=True)
    g(repo, "merge", "-q", "--no-ff", "-m", f"merge {name}", f"feat/{name}")
    return p


def test_list_flags_merged_unmerged_dirty_locked(repo):
    merged = merged_wt(repo, "merged")
    unmerged = add_wt(repo, "unmerged", commit=True)
    dirty = add_wt(repo, "dirty")
    (dirty / "x").write_text("x")
    locked = add_wt(repo, "locked")
    g(repo, "worktree", "lock", str(locked))
    out = wt_tool(repo, "list").stdout
    line = {p.name: next(ln for ln in out.splitlines() if str(p) in ln) for p in (merged, unmerged, dirty, locked)}
    assert "UNMERGED" not in line["wt merged"] and "merged" in line["wt merged"]
    assert "UNMERGED" in line["wt unmerged"]
    assert "dirty" in line["wt dirty"] and "locked" in line["wt locked"]
    assert "4 worktree(s)" in out


def test_old_unmerged_flag(repo):
    add_wt(repo, "old", commit=True)
    assert "stale" not in wt_tool(repo, "list").stdout
    assert "stale" in wt_tool(repo, "--stale-days", "0", "list").stdout


def test_remove_merged_is_dry_run_by_default(repo):
    p = merged_wt(repo, "m")
    out = wt_tool(repo, "remove", "--merged").stdout
    assert "would remove" in out and p.exists()


def test_remove_merged_yes_keeps_unmerged_dirty_locked(repo):
    merged = merged_wt(repo, "merged")
    unmerged = add_wt(repo, "unmerged", commit=True)
    dirty = add_wt(repo, "dirty")
    (dirty / "x").write_text("x")
    locked = add_wt(repo, "locked")
    g(repo, "worktree", "lock", str(locked))
    r = wt_tool(repo, "remove", "--merged", "--yes")
    assert r.returncode == 0, r.stderr
    assert not merged.exists()
    assert unmerged.exists() and dirty.exists() and locked.exists()
    branches = g(repo, "branch", "--format=%(refname:short)").split()
    assert "feat/merged" not in branches and "feat/unmerged" in branches


def test_merged_branch_without_worktree_is_deleted_only_with_flag(repo):
    g(repo, "branch", "feat/old")
    g(repo, "branch", "release/1.0")
    wt_tool(repo, "remove", "--merged", "--yes")
    assert "feat/old" in g(repo, "branch").split()
    wt_tool(repo, "remove", "--merged", "--branches", "--yes")  # no prefix: nothing extra
    assert "feat/old" in g(repo, "branch").split()
    wt_tool(repo, "remove", "--merged", "--branches", "--prefix", "feat/", "--yes")
    names = g(repo, "branch").split()
    assert "feat/old" not in names and "release/1.0" in names  # long-lived branch survives


def test_unmerged_needs_explicit_path_and_flag(repo):
    p = add_wt(repo, "u", commit=True)
    assert wt_tool(repo, "remove", "--merged", "--yes").returncode == 0 and p.exists()
    assert wt_tool(repo, "remove", "--unmerged", "--yes").returncode != 0 and p.exists()
    assert wt_tool(repo, "remove", str(p), "--yes").returncode != 0 and p.exists()
    assert wt_tool(repo, "remove", str(p), "--unmerged").returncode == 0 and p.exists()  # dry run
    assert wt_tool(repo, "remove", str(p), "--unmerged", "--yes").returncode == 0
    assert not p.exists()
    assert "feat/u" in g(repo, "branch").split()  # branch (and its commits) survive


def test_unmerged_dirty_is_still_kept(repo):
    p = add_wt(repo, "d", commit=True)
    (p / "scratch").write_text("x")
    wt_tool(repo, "remove", str(p), "--unmerged", "--yes")
    assert p.exists()


def test_main_checkout_is_never_listed(repo):
    out = wt_tool(repo, "list").stdout
    assert "0 worktree(s)" in out and str(repo) not in out.split("0 worktree")[0]


def test_detached_unmerged_gets_rescue_branch(repo):
    p = repo.parent / "wt det"
    g(repo, "worktree", "add", "-q", "--detach", str(p))
    (p / "d.txt").write_text("d")
    g(p, "add", ".")
    g(p, "commit", "-q", "-m", "detached work")
    sha = g(p, "rev-parse", "HEAD").strip()
    assert "rescue branch wt-rescue/wt-det" in wt_tool(repo, "remove", str(p), "--unmerged").stdout  # dry run says so
    out = wt_tool(repo, "remove", str(p), "--unmerged", "--yes").stdout
    assert not p.exists() and "wt-rescue/wt-det" in out
    assert g(repo, "rev-parse", "wt-rescue/wt-det").strip() == sha


def test_detached_merged_needs_no_rescue(repo):
    p = repo.parent / "wt dm"
    g(repo, "worktree", "add", "-q", "--detach", str(p))
    advance(repo)  # the detached HEAD is now an ancestor of main
    wt_tool(repo, "remove", "--merged", "--yes")
    assert not p.exists()
    assert not [b for b in g(repo, "branch").split() if b.startswith("wt-rescue")]


def test_fallback_base_is_main_checkouts_branch_from_inside_a_worktree(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    g(r, "init", "-q", "-b", "trunk")
    (r / "a").write_text("a")
    g(r, "add", ".")
    g(r, "commit", "-q", "-m", "i")
    m = add_wt(r, "m", commit=True)
    g(r, "merge", "-q", "--no-ff", "-m", "m", "feat/m")
    me = add_wt(r, "me")
    (me / "z").write_text("z")
    g(me, "add", ".")
    g(me, "commit", "-q", "-m", "z")
    out = wt_tool(me, "list").stdout  # run from inside a linked worktree
    assert "merged into trunk" in out
    line = next(ln for ln in out.splitlines() if str(m) in ln)
    assert "UNMERGED" not in line
    me_line = next(ln for ln in out.splitlines() if str(me) in ln)
    assert "current" in me_line and "UNMERGED" in me_line


def test_never_removes_own_worktree_or_main(repo):
    me = merged_wt(repo, "me")
    out = wt_tool(me, "remove", "--merged", "--yes").stdout
    assert me.exists() and "you are in" in out
    r = wt_tool(me, "remove", str(repo), "--unmerged", "--yes")
    assert r.returncode != 0 and repo.exists()


def test_fresh_worktree_is_new_not_merged(repo):
    p = add_wt(repo, "fresh")
    out = wt_tool(repo, "list").stdout
    assert "new" in next(ln for ln in out.splitlines() if str(p) in ln)
    assert "merged" not in next(ln for ln in out.splitlines() if str(p) in ln).split("wt fresh")[0]
    wt_tool(repo, "remove", "--merged", "--yes")
    assert p.exists()
    wt_tool(repo, "remove", "--merged", "--include-new", "--yes")
    assert not p.exists()


def test_branch_with_upstream_is_kept(repo, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    g(repo, "remote", "add", "origin", str(remote))
    g(repo, "push", "-q", "origin", "main")
    g(repo, "branch", "feat/tracked")
    g(repo, "push", "-q", "-u", "origin", "feat/tracked")
    g(repo, "branch", "feat/local")
    out = wt_tool(repo, "remove", "--merged", "--branches", "--prefix", "feat/", "--yes").stdout
    names = g(repo, "branch").split()
    assert "feat/tracked" in names and "feat/local" not in names and "kept: branch feat/tracked" in out
    wt_tool(repo, "remove", "--merged", "--branches", "--prefix", "feat/", "--include-upstream", "--yes")
    assert "feat/tracked" not in g(repo, "branch").split()


def test_branch_delete_failure_is_reported_not_swallowed(repo):
    p = add_wt(repo, "x", commit=True)
    g(repo, "merge", "-q", "--no-ff", "-m", "m", "feat/x")  # merged into main ...
    g(repo, "checkout", "-q", "-b", "side")  # ... but the main checkout sits on another branch
    (repo / "s").write_text("s")
    g(repo, "add", ".")
    g(repo, "commit", "-q", "-m", "side")
    out = wt_tool(repo, "--base", "main", "remove", "--merged", "--yes").stdout
    assert not p.exists()
    assert "deleted branch feat/x" in out or "kept: branch feat/x" in out
    assert ("feat/x" in g(repo, "branch").split()) == ("kept: branch feat/x" in out)
