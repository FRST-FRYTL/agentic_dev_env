"""owner-review skill script: new review file + index rows, status updates, input validation."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "skills" / "owner-review" / "scripts" / "new_review.py"


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args, "--root", str(root)], capture_output=True, text=True)


def rows(root: Path) -> list[str]:
    return [l for l in (root / "reviews" / "index.md").read_text().splitlines() if l.startswith("| 2")]


def test_new_creates_file_and_index_newest_first(tmp_path):
    assert run(tmp_path, "new", "first", "--title", "First", "--date", "2026-01-01").returncode == 0
    assert run(tmp_path, "new", "second", "--title", "Second", "--date", "2026-02-01").returncode == 0
    body = (tmp_path / "reviews" / "2026-01-01-first.md").read_text()
    assert "# Review: First" in body and "- [ ] Go" in body and "Terms used here" in body and "```mermaid" in body
    assert "Status:" not in body
    assert not (tmp_path / "specs").exists()
    r = rows(tmp_path)
    assert "Second" in r[0] and "First" in r[1]


def test_older_date_created_later_sorts_down(tmp_path):
    run(tmp_path, "new", "b", "--date", "2026-05-01")
    run(tmp_path, "new", "a", "--date", "2026-01-01")
    run(tmp_path, "new", "c", "--date", "2026-09-01")
    assert [r[2:12] for r in rows(tmp_path)] == ["2026-09-01", "2026-05-01", "2026-01-01"]


def test_status_and_adr(tmp_path):
    run(tmp_path, "new", "x", "--date", "2026-03-03")
    assert run(tmp_path, "status", "x", "in review").returncode == 0
    assert run(tmp_path, "status", "x", "approved", "--adr", "0042").returncode == 0
    row = rows(tmp_path)[0]
    assert "approved" in row and "ADR 0042" in row


def test_title_with_pipe_and_brackets_is_escaped_and_status_still_works(tmp_path):
    assert run(tmp_path, "new", "t", "--title", "A | B [x] c", "--date", "2026-03-03").returncode == 0
    assert "A \\| B \\[x\\] c" in rows(tmp_path)[0]
    assert run(tmp_path, "status", "t", "approved", "--adr", "0001").returncode == 0
    row = rows(tmp_path)[0]
    assert "approved" in row and "ADR 0001" in row and "A \\| B \\[x\\] c" in row


def test_path_traversal_rejected(tmp_path):
    for slug in ("../x", "a/b", "..", "A b"):
        assert run(tmp_path, "new", slug, "--date", "2026-03-03").returncode != 0
    for date in ("../2026-03-03", "2026-03-03/x", "2026/03/03"):
        assert run(tmp_path, "new", "ok", "--date", date).returncode != 0
    assert run(tmp_path, "status", "../x", "open").returncode != 0
    assert not list(tmp_path.rglob("*.md"))


def test_bad_date_rejected(tmp_path):
    for date in ("2026-13-01", "2026-02-30", "26-01-01", "2026-1-1", "tomorrow"):
        assert run(tmp_path, "new", "ok", "--date", date).returncode != 0


def test_bad_status_and_unknown_slug_and_duplicate(tmp_path):
    run(tmp_path, "new", "a", "--date", "2026-03-03")
    assert run(tmp_path, "status", "a", "maybe").returncode != 0
    assert run(tmp_path, "status", "nope", "open").returncode != 0
    assert run(tmp_path, "new", "a", "--date", "2026-03-03").returncode != 0
