"""Status line script tests: pipe JSON payloads into statusline.sh, check the color codes.

Run: uv run --with pytest pytest .claude/hooks/tests -q   (needs bash, jq, awk)
"""
from __future__ import annotations

import json
import os
import sys
import shutil
import subprocess
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[2] / "skills" / "statusline" / "scripts"
SCRIPT = Path(__file__).resolve().parents[2] / "skills" / "statusline" / "scripts" / "statusline.sh"



@pytest.fixture(autouse=True)
def _need_jq(request):
    if not request.node.name.startswith("test_helper") and not shutil.which("jq"):
        pytest.skip("jq not installed")


def locale_available(name: str) -> bool:
    out = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.lower().replace("-", "")
    return name.lower().replace("-", "") in out.split()

GREEN, YELLOW, ORANGE, RED = "\x1b[32m", "\x1b[33m", "\x1b[38;5;208m", "\x1b[31m"


def run(payload: dict) -> str:
    payload.setdefault("workspace", {"current_dir": "/nonexistent"})
    r = subprocess.run(["bash", str(SCRIPT)], input=json.dumps(payload), capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r.stderr
    return r.stdout


def ctx(model: str, tokens: int, **extra) -> str:
    cw = {"total_input_tokens": tokens, **extra}
    return run({"model": {"id": model, "display_name": model}, "context_window": cw})


@pytest.mark.parametrize("tokens,color", [
    (120_000, GREEN), (149_999, GREEN), (150_000, YELLOW), (200_000, YELLOW),
    (250_000, ORANGE), (499_999, ORANGE), (500_000, RED), (600_000, RED),
])
def test_default_thresholds(tokens, color):
    assert f"ctx:{color}" in ctx("Opus 5.5", tokens)


@pytest.mark.parametrize("tokens,color", [
    (90_000, GREEN), (100_000, YELLOW), (199_999, YELLOW),
    (200_000, ORANGE), (399_999, ORANGE), (400_000, RED), (450_000, RED),
])
def test_haiku_thresholds_by_id_or_name(tokens, color):
    assert f"ctx:{color}" in ctx("claude-HAIKU-5-5", tokens)


def test_percentage_does_not_drive_color():
    assert f"ctx:{GREEN}" in ctx("Opus 5.5", 100_000, used_percentage=95)


def test_compact_hint_at_80_and_not_below():
    assert "↻85%" in ctx("Opus 5.5", 340_000, used_percentage=85)
    assert "↻" not in ctx("Opus 5.5", 340_000, used_percentage=79)
    assert "↻" not in ctx("Opus 5.5", 340_000)


def test_fallback_sums_current_usage():
    out = run({"model": {"display_name": "Opus 5.5"}, "context_window": {"current_usage": {
        "input_tokens": 1000, "cache_read_input_tokens": 200_000, "cache_creation_input_tokens": 5000}}})
    assert f"ctx:{YELLOW}206.0k" in out


def test_missing_context_fields_and_garbage():
    out = run({"model": {"display_name": "Opus 5.5"}})
    assert "ctx:" not in out and "Opus 5.5" in out
    r = subprocess.run(["bash", str(SCRIPT)], input="not json", capture_output=True, text=True, timeout=10)
    assert r.returncode == 0


def test_other_segments_kept():
    out = run({"model": {"display_name": "Sonnet 5.5"}, "effort": {"level": "high"},
               "rate_limits": {"five_hour": {"used_percentage": 12}}, "vim": {"mode": "NORMAL"}})
    assert "Sonnet 5.5 high" in out and "12%" in out and "[NORMAL]" in out


def rate(**windows) -> str:
    return run({"rate_limits": {k: {"used_percentage": v} for k, v in windows.items()}})


@pytest.mark.parametrize("pct,color", [
    (0, GREEN), (49.4, GREEN), (50, YELLOW), (74, YELLOW),
    (75, ORANGE), (89, ORANGE), (90, RED), (100, RED),
])
def test_rate_limit_thresholds(pct, color):
    assert f"5h:{color}" in rate(five_hour=pct)
    assert f"7d:{color}" in rate(seven_day=pct)


def test_rate_limit_values_colored_separately_labels_plain():
    out = rate(five_hour=10, seven_day=95)
    assert f"5h:{GREEN}10%" in out and f"7d:{RED}95%" in out
    assert f"5h:{GREEN}10%\x1b[0m 7d:" in out


def test_rate_limit_missing_fields_omitted():
    assert "7d:" not in rate(five_hour=60) and "5h:" not in rate(seven_day=60)
    out = run({"model": {"display_name": "X"}})
    assert "5h:" not in out and "7d:" not in out


def test_color_follows_rounded_value():
    assert f"5h:{YELLOW}50%" in rate(five_hour=49.6)
    assert f"5h:{GREEN}49%" in rate(five_hour=49.4)
    assert f"7d:{RED}90%" in rate(seven_day=89.6)


@pytest.mark.parametrize("lc", ["C.UTF-8", "de_DE.UTF-8"])
def test_decimal_values_work_under_any_locale(lc):
    if not locale_available(lc):
        pytest.skip(f"locale {lc} not installed")
    payload = {"model": {"display_name": "Opus 5.5"}, "context_window": {"total_input_tokens": 300_000, "used_percentage": 85.5},
               "rate_limits": {"five_hour": {"used_percentage": 85.5}}}
    r = subprocess.run(["bash", str(SCRIPT)], input=json.dumps(payload), capture_output=True, text=True, timeout=10,
                       env={**os.environ, "LC_ALL": lc})
    assert r.returncode == 0 and r.stderr == ""
    assert "5h:" + ORANGE + "86%" in r.stdout and "↻86%" in r.stdout


def test_branch_shown_in_git_repo(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "topic", str(tmp_path)], check=True)
    assert "(topic)" in run({"workspace": {"current_dir": str(tmp_path)}})


