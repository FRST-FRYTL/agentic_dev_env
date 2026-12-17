#!/usr/bin/env python3
"""SessionStart (startup|clear|compact): W1 · KNW/P3 · inject eng-wiki/status.md.

Also: one-line tool hints, evolution-mode status, and allowlist change detection.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _policy as P  # noqa: E402
import _dataguard as DG  # noqa: E402

MAX_STATUS_CHARS = 3000
MAX_WORKTREES = 8  # more merged/stale branches and worktrees than this -> one hint line
STALE_DAYS = 14


def git(root: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def staleness(root: Path, rel: str) -> str:
    last = git(root, "log", "-1", "--format=%H %ct", "--", rel)
    if not last:
        return "status.md is not committed yet"
    sha, ts = last.split()
    days = int((time.time() - int(ts)) // 86400)
    since = git(root, "rev-list", "--count", f"{sha}..HEAD") or "0"
    return f"status.md last committed {days} d ago; {since} commit(s) since"


def worktree_hint(root: Path) -> str:
    """Count what is worth cleaning up: merged branches (incl. merged worktrees) and stale worktrees.
    Active worktrees do not count; branches still at the base tip are fresh worktrees, not merged work."""
    out = git(root, "worktree", "list", "--porcelain")
    branches = [ln[18:] for ln in out.splitlines() if ln.startswith("branch refs/heads/")]
    first = out.split("\n\n")[0]
    main_branch = next((ln[18:] for ln in first.splitlines() if ln.startswith("branch refs/heads/")), "")
    linked = set(branches) - {main_branch}
    base = next((c for c in ("main", "master") if git(root, "rev-parse", "--verify", "-q", f"refs/heads/{c}")), main_branch)
    if not base:
        return ""
    base_sha = git(root, "rev-parse", base)
    n = 0
    merged = set()
    for ln in git(root, "for-each-ref", "--merged", base, "--format=%(refname:short) %(objectname)", "refs/heads").splitlines():
        name, _, sha = ln.partition(" ")
        merged.add(name)
        if name not in (base, main_branch) and not (sha == base_sha and name in linked):
            n += 1
    cutoff = time.time() - STALE_DAYS * 86400
    for ln in git(root, "for-each-ref", "--format=%(refname:short) %(committerdate:unix)", "refs/heads").splitlines():
        name, _, ts = ln.partition(" ")
        if name in linked and name not in merged and ts.isdigit() and int(ts) < cutoff:
            n += 1
    if n <= MAX_WORKTREES:
        return ""
    tool = ("python3 .claude/skills/orchestrate/scripts/worktrees.py" if (root / ".claude/skills/orchestrate/scripts/worktrees.py").exists()
            else "git worktree list")
    return (f"Note: {n} merged or stale git branches/worktrees can be cleaned up (they cost disk and slow IDE git panels). "
            f"Review: {tool}")


def allowlist_check(data: dict) -> None:
    f = P.HOOKS_DIR / "secret_allowlist.txt"
    digest = hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else ""
    store = P.state_dir() / "projects"
    store.mkdir(exist_ok=True)
    rec = store / f"{P.project_slug(data)}.json"
    old = json.loads(rec.read_text()).get("allowlist") if rec.exists() else None
    if old is not None and old != digest:
        P.evolution_event("allowlist_changed", {"file": "secret_allowlist.txt"}, data)
    rec.write_text(json.dumps({"allowlist": digest}))


def prune_sessions(days: int = 7) -> None:
    cutoff = time.time() - days * 86400
    for f in (P.state_dir() / "sessions").glob("*"):
        if f.stat().st_mtime < cutoff:
            f.unlink(missing_ok=True)


def main() -> None:
    data = P.read_input()
    root = P.project_dir(data)
    lines: list[str] = []

    if P.domain_enabled("KNW", "P3"):
        status = root / "eng-wiki" / "status.md"
        if status.exists():
            text = status.read_text(errors="replace")
            if text.startswith("---") and text.count("---") >= 2:
                text = text.split("---", 2)[2]  # frontmatter is for tools, not for the model
            if len(text) > MAX_STATUS_CHARS:
                text = text[:MAX_STATUS_CHARS] + "\n… (truncated: trim status.md with the wiki skill, op status)"
            lines += ["## eng-wiki/status.md (injected by hook W1; its YAML frontmatter is omitted here, "
                      "keep it when you edit the file and bump `updated`)", text.strip(), "",
                      f"({staleness(root, 'eng-wiki/status.md')}. Catalog: eng-wiki/index.md — open pages only "
                      "when their 'read when' matches the task.)"]

    if P.domain_enabled("KNW", "P3") and data.get("source") != "compact":
        hint = worktree_hint(root)
        if hint:
            lines.append(hint)

    if not shutil.which("gitleaks"):
        lines.append("Note: gitleaks is not installed; the commit scan (S4) uses the built-in pattern set.")
    try:
        lines += DG.status_lines()
    except Exception:  # noqa: BLE001 - a warning must never break session start
        pass
    evo = P.evolution_home()
    if evo is not None:
        slug = P.project_slug(data)
        if P.registered(evo, slug):
            lines.append(f"Evolution mode is on: hook signals go to {evo}/events/{slug}/.")
        else:
            lines.append(f"Evolution mode is on, but project '{slug}' is not registered, so it sends no signals. "
                         "Run the evolve skill (setup) to register it, or opt out if this is a client repo.")

    try:
        allowlist_check(data)
    except (OSError, ValueError):
        pass
    try:
        with P.session_state(data) as st:  # baseline for git-based change tracking (W3, commit nudge)
            if "snap" not in st:
                st["snap"] = P.snapshot(root)
                st["last_head"] = st["snap"]["head"]
        prune_sessions()
    except (OSError, ValueError):
        pass

    if lines:
        P.emit({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}})


if __name__ == "__main__":
    P.run(main, hook="session_start")
