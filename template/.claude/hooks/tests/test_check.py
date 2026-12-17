"""scripts/check.py: the shared check command (tier/only filters, skips, staged paths, signoff)."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "scripts" / "check.py"


@pytest.fixture()
def proj(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(SRC, tmp_path / "scripts" / "check.py")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def setup(proj: Path, checks: list[dict]) -> None:
    (proj / "scripts" / "checks.json").write_text(json.dumps({"checks": checks}))


def check(proj: Path, *args: str, env=None):
    import os
    e = {k: v for k, v in os.environ.items() if k not in ("CI", "CHECK_STRICT", "CHECK_FAIL_ON_SKIP")}
    e.update(env or {})
    return subprocess.run([sys.executable, str(proj / "scripts" / "check.py"), *args], cwd=proj,
                          capture_output=True, text=True, env=e)


PASS = [sys.executable, "-c", "pass"]


def test_only_ignores_tier_and_unknown_name_or_tier_exit_2(proj):
    setup(proj, [{"name": "slow", "cmd": PASS, "tier": "expensive"}])
    assert "ok   slow" in check(proj, "--only", "slow").stdout
    assert "no cheap checks" in check(proj).stdout or "slow" not in check(proj).stdout
    r = check(proj, "--only", "nope")
    assert r.returncode == 2 and "no check named" in r.stdout
    r = check(proj, "--tier", "expnsive")
    assert r.returncode == 2 and "unknown --tier" in r.stdout


def test_skips_over_limit_say_so(proj):
    code = "import sys; print('1 skipped in 0.1s'); print('SKIPPED [1] x.py:3: no jq')"
    setup(proj, [{"name": "t", "cmd": [sys.executable, "-c", code]}])
    assert check(proj, "--only", "t").returncode == 0  # a local run only warns
    r = check(proj, "--only", "t", env={"CHECK_FAIL_ON_SKIP": "1"})
    assert r.returncode == 1 and "skips over limit (1 > 0)" in r.stdout and "exit 0" not in r.stdout
    setup(proj, [{"name": "t", "cmd": [sys.executable, "-c", code], "max_skips": 1}])
    assert check(proj, "--only", "t", env={"CHECK_FAIL_ON_SKIP": "1"}).returncode == 0


def test_missing_command_and_string_cmd_fail_clearly(proj):
    setup(proj, [{"name": "a", "cmd": ["definitely-not-a-tool-xyz"]}, {"name": "b", "cmd": "pytest -q"}])
    r = check(proj, "--only", "a")
    assert r.returncode == 1 and "FAIL a: cannot run" in r.stdout and "Traceback" not in r.stderr
    r = check(proj, "--only", "b")
    assert r.returncode == 1 and "must be a list" in r.stdout


def test_staged_filter_handles_non_ascii_names(proj):
    setup(proj, [{"name": "docs", "cmd": PASS, "paths": ["docs/*"]}, {"name": "src", "cmd": PASS, "paths": ["src/*"]}])
    (proj / "docs").mkdir()
    (proj / "docs" / "Übersicht-é.md").write_text("x")
    subprocess.run(["git", "add", "docs"], cwd=proj, check=True)
    out = check(proj, "--staged").stdout
    assert "ok   docs" in out and "src" not in out


def commit_msg(proj: Path, text: str) -> Path:
    f = proj / "msg.txt"
    f.write_text(text)
    return f


def test_signoff_required_except_while_merging(proj):
    setup(proj, [])
    assert check(proj, "--signoff", str(commit_msg(proj, "feat: x\n"))).returncode == 1
    assert check(proj, "--signoff", str(commit_msg(proj, "feat: x\n\nSigned-off-by: A <a@b.invalid>\n"))).returncode == 0
    # a message that merely starts with "Merge " is not exempt ...
    assert check(proj, "--signoff", str(commit_msg(proj, "Merge things by hand\n"))).returncode == 1
    # ... a real merge in progress (MERGE_HEAD) is
    (proj / ".git" / "MERGE_HEAD").write_text("0" * 40 + "\n")
    assert check(proj, "--signoff", str(commit_msg(proj, "Merge branch 'x'\n"))).returncode == 0


def test_repo_guard_is_a_builtin_check_only_with_sensitive_data(proj):
    setup(proj, [])
    guard = proj / ".claude" / "hooks"
    guard.mkdir(parents=True)
    (guard / "repo_guard.py").write_text("import sys; print('guard ran', sys.argv[1:]); sys.exit(1 if 'bad' in sys.argv else 0)")
    r = check(proj, "--only", "repo-guard")
    assert r.returncode == 2 and "no check named" in r.stdout  # no data_guard.json: not part of the checks
    (guard / "data_guard.json").write_text("{}")
    r = check(proj, "--only", "repo-guard")
    assert r.returncode == 0 and "ok   repo-guard" in r.stdout
    subprocess.run(["git", "add", "-A"], cwd=proj, check=True)
    assert "repo-guard" not in check(proj, "--staged").stdout  # pre-commit's own hook covers the staged files
    (guard / "repo_guard.py").write_text("import sys; sys.exit(1)")
    r = check(proj)
    assert r.returncode == 1 and "FAIL repo-guard" in r.stdout


def test_staged_only_repo_guard_explains_instead_of_silently_passing(proj):
    setup(proj, [])
    (proj / ".claude" / "hooks").mkdir(parents=True)
    (proj / ".claude" / "hooks" / "data_guard.json").write_text("{}")
    r = check(proj, "--staged", "--only", "repo-guard")
    assert r.returncode == 0 and "own pre-commit hook" in r.stdout


def test_hook_tests_run_when_check_py_is_staged(proj):
    setup(proj, [])
    (proj / "scripts" / "check.py").write_text((proj / "scripts" / "check.py").read_text() + "\n")
    subprocess.run(["git", "add", "-A"], cwd=proj, check=True)
    r = check(proj, "--staged")
    assert "hook-tests" in r.stdout