# ---- apply_statusline.py (user runs it with `!`; the guard hook must deny the agent running it)

HELPER = SKILL / "apply_statusline.py"


def apply(tmp_path, *args, project=False):
    home, proj = tmp_path / "home", tmp_path / "proj"
    home.mkdir(exist_ok=True), proj.mkdir(exist_ok=True)
    r = subprocess.run([sys.executable, str(HELPER), *args], capture_output=True, text=True, timeout=10,
                       cwd=proj, env={**os.environ, "HOME": str(home)})
    f = (proj if project else home) / ".claude" / "settings.json"
    return r, f


def test_helper_creates_and_merges_keeping_other_keys(tmp_path):
    r, f = apply(tmp_path)
    assert r.returncode == 0 and json.loads(f.read_text())["statusLine"]["command"] == "bash ~/.claude/statusline.sh"
    f.write_text(json.dumps({"env": {"A": "1"}, "permissions": {"allow": ["x"]}}))
    r, f = apply(tmp_path)
    d = json.loads(f.read_text())
    assert d["env"] == {"A": "1"} and d["permissions"] == {"allow": ["x"]} and d["statusLine"]["type"] == "command"
    assert "added" in r.stdout and list(f.parent.glob("settings.json.orig"))


def test_helper_project_level_and_idempotent(tmp_path):
    r, f = apply(tmp_path, "--project", project=True)
    assert json.loads(f.read_text())["statusLine"]["command"] == "bash .claude/statusline.sh"
    r, f = apply(tmp_path, "--project", project=True)
    assert r.returncode == 0 and "nothing to do" in r.stdout


def test_helper_refuses_overwrite_without_force(tmp_path):
    r, f = apply(tmp_path)
    other = {"statusLine": {"type": "command", "command": "my-own.sh"}}
    f.write_text(json.dumps(other))
    r, f = apply(tmp_path)
    assert r.returncode == 1 and "--force" in r.stdout and json.loads(f.read_text()) == other
    r, f = apply(tmp_path, "--force")
    assert r.returncode == 0 and "replaced" in r.stdout
    assert json.loads(f.read_text())["statusLine"]["command"] == "bash ~/.claude/statusline.sh"


def test_helper_rejects_bad_json_and_args(tmp_path):
    r, f = apply(tmp_path)
    f.write_text("{nope")
    r, f = apply(tmp_path)
    assert r.returncode == 1 and f.read_text() == "{nope"
    assert apply(tmp_path, "--bogus")[0].returncode == 2


def test_helper_installs_the_script_and_replaces_a_different_one_only_with_force(tmp_path):
    r, f = apply(tmp_path)
    dst = f.parent / "statusline.sh"
    assert r.returncode == 0 and dst.read_bytes() == (SKILL / "statusline.sh").read_bytes() and dst.stat().st_mode & 0o100
    dst.write_text("#!/bin/sh\necho mine\n")
    r, f = apply(tmp_path)
    assert r.returncode == 1 and "--force" in r.stdout and dst.read_text().endswith("mine\n")
    r, f = apply(tmp_path, "--force")
    assert r.returncode == 0 and dst.read_bytes() == (SKILL / "statusline.sh").read_bytes()
    assert list(dst.parent.glob("statusline.sh.bak-*"))
