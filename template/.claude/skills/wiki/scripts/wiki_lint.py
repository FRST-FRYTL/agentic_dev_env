#!/usr/bin/env python3
"""Deterministic eng-wiki checks. Usage: python3 wiki_lint.py [eng-wiki dir]. Exit 1 on errors."""
from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

REQUIRED = ("id", "type", "status")
RECOMMENDED = ("created", "updated", "confidence", "sources")
LINK = re.compile(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)")
STALE_DAYS = 90
NUMBERED = re.compile(r"^(decisions|learnings)/(\d+)-")
STATUS_MAX_LINES = 60   # status.md is injected every session; history belongs in log.md
CLAUDE_MAX_LINES = 100  # CLAUDE.md is always loaded; move lists to hooks/config, details to the wiki


def frontmatter(text: str) -> dict[str, str] | None:
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    fm = {}
    for line in parts[1].splitlines():
        if ":" in line and not line.startswith((" ", "-")):
            k, v = line.split(":", 1)
            fm[k.strip()] = v.split("#")[0].strip()
    return fm


def main(root: Path) -> int:
    errors, warnings = [], []
    index = (root / "index.md").read_text() if (root / "index.md").exists() else ""
    pages = {p.relative_to(root).as_posix(): p for p in root.rglob("*.md")}
    ids: dict[str, str] = {}
    numbers: dict[tuple[str, str], str] = {}
    superseded_ids = set()
    for rel, p in sorted(pages.items()):
        text = p.read_text(errors="replace")
        for target in LINK.findall(text):
            if not target.startswith(("http:", "https:")) and not (p.parent / target).resolve().exists():
                errors.append(f"{rel}: broken link → {target}")
        if rel in ("index.md", "log.md") or rel.startswith("stack/sources"):
            continue
        m = NUMBERED.match(rel)
        if m:  # two pages with one number: parallel branches or writers took the same "next free" number
            key = (m.group(1), str(int(m.group(2))))
            if key in numbers:
                errors.append(f"{rel}: number {m.group(2)} already used by {numbers[key]}; renumber the newer page and its links")
            numbers.setdefault(key, rel)
        fm = frontmatter(text)
        if fm is None:
            errors.append(f"{rel}: missing frontmatter")
            continue
        for k in REQUIRED:
            if not fm.get(k):
                errors.append(f"{rel}: frontmatter lacks '{k}'")
        if rel != "status.md":
            missing = [k for k in RECOMMENDED if k not in fm]
            if missing:
                warnings.append(f"{rel}: frontmatter lacks {', '.join(missing)}")
            expected = rel[:-3]
            if fm.get("id") and fm["id"] != expected:
                warnings.append(f"{rel}: id '{fm['id']}' should be '{expected}'")
        if fm.get("id"):
            if fm["id"] in ids:
                errors.append(f"{rel}: duplicate id {fm['id']} (also {ids[fm['id']]})")
            ids[fm["id"]] = rel
        if fm.get("status") == "superseded":
            superseded_ids.add(fm.get("id", ""))
            if not fm.get("superseded_by"):
                errors.append(f"{rel}: superseded but no superseded_by")
        if rel != "status.md" and rel not in index:
            errors.append(f"{rel}: not listed in index.md")
        upd = fm.get("updated", "")
        try:
            age = (dt.date.today() - dt.date.fromisoformat(upd)).days
            if age > STALE_DAYS and fm.get("status") in ("active", "accepted"):
                warnings.append(f"{rel}: not updated for {age} days, re-confirm or supersede")
        except ValueError:
            warnings.append(f"{rel}: 'updated' is not an ISO date")
    for line in index.splitlines():
        if line.startswith("- [") and "read when" not in line:
            warnings.append(f"index.md: entry without 'read when': {line[:70]}")
    log = (root / "log.md").read_text() if (root / "log.md").exists() else ""
    bad = [l for l in log.splitlines() if l.startswith("## ") and not re.match(r"## \[\d{4}-\d{2}-\d{2}\] \w+ \| ", l)]
    warnings += [f"log.md: malformed heading: {l[:60]}" for l in bad]
    status = root / "status.md"
    if status.exists():
        n = len(status.read_text(errors="replace").splitlines())
        if n > STATUS_MAX_LINES:
            warnings.append(f"status.md: {n} lines (limit {STATUS_MAX_LINES}); move history to log.md, keep it a handover")
    claude = root.resolve().parent / "CLAUDE.md"
    if claude.exists():
        n = len(claude.read_text(errors="replace").splitlines())
        if n > CLAUDE_MAX_LINES:
            warnings.append(f"CLAUDE.md: {n} lines (limit {CLAUDE_MAX_LINES}); it is always loaded: move "
                            "enforced lists to hooks/config and details to the wiki")
    for e in errors:
        print(f"ERROR {e}")
    for w in warnings:
        print(f"WARN  {w}")
    print(f"{len(pages)} pages · {len(errors)} errors · {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "eng-wiki")))
