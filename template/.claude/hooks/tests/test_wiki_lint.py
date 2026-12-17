"""wiki_lint.py: number-collision check (two ADRs or learnings with one number)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

LINT = Path(__file__).resolve().parents[2] / "skills" / "wiki" / "scripts" / "wiki_lint.py"


def page(root: Path, rel: str, index: list[str]) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\nid: {rel[:-3]}\ntype: decision\nstatus: accepted\ncreated: 2026-01-01\nupdated: 2026-01-01\n"
                 f"confidence: high\nsources: []\n---\n# x\n")
    index.append(f"- [{rel}]({rel}) — read when: testing")


def lint(tmp_path: Path, *rels: str):
    root = tmp_path / "eng-wiki"
    index: list[str] = []
    for rel in rels:
        page(root, rel, index)
    (root / "index.md").write_text("# Index\n" + "\n".join(index) + "\n")
    return subprocess.run([sys.executable, str(LINT), str(root)], capture_output=True, text=True)


def test_clean_numbering_passes(tmp_path):
    r = lint(tmp_path, "decisions/0001-a.md", "decisions/0002-b.md", "learnings/0001-c.md")
    assert r.returncode == 0, r.stdout


def test_same_number_in_decisions_is_an_error(tmp_path):
    r = lint(tmp_path, "decisions/0003-a.md", "decisions/0003-b.md")
    assert r.returncode == 1
    assert "number 0003 already used by decisions/0003-a.md" in r.stdout


def test_same_number_in_learnings_is_an_error_but_not_across_folders(tmp_path):
    assert lint(tmp_path, "learnings/0007-a.md", "learnings/0007-b.md").returncode == 1
    assert lint(tmp_path / "x", "decisions/0007-a.md", "learnings/0007-b.md").returncode == 0
