#!/usr/bin/env python3
"""List, flag and remove git worktrees of parallel agents. Python stdlib + git only.

  worktrees.py [list] [--base BRANCH] [--stale-days N]
  worktrees.py remove --merged [--include-new] [--yes]  remove merged, clean, unlocked worktrees
  worktrees.py remove --merged --branches --prefix feat/ [--include-upstream] [--yes]
                                                         also delete merged local branches with that prefix
  worktrees.py remove PATH... --unmerged --yes           remove named worktrees that hold unmerged work

Default is a dry run: nothing is removed without --yes. Unmerged work is never removed unless the
paths are named AND --unmerged is given; a detached HEAD gets a rescue branch wt-rescue/<dir> first.
Dirty or locked worktrees are always skipped (no --force is ever passed). The main checkout and the
worktree you run this from are never touched. A fresh worktree (no commits, branch just created) is
"new", not "merged", and is skipped unless --include-new. Branches with an upstream are kept unless
--include-upstream. Works from the main checkout or from inside any linked worktree.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


def git(repo: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=30)


@dataclass
class WT:
    path: str
    head: str = ""
    branch: str = ""  # short name, "" when detached
    locked: bool = False
    prunable: bool = False
    merged: bool = False
    dirty: bool = False
    age_days: int = 0
    stale: bool = False
    new: bool = False
    own: bool = False  # the worktree this script runs from
    upstream: str = ""


def toplevel(path: str) -> str:
    r = git(path, "rev-parse", "--show-toplevel")
    return str(Path(r.stdout.strip()).resolve()) if r.returncode == 0 and r.stdout.strip() else ""


def default_base(repo: str, main_branch: str) -> str:
    """The branch worktrees merge into: main/master if present, else the main checkout's branch."""
    for cand in ("main", "master"):
        if git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{cand}").returncode == 0:
            return cand
    return main_branch or "HEAD"


def parse(porcelain: str) -> list[WT]:
    out: list[WT] = []
    for block in porcelain.strip().split("\n\n"):
        wt = None
        for line in block.splitlines():
            key, _, val = line.partition(" ")
            if key == "worktree":
                wt = WT(path=val)
            elif wt is None:
                continue
            elif key == "HEAD":
                wt.head = val
            elif key == "branch":
                wt.branch = val.removeprefix("refs/heads/")
            elif key == "locked":
                wt.locked = True
            elif key == "prunable":
                wt.prunable = True
        if wt:
            out.append(wt)
    return out


def resolve_repo(path: str) -> tuple[str, str, list[WT]]:
    """(main checkout path, its branch, all worktrees incl. main first) from any path inside the repo."""
    res = git(path, "worktree", "list", "--porcelain")
    if res.returncode != 0:
        sys.exit(f"not a git repository: {res.stderr.strip()}")
    wts = parse(res.stdout)
    return wts[0].path, wts[0].branch, wts


def reflog_count(repo: str, branch: str) -> int:
    return len(git(repo, "reflog", "show", "--format=%gs", f"refs/heads/{branch}").stdout.splitlines())


def inspect(repo: str, base: str, stale_days: int, caller: str) -> list[WT]:
    """All worktrees except the first (the main checkout), with merged/dirty/stale/new flags."""
    wts = resolve_repo(repo)[2][1:]
    now = time.time()
    for wt in wts:
        ref = wt.branch or wt.head
        wt.own = bool(caller) and str(Path(wt.path).resolve()) == caller
        wt.merged = bool(ref) and git(repo, "merge-base", "--is-ancestor", ref, base).returncode == 0
        if wt.merged and wt.branch:
            ahead = git(repo, "rev-list", "--count", f"{base}..{wt.branch}").stdout.strip()
            # created from the base and never committed to: looks merged, but it is just empty
            if ahead == "0" and reflog_count(repo, wt.branch) == 1:
                wt.new, wt.merged = True, False
        if wt.branch:
            wt.upstream = git(repo, "for-each-ref", "--format=%(upstream:short)", f"refs/heads/{wt.branch}").stdout.strip()
        if not wt.prunable and Path(wt.path).is_dir():
            wt.dirty = bool(git(wt.path, "status", "--porcelain").stdout.strip())
        ts = git(repo, "log", "-1", "--format=%ct", ref).stdout.strip() if ref else ""
        wt.age_days = int((now - int(ts)) // 86400) if ts.isdigit() else 0
        wt.stale = not wt.merged and not wt.new and wt.age_days >= stale_days
    return wts


def merged_branches(repo: str, base: str, in_use: set[str]) -> list[str]:
    res = git(repo, "for-each-ref", "--merged", base, "--format=%(refname:short)", "refs/heads")
    return [b for b in res.stdout.split() if b != base and b not in in_use]


def upstream_of(repo: str, branch: str) -> str:
    return git(repo, "for-each-ref", "--format=%(upstream:short)", f"refs/heads/{branch}").stdout.strip()


def delete_branch(repo: str, branch: str, yes: bool, include_upstream: bool, why: str) -> None:
    up = upstream_of(repo, branch)
    if up and not include_upstream:
        print(f"kept: branch {branch} (tracks {up}; --include-upstream to delete)")
    elif not yes:
        print(f"would delete branch {branch} ({why})")
    else:
        r = git(repo, "branch", "-d", branch)
        print(f"deleted branch {branch}" if r.returncode == 0 else f"kept: branch {branch} ({r.stderr.strip()})")


def label(wt: WT) -> str:
    flags = ["new" if wt.new else "merged" if wt.merged else "UNMERGED"]
    if wt.own:
        flags.append("current")
    if wt.dirty:
        flags.append("dirty")
    if wt.locked:
        flags.append("locked")
    if wt.prunable:
        flags.append("missing-dir")
    if wt.stale:
        flags.append("stale")
    return ",".join(flags)


def in_use_branches(repo: str, main_branch: str, wts: list[WT]) -> set[str]:
    return {w.branch for w in wts if w.branch} | {main_branch}


def cmd_list(repo: str, base: str, stale_days: int, caller: str) -> int:
    main, main_branch, _ = resolve_repo(repo)
    wts = inspect(repo, base, stale_days, caller)
    for wt in wts:
        print(f"{label(wt):<22} {wt.age_days:>4}d  {wt.branch or '(detached)':<30} {wt.path}")
    mb = merged_branches(repo, base, in_use_branches(repo, main_branch, wts))
    n_merged = sum(w.merged for w in wts)
    print(f"{len(wts)} worktree(s) besides the main checkout, {n_merged} merged into {base}; "
          f"{len(mb)} merged local branch(es) without a worktree.")
    if n_merged or mb:
        print("Clean up: python3 .claude/skills/orchestrate/scripts/worktrees.py remove --merged [--branches --prefix feat/] [--yes]")
    return 0


def remove_wt(repo: str, wt: WT, a: argparse.Namespace, why: str) -> bool:
    if wt.own:
        print(f"skip   {wt.path}: it is the worktree you are in")
        return False
    if wt.locked or wt.dirty:
        print(f"skip   {wt.path}: {'locked' if wt.locked else 'has uncommitted changes'}")
        return False
    rescue = ""
    if not wt.merged and not wt.branch and wt.head:
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(wt.path).name).strip("-.") or "worktree"
        rescue = f"wt-rescue/{slug}"  # detached and unmerged: keep the commits reachable
        n = 1
        while git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{rescue}").returncode == 0:
            n += 1
            rescue = f"wt-rescue/{slug}-{n}"
    if not a.yes:
        print(f"would remove {wt.path} ({why})" + (f"; rescue branch {rescue} first" if rescue else ""))
        return True
    if rescue:
        r = git(repo, "branch", rescue, wt.head)
        if r.returncode != 0:
            print(f"failed {wt.path}: cannot create rescue branch {rescue}: {r.stderr.strip()}")
            return False
        print(f"rescue branch {rescue} at {wt.head[:10]}")
    r = git(repo, "worktree", "remove", wt.path)  # never --force
    if r.returncode != 0:
        print(f"failed {wt.path}: {r.stderr.strip()}")
        return False
    print(f"removed {wt.path}")
    if wt.branch and wt.merged:
        delete_branch(repo, wt.branch, True, a.include_upstream, "its worktree was removed")
    return True


