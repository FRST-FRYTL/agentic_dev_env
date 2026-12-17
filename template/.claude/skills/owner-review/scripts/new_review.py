#!/usr/bin/env python3
"""Create review files and keep reviews/index.md. Stdlib only.

  new_review.py new <slug> [--title T] [--date YYYY-MM-DD] [--root DIR]
  new_review.py status <slug> <open|"in review"|approved|rejected> [--adr NNNN] [--root DIR]
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

STATES = ("open", "in review", "approved", "rejected")
HEADER = "| Date | Review | Status | Decision |\n|---|---|---|---|\n"
TEMPLATE = Path(__file__).resolve().parent.parent / "references" / "review-template.md"


def esc(s: str) -> str:
    return " ".join(s.split()).replace("\\", "\\\\").replace("|", "\\|").replace("[", "\\[").replace("]", "\\]")


def cells(ln: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<!\\)\|", ln.strip().strip("|"))]


def sort_rows(text: str) -> str:
    """Keep header lines, then data rows sorted by date descending (stable)."""
    lines = text.rstrip("\n").split("\n")
    rows = [l for l in lines if re.match(r"\| \d{4}-\d\d-\d\d ", l)]
    rest = [l for l in lines if l not in rows]
    return "\n".join(rest + sorted(rows, key=lambda l: l[2:12], reverse=True)) + "\n"


def new(root: Path, slug: str, title: str, date: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        sys.exit("slug must be lowercase letters, digits and dashes")
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
        sys.exit("date must be YYYY-MM-DD")
    try:
        dt.date.fromisoformat(date)
    except ValueError:
        sys.exit("date is not a valid calendar date")
    d = root / "reviews"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{date}-{slug}.md"
    if f.exists():
        sys.exit(f"{f} exists")
    f.write_text(TEMPLATE.read_text().replace("{{TITLE}}", title).replace("{{DATE}}", date))
    idx = d / "index.md"
    text = idx.read_text() if idx.exists() else "# Review index\n\nNewest first.\n\n" + HEADER
    text = text.rstrip("\n") + "\n" + f"| {date} | [{esc(title)}]({f.name}) | open | |\n"
    idx.write_text(sort_rows(text))
    return f


def status(root: Path, slug: str, state: str, adr: str | None) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        sys.exit("slug must be lowercase letters, digits and dashes")
    if state not in STATES:
        sys.exit(f"status must be one of {STATES}")
    idx = root / "reviews" / "index.md"
    if not idx.exists():
        sys.exit("no index")
    lines, hit = idx.read_text().split("\n"), False
    for i, ln in enumerate(lines):
        if re.search(rf"\]\(\d{{4}}-\d\d-\d\d-{re.escape(slug)}\.md\)", ln):
            c = cells(ln)
            c[2] = state
            if adr:
                if not re.fullmatch(r"\d{4}", adr):
                    sys.exit("adr must be 4 digits")
                c[3] = f"ADR {adr}"
            lines[i] = "| " + " | ".join(c) + " |"
            hit = True
            break
    if not hit:
        sys.exit(f"no index row for {slug}")
    idx.write_text(sort_rows("\n".join(lines)))


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("slug")
    n.add_argument("--title")
    n.add_argument("--date", default=dt.date.today().isoformat())
    s = sub.add_parser("status")
    s.add_argument("slug")
    s.add_argument("state")
    s.add_argument("--adr")
    for x in (n, s):
        x.add_argument("--root", default=".")
    a = p.parse_args()
    root = Path(a.root)
    if a.cmd == "new":
        print(new(root, a.slug, a.title or a.slug.replace("-", " ").capitalize(), a.date))
    else:
        status(root, a.slug, a.state, a.adr)


if __name__ == "__main__":
    main()
