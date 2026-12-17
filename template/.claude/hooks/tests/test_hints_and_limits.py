"""Always-present checks that belong to orchestrator mode but do not need its skill:
the session-start hint for piled-up branches/worktrees and the wiki_lint size warnings.

Run: uv run --with pytest pytest .claude/hooks/tests -q   (needs git)
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_hooks import env, run  # noqa: E402,F401  (the isolated-project fixture)

LINT = Path(__file__).resolve().parents[2] / "skills" / "wiki" / "scripts" / "wiki_lint.py"


def g(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          capture_output=True, text=True, check=True).stdout


def ctx_of(env, source="startup"):
    r = run(env, "session_start.py", {"source": source})
    return r.json.get("hookSpecificOutput", {}).get("additionalContext", "")


def many(env, n, commit=False, merge=False):
    project = env["project"]
    for i in range(n):
        g(project, "worktree", "add", "-q", str(env["tmp"] / f"w{i}"), "-b", f"b{i}")
        if commit:
            p = env["tmp"] / f"w{i}"
            (p / f"f{i}").write_text("x")
            g(p, "add", ".")
            g(p, "commit", "-q", "-m", "w")
        if merge:
            g(project, "merge", "-q", "--no-ff", "-m", f"m{i}", f"b{i}")


def test_session_hint_counts_merged_worktrees(env):
    many(env, 9, commit=True, merge=True)
    assert "9 merged or stale" in ctx_of(env)


def test_session_hint_silent_at_limit_and_for_active_or_fresh_worktrees(env):
    many(env, 9)  # fresh: still at the base tip, nothing to clean
    assert "cleaned up" not in ctx_of(env)


def test_session_hint_ignores_active_unmerged_worktrees(tmp_path, env):
    many(env, 9, commit=True)
    assert "cleaned up" not in ctx_of(env)


def test_session_hint_not_on_compact(env):
    many(env, 9, commit=True, merge=True)
    assert "cleaned up" in ctx_of(env) and "cleaned up" not in ctx_of(env, "compact")


def lint(wiki):
    return subprocess.run([sys.executable, str(LINT), str(wiki)], capture_output=True, text=True).stdout


def test_lint_warns_on_long_status_and_claude_md(tmp_path):
    wiki = tmp_path / "eng-wiki"
    wiki.mkdir()
    (wiki / "index.md").write_text("# Index\n")
    (wiki / "log.md").write_text("# Log\n")
    (wiki / "status.md").write_text("---\nid: status\ntype: status\nstatus: active\n---\n" + "line\n" * 70)
    (tmp_path / "CLAUDE.md").write_text("rule\n" * 120)
    out = lint(wiki)
    assert "status.md: " in out and "limit 60" in out and "CLAUDE.md: 120 lines" in out


def test_lint_quiet_on_short_files(tmp_path):
    wiki = tmp_path / "eng-wiki"
    wiki.mkdir()
    (wiki / "index.md").write_text("# Index\n")
    (wiki / "log.md").write_text("# Log\n")
    (wiki / "status.md").write_text("---\nid: status\ntype: status\nstatus: active\n---\nshort\n")
    (tmp_path / "CLAUDE.md").write_text("rule\n" * 20)
    assert "limit" not in lint(wiki)