def cmd_remove(repo: str, base: str, stale_days: int, caller: str, a: argparse.Namespace) -> int:
    main, main_branch, _ = resolve_repo(repo)
    wts = inspect(repo, base, stale_days, caller)
    if a.unmerged:
        if not a.paths:
            sys.exit("--unmerged needs the worktree paths to be named")
        want = {str(Path(p).resolve()) for p in a.paths}
        if str(Path(main).resolve()) in want:
            sys.exit("refusing to remove the main checkout")
        todo = [w for w in wts if str(Path(w.path).resolve()) in want]
        missing = want - {str(Path(w.path).resolve()) for w in todo}
        if missing:
            sys.exit(f"not a worktree of this repo: {', '.join(sorted(missing))}")
        for wt in todo:
            remove_wt(repo, wt, a, "unmerged, explicit")
    elif a.merged:
        if a.paths:
            sys.exit("--merged takes no paths; to remove named unmerged work use --unmerged PATH...")
        for wt in wts:
            if wt.new and not a.include_new:
                print(f"skip   {wt.path}: new worktree, no commits yet (--include-new to remove)")
            elif wt.merged or (wt.new and a.include_new):
                wt.merged = True
                remove_wt(repo, wt, a, f"merged into {base}")
        if a.branches:
            if not a.prefix:
                print("--branches needs --prefix (e.g. feat/): only branches of removed worktrees are deleted otherwise")
            git(repo, "worktree", "prune")
            in_use = in_use_branches(repo, main_branch, inspect(repo, base, stale_days, caller))
            for b in merged_branches(repo, base, in_use):
                if any(b.startswith(p) for p in a.prefix):
                    delete_branch(repo, b, a.yes, a.include_upstream, f"merged into {base}, prefix match")
    else:
        sys.exit("say what to remove: --merged, or PATH... --unmerged")
    if not a.yes:
        print("Dry run. Repeat with --yes to do it.")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".", help="any path inside the repository (default: current dir)")
    ap.add_argument("--base", help="branch that counts as 'merged into' (default: main or master)")
    ap.add_argument("--stale-days", type=int, default=14, help="unmerged and older than this = stale (default 14)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("list")
    rm = sub.add_parser("remove")
    rm.add_argument("paths", nargs="*")
    rm.add_argument("--merged", action="store_true")
    rm.add_argument("--unmerged", action="store_true")
    rm.add_argument("--branches", action="store_true", help="with --merged and --prefix: also delete merged local branches")
    rm.add_argument("--prefix", action="append", default=[], help="branch name prefix for --branches (repeatable)")
    rm.add_argument("--include-new", action="store_true", help="also remove fresh worktrees that have no commits")
    rm.add_argument("--include-upstream", action="store_true", help="also delete branches that track an upstream")
    rm.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    caller = toplevel(a.repo)
    repo, main_branch, _ = resolve_repo(a.repo)  # always operate from the main checkout
    base = a.base or default_base(repo, main_branch)
    if a.cmd == "remove":
        return cmd_remove(repo, base, a.stale_days, caller, a)
    return cmd_list(repo, base, a.stale_days, caller)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
