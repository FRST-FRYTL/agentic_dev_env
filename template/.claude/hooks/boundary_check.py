#!/usr/bin/env python3
"""Boundary check: keeps product-specific terms out of a generic core/library repo. Stdlib only.

Run at pre-push (`boundary_check` copier option), or by hand:
    python3 .claude/hooks/boundary_check.py [--base REF] [--all] [--allow-missing]

Checks what is about to leave the repo against two things, both configured in
`.claude/hooks/boundary.json` (a guard file):
  * `terms_files`: regex-per-line files kept OUTSIDE the repo (the list itself names the product),
    case-insensitive, `#` comments. Matched against added lines, changed paths, commit messages.
  * `forbidden_paths`: globs that must not be touched in this repo.
Scope: changes since `base` (default `origin/main`, else the upstream, else everything); `--all`
checks every tracked file. At pre-push the pushed range comes from PRE_COMMIT_FROM_REF/TO_REF. Put `\b`
around short terms (`\bacme\b`) so they do not match inside other words. Output is `path:line: term #N`, never the matched text. A line
containing `boundary: allow` is skipped. A missing terms file fails closed unless --allow-missing.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CONFIG = Path(__file__).resolve().parent / "boundary.json"
MARKER = "boundary: allow"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True).stdout


def load_terms(cfg: dict, allow_missing: bool) -> tuple[list[tuple[str, int, re.Pattern]], list[str]]:
    terms, errors = [], []
    for spec in cfg.get("terms_files", []):
        f = Path(os.path.expandvars(os.path.expanduser(spec)))
        if not f.is_file():
            if not allow_missing:
                errors.append(f"terms file not found: {spec} (create it, or push once with SKIP=boundary-check; "
                              "an empty terms file also passes. --allow-missing is for CI)")
            continue
        for no, line in enumerate(f.read_text().splitlines(), 1):
            if line.strip() and not line.lstrip().startswith("#"):
                try:
                    terms.append((f.name, no, re.compile(line.strip(), re.I)))
                except re.error:
                    errors.append(f"{f.name}:{no}: invalid regex")
    return terms, errors


def resolve_base(root: Path, base: str | None) -> str:
    from_ref = os.environ.get("PRE_COMMIT_FROM_REF", "")
    if from_ref.strip("0") and git(root, "rev-parse", "--verify", "-q", from_ref).strip():
        return from_ref  # pre-commit's pushed range (remote sha unknown or all zeros for a new branch: ignored)
    for cand in [base, "@{upstream}"]:
        if cand and git(root, "rev-parse", "--verify", "-q", cand).strip():
            return cand
    return EMPTY_TREE


def to_ref() -> str:
    return os.environ.get("PRE_COMMIT_TO_REF") or "HEAD"  # set by pre-commit at pre-push


def span(base: str) -> list[str]:
    return [base, to_ref()] if base == EMPTY_TREE else [f"{base}...{to_ref()}"]


def added_lines(root: Path, base: str) -> list[tuple[str, int, str]]:
    out, path, no = [], "", 0
    for line in git(root, "diff", "--unified=0", "--no-color", "--diff-filter=d", *span(base)).splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            no = int(m.group(1)) if m else 0
        elif line.startswith("+") and not line.startswith("+++"):
            out.append((path, no, line[1:]))
            no += 1
    return out


def check(root: Path, cfg: dict, terms, base: str | None, scan_all: bool) -> list[str]:
    problems = []
    b = resolve_base(root, base or cfg.get("base", "origin/main"))
    if scan_all:
        paths = git(root, "ls-files").splitlines()
        lines = []
        for rel in paths:
            f = root / rel
            if f.is_file() and f.stat().st_size < 1_000_000:
                lines += [(rel, i, t) for i, t in enumerate(f.read_text(errors="replace").splitlines(), 1)]
        msgs: list[tuple[str, str]] = []
    else:
        paths = git(root, "diff", "--name-only", "--diff-filter=d", *span(b)).splitlines()
        lines = added_lines(root, b)
        rng = to_ref() if b == EMPTY_TREE else f"{b}..{to_ref()}"
        log = git(root, "log", "--format=%x00%H%n%B", rng)  # one call for all commits
        msgs = [(c.split("\n", 1)[0], c.split("\n", 1)[1] if "\n" in c else "") for c in log.split("\0") if c.strip()]
    for rel in paths:
        for g in cfg.get("forbidden_paths", []):
            if fnmatch.fnmatch(rel, g):
                problems.append(f"{rel}: forbidden path (pattern {g})")
        for fname, no, rx in terms:
            if rx.search(rel):
                problems.append(f"{rel}: path matches term #{no} ({fname})")
    for rel, no, text in lines:
        if MARKER in text:
            continue
        for fname, tno, rx in terms:
            if rx.search(text):
                problems.append(f"{rel}:{no}: term #{tno} ({fname})")
    for sha, body in msgs:
        for fname, tno, rx in terms:
            if rx.search(body):
                problems.append(f"commit {sha[:8]}: message matches term #{tno} ({fname})")
    return problems


def main(argv: list[str]) -> int:
    if not CONFIG.exists():
        return 0
    cfg = json.loads(CONFIG.read_text())
    base, scan_all, allow_missing = None, False, False
    it = iter(argv)
    for a in it:
        if a == "--base":
            base = next(it)
        elif a == "--all":
            scan_all = True
        elif a == "--allow-missing":
            allow_missing = True
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip() or ".")
    terms, errors = load_terms(cfg, allow_missing)
    problems = errors + check(root, cfg, terms, base, scan_all)
    for p in dict.fromkeys(problems):
        print(p)
    if problems:
        print("boundary-check: this generic repo must not name the product built on it. Reword or move the text "
              f"to the product repo; `{MARKER}` marks a deliberate exception.", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
