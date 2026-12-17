"""Tests for the D1 data-dir guard (hook), the repo guard and the boundary check.

Run: uv run --with pytest pytest .claude/hooks/tests -q
Fake personal data is assembled at runtime so no real-looking literal lives in the repo.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_hooks import HOOKS, bash, decision, env, pre, run as run_hook  # noqa: F401  (env is a fixture)

REPO_GUARD = HOOKS / "repo_guard.py"
BOUNDARY = HOOKS / "boundary_check.py"


# ---------------------------------------------------------------- D1 hook

@pytest.fixture()
def guarded(env):
    data = env["tmp"] / "appdata"
    (data / "mail").mkdir(parents=True)
    (data / "mail" / "a.txt").write_text("secret content")
    cfg = {"data_dirs": [str(data), "$APP_DATA_DIR"], "allowed_commands": ["uv run app stats( --json)?"]}
    (env["hooks"] / "data_guard.json").write_text(json.dumps(cfg))
    env["data"] = data
    env["env"]["APP_DATA_DIR"] = str(data)
    return env


def reason(r):
    return r.json["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("tool", ["Read", "Edit", "Write"])
def test_d1_blocks_file_tools(guarded, tool):
    r = pre(guarded, tool, {"file_path": str(guarded["data"] / "mail" / "a.txt")})
    assert decision(r) == "deny" and "D1-data-dir" in reason(r)
    assert str(guarded["data"]) not in reason(r)  # never echo the path
    assert "allowed_commands" in reason(r)  # says what to do instead


def test_d1_blocks_symlink_into_data_dir(guarded):
    link = guarded["project"] / "innocent.txt"
    link.symlink_to(guarded["data"] / "mail" / "a.txt")
    assert decision(pre(guarded, "Read", {"file_path": "innocent.txt"})) == "deny"


def test_d1_blocks_grep_glob_roots_including_parents(guarded):
    for root in (guarded["data"], guarded["data"].parent, "/"):
        assert decision(pre(guarded, "Grep", {"pattern": "x", "path": str(root)})) == "deny", root
    assert decision(pre(guarded, "Glob", {"pattern": "*.txt", "path": str(guarded["data"])})) == "deny"
    assert decision(pre(guarded, "Grep", {"pattern": "x", "path": str(guarded["data"].parent), "glob": "*.py"})) == "deny"


def test_d1_allows_unrelated_and_project_root(guarded):
    assert pre(guarded, "Read", {"file_path": "eng-wiki/index.md"}).stdout == ""
    assert pre(guarded, "Grep", {"pattern": "x", "path": str(guarded["project"])}).stdout == ""
    assert pre(guarded, "Read", {"file_path": str(guarded["data"]) + "-other/x"}).stdout == ""


@pytest.mark.parametrize("cmd", [
    "cat {d}/mail/a.txt", "ls {d}", "grep -r foo {d}", "cat $APP_DATA_DIR/mail/a.txt", "ls ${APP_DATA_DIR}",
    "uv run app stats; cat {d}/x", "uv run app stats {d}",
])
def test_d1_blocks_shell_text(guarded, cmd):
    r = bash(guarded, cmd.replace("{d}", str(guarded["data"])))
    assert decision(r) == "deny" and "D1-data-dir" in reason(r)


def test_d1_allowlisted_count_command_passes(guarded):
    assert bash(guarded, "uv run app stats --json").stdout == ""
    assert bash(guarded, "uv run app stats").stdout == ""


def test_d1_allowlist_does_not_cover_chained_commands(guarded):
    assert decision(bash(guarded, "uv run app stats && cat $APP_DATA_DIR/x")) == "deny"


def test_d1_commit_message_naming_the_dir_is_data(guarded):
    d = guarded["data"]
    r = bash(guarded, f'git commit -s -m "docs: the data dir {d} is owner-only"')
    assert "D1" not in r.stdout  # a plain message is data; S4 finds nothing to scan here either
    for cmd in (f'git commit -m "$(cat {d}/mail/a.txt)"', f'git commit -m "msg `cat {d}/mail/a.txt`"'):
        assert decision(bash(guarded, cmd)) == "deny"  # substitution inside -m executes


def test_d1_inert_without_config(env):
    assert pre(env, "Read", {"file_path": "/anything/appdata/x"}).stdout == ""


def test_d1_p0_class_ignores_kill_switch(guarded):
    cfg = json.loads((guarded["hooks"] / "data_guard.json").read_text())
    f = str(guarded["data"] / "x")
    assert pre(guarded, "Read", {"file_path": f}, SECURITY_HOOKS="0").stdout == ""  # P1 honours the switch
    cfg["class"] = "P0"
    (guarded["hooks"] / "data_guard.json").write_text(json.dumps(cfg))
    assert decision(pre(guarded, "Read", {"file_path": f}, SECURITY_HOOKS="0")) == "deny"


def test_d1_invalid_config_fails_closed_for_file_tools(guarded):
    (guarded["hooks"] / "data_guard.json").write_text("{not json")
    assert decision(pre(guarded, "Read", {"file_path": "src/app.py"})) == "deny"


def test_d1_config_is_a_guard_file(guarded):
    assert decision(pre(guarded, "Write", {"file_path": ".claude/hooks/data_guard.json"})) == "deny"


# ---------------------------------------------------------------- repo guard

def guard(tmp_path, files: dict[str, str | bytes], *args):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    for name, content in files.items():
        f = repo / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content if isinstance(content, bytes) else content.encode())
    r = subprocess.run([sys.executable, str(REPO_GUARD), *args, *files], cwd=repo, capture_output=True, text=True)
    return r


AT = "@"
CASES = {
    "email": f"contact: jane.doe{AT}gmail.com",
    "phone": "call +49 170 1234567 now",  # repo-guard: allow
    "iban": "pay DE89 3704 0044 0532 0130 00 today",  # repo-guard: allow
    "home-path": "/ho" + "me/" + "jdoe" + "/notes/x.txt",
}


@pytest.mark.parametrize("rule,line", CASES.items())
def test_repo_guard_true_positives_and_no_value_echo(tmp_path, rule, line):
    r = guard(tmp_path, {"a.txt": "ok\n" + line + "\n"})
    assert r.returncode == 1 and f"a.txt:2: {rule}" in r.stdout
    for secret in ("jane.doe", "1234567", "3704", "jdoe"):
        assert secret not in r.stdout + r.stderr


def test_repo_guard_marker_and_invalid_fixtures_pass(tmp_path):
    body = f"fake: jane{AT}family.invalid\nx: bob{AT}example.com\n" + CASES["email"] + "  # repo-guard: allow\n" \
           "see /ho" "me/user/project and /ho" "me/runner/work\nversion pkg" + AT + "1.2.3\nnot an iban DE00 0000 0000 0000 0000 00\n"
    r = guard(tmp_path, {"fixtures.txt": body})
    assert r.returncode == 0, r.stdout


@pytest.mark.parametrize("name", ["inbox.eml", "x/mails.mbox", "c.vcf", "cal.ics", "v.opus", "v.m4a"])
def test_repo_guard_real_data_file_types(tmp_path, name):
    r = guard(tmp_path, {name: "x"})
    assert r.returncode == 1 and "real-data file type" in r.stdout


def test_repo_guard_large_file_and_allow_file(tmp_path):
    r = guard(tmp_path, {"big.txt": "a" * 3000}, "--max-kb", "1")
    assert r.returncode == 1 and "large file" in r.stdout
    (tmp_path / "r" / ".repo-guard-allow").write_text("# fake calendars\nfixtures/*.ics\n")
    r = subprocess.run([sys.executable, str(REPO_GUARD), "fixtures/fake.ics"], cwd=tmp_path / "r", capture_output=True, text=True)
    assert r.returncode == 0


def test_repo_guard_skips_binary_content(tmp_path):
    assert guard(tmp_path, {"img.png": b"\0\0" + CASES["email"].encode()}).returncode == 0


# ---------------------------------------------------------------- boundary check

def git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True)


@pytest.fixture()
def bnd(tmp_path):
    repo = tmp_path / "lib"
    hooks = repo / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "boundary_check.py").write_text(BOUNDARY.read_text())
    terms = tmp_path / "terms.txt"
    terms.write_text("# product names\nacmeapp\nacme[- ]product\n")
    (hooks / "boundary.json").write_text(json.dumps({"terms_files": [str(terms)], "forbidden_paths": ["products/*"], "base": "main"}))
    (repo / "core.py").write_text("print('generic')\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "checkout", "-q", "-b", "feat")
    return repo, hooks / "boundary_check.py", terms


def run_b(repo, script, *args):
    return subprocess.run([sys.executable, str(script), *args], cwd=repo, capture_output=True, text=True)


def test_boundary_clean_diff_passes(bnd):
    repo, script, _ = bnd
    (repo / "core.py").write_text("print('still generic')\n")
    git(repo, "commit", "-qam", "tweak core")
    assert run_b(repo, script).returncode == 0


def test_boundary_flags_added_line_path_message_without_echo(bnd):
    repo, script, _ = bnd
    (repo / "core.py").write_text("print('generic')\n# used by AcmeApp\n")
    (repo / "products").mkdir()
    (repo / "products" / "x.py").write_text("x = 1\n")
    (repo / "acme-product-notes.md").write_text("hi\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "support the acme product")
    r = run_b(repo, script)
    assert r.returncode == 1
    assert "core.py:2: term #" in r.stdout
    assert "products/x.py: forbidden path" in r.stdout
    assert "acme-product-notes.md: path matches term" in r.stdout
    assert "commit " in r.stdout and "message matches term" in r.stdout
    assert "acmeapp" not in (r.stdout + r.stderr).lower()


def test_boundary_ignores_removed_lines_and_marker(bnd):
    repo, script, _ = bnd
    (repo / "core.py").write_text("print('generic')  # acmeapp boundary: allow\n")
    git(repo, "commit", "-qam", "note")
    assert run_b(repo, script).returncode == 0


def test_boundary_missing_terms_file_fails_closed(bnd):
    repo, script, terms = bnd
    terms.unlink()
    assert run_b(repo, script).returncode == 1
    assert run_b(repo, script, "--allow-missing").returncode == 0


def test_boundary_all_scans_tracked_files_and_no_config_is_noop(bnd):
    repo, script, _ = bnd
    (repo / "core.py").write_text("# acmeapp\n")
    git(repo, "commit", "-qam", "x")
    assert run_b(repo, script, "--all").returncode == 1
    (script.parent / "boundary.json").unlink()
    assert run_b(repo, script, "--all").returncode == 0


def test_repo_guard_skips_copier_answers(tmp_path):
    assert guard(tmp_path, {".copier-answers.yml": "_src_path: /ho" + "me/jdoe/template\n"}).returncode == 0


# ---------------------------------------------------------------- review fixes (probe cases)

@pytest.mark.parametrize("cmd", [
    "cat <<EOF | bash\ncat {d}/mail/a.txt\nEOF",
    "/bin/bash <<EOF\ncat {d}/mail/a.txt\nEOF",
    "sudo bash <<EOF\ncat {d}/mail/a.txt\nEOF",
    "uv run python - <<'EOF'\nprint(open('{d}/mail/a.txt').read())\nEOF",
    "python3 - <<'EOF'\nprint(open('{d}/mail/a.txt').read())\nEOF",
    "sqlite3 <<EOF\n.open {d}/x.db\nselect 1;\nEOF",
    "echo $((1<<2))\ncat {d}/mail/a.txt",
    "cat link/mail/a.txt",
    "cd {p} && cat {n}/mail/a.txt",
    "cat '{d}'/mail/a.txt",
    "cat {d}//mail/a.txt",
    "cat {p}/./{n}/mail/a.txt",
    "cat {p}/{n}*/mail/a.txt",
    "cat ${APP_DATA_DIR:-/x}/mail/a.txt",
    'cat "$(printenv APP_DATA_DIR)/mail/a.txt"',
    "python3 -c 'import os;print(open(os.environ[\"APP_DATA_DIR\"]).read())'",
    "uv run app stats {d}",
])
def test_probe_bypasses_are_blocked(guarded, cmd):
    d = guarded["data"]
    (guarded["project"] / "link").symlink_to(d)
    r = bash(guarded, cmd.replace("{d}", str(d)).replace("{p}", str(d.parent)).replace("{n}", d.name))
    assert decision(r) == "deny" and "D1-data-dir" in reason(r)


@pytest.mark.parametrize("cmd", [
    "cat > notes.md <<'EOF'\nthe data dir is {d}/mail\nEOF",
    "tee notes.md <<EOF\n{d}\nEOF",
    'git commit -s -m "$(cat <<\'EOF\'\ndocs: data dir {d} is owner-only\nEOF\n)"',
    "echo $((1<<2))",
    "uv run app stats",
    "git log --oneline",
])
def test_probe_safe_commands_pass(guarded, cmd):
    r = bash(guarded, cmd.replace("{d}", str(guarded["data"])))
    assert "D1" not in r.stdout


def test_probe_glob_and_grep_cases(guarded):
    d = guarded["data"]
    (guarded["project"] / "link").symlink_to(d)
    for ti in ({"pattern": "x", "path": "link"}, {"pattern": "x", "path": str(d.parent) + "/.."},
               {"pattern": "x", "path": str(d), "glob": "*"}):
        assert decision(pre(guarded, "Grep", ti)) == "deny", ti
    for ti in ({"pattern": str(d.parent) + "/*/mail/*"}, {"pattern": "**/*", "path": str(d.parent)}):
        assert decision(pre(guarded, "Glob", ti)) == "deny", ti
    assert pre(guarded, "Read", {"file_path": str(d.parent / "elsewhere.txt")}).stdout == ""


def test_unset_env_var_matches_by_name_and_says_so(env):
    (env["hooks"] / "data_guard.json").write_text(json.dumps({"data_dirs": ["$NOPE_DATA_DIR"]}))
    r = bash(env, "cat ${NOPE_DATA_DIR:-x}/a")
    assert decision(r) == "deny" and "NOPE_DATA_DIR is not set" in reason(r)
    assert bash(env, "ls").stdout == ""
    s = run_hook(env, "session_start.py", {"hook_event_name": "SessionStart", "source": "startup"})
    assert "NOPE_DATA_DIR is not set" in s.stdout


def test_broken_config_pauses_file_tools_with_clear_message_but_keeps_s2(guarded):
    (guarded["hooks"] / "data_guard.json").write_text('{"data_dirs": ["' + str(guarded["data"]) + '", oops')
    r = pre(guarded, "Read", {"file_path": "README.md"})
    assert decision(r) == "deny" and "D1-config" in reason(r) and "data_guard.json is invalid" in reason(r)
    assert decision(bash(guarded, "git push --force origin x")) == "deny"
    assert "S2-force-push" in reason(bash(guarded, "git push --force origin x"))
    assert bash(guarded, "ls").stdout == ""  # nothing data-naming: Bash keeps working
    assert "D1-config" in reason(bash(guarded, f"cat {guarded['data']}/x"))  # salvaged dir still matches
    s = run_hook(guarded, "session_start.py", {"hook_event_name": "SessionStart", "source": "startup"})
    assert "invalid" in s.stdout


def test_double_quoted_message_with_substitution_is_not_stripped_and_allowlist_uses_raw(guarded):
    d = guarded["data"]
    assert decision(bash(guarded, f'git commit -m "$(cat {d}/x)"')) == "deny"
    # allowlisted prefix followed by more commands never passes
    assert decision(bash(guarded, f"uv run app stats\ncat {d}/x")) == "deny"


def test_allowlist_may_contain_configured_env_var(guarded):
    cfg = json.loads((guarded["hooks"] / "data_guard.json").read_text())
    cfg["allowed_commands"] = ["uv run app count --dir \\$APP_DATA_DIR", "uv run app stats"]
    (guarded["hooks"] / "data_guard.json").write_text(json.dumps(cfg))
    assert bash(guarded, "uv run app count --dir $APP_DATA_DIR").stdout == ""
    assert decision(bash(guarded, "uv run app count --dir $APP_DATA_DIR; ls")) == "deny"


def test_repo_guard_allow_file_is_a_guard_path(guarded):
    assert decision(pre(guarded, "Write", {"file_path": ".repo-guard-allow"})) == "deny"
    assert decision(bash(guarded, "echo '*' >> .repo-guard-allow")) == "deny"


def test_distinctive_folder_name_matches_but_common_or_project_name_does_not(env):
    d = env["tmp"] / "data"
    (env["hooks"] / "data_guard.json").write_text(json.dumps({"data_dirs": [str(d), str(env["tmp"] / "proj")]}))
    assert bash(env, "echo data").stdout == ""  # "data" is a stoplist word; the project folder name is skipped
    assert bash(env, "ls proj-notes").stdout == ""


def test_relative_entry_is_weak_but_slash_tokens_resolve(env):
    (env["project"] / "data").mkdir()
    (env["hooks"] / "data_guard.json").write_text(json.dumps({"data_dirs": ["data"]}))
    assert decision(bash(env, "cat ./data/x")) == "deny"
    assert decision(pre(env, "Read", {"file_path": "data/x"})) == "deny"
    assert bash(env, 'grep -rn "data" src/').stdout == ""  # documented weakness: bare word is not matched


def test_repo_guard_false_positives(tmp_path):
    uuid = "id: 123e4567-e89b-12d3-a456-426614174000\nrun: ssh git" + AT + "github.com:org/repo.git\n"
    home = "/ho" + "me/"
    body = uuid + "".join(f"{home}{n}/x\n" for n in ("vscode", "node", "ubuntu", "codespace", "ec2-user"))
    assert guard(tmp_path, {"f.txt": body}).returncode == 0


def test_repo_guard_lockfile_skipped_before_size_check(tmp_path):
    assert guard(tmp_path, {"uv.lock": "a" * 3000}, "--max-kb", "1").returncode == 0


def test_boundary_honours_pre_commit_refs_and_hints(bnd, monkeypatch):
    repo, script, terms = bnd
    (repo / "core.py").write_text("# acmeapp\n")
    git(repo, "commit", "-qam", "first")
    mid = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    (repo / "core.py").write_text("# acmeapp\n# fine\n")
    git(repo, "commit", "-qam", "second")
    e = {**__import__("os").environ, "PRE_COMMIT_FROM_REF": mid, "PRE_COMMIT_TO_REF": "HEAD"}
    r = subprocess.run([sys.executable, str(script)], cwd=repo, capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stdout  # only the second commit is in the pushed range
    terms.unlink()
    r = run_b(repo, script)
    assert "SKIP=boundary-check" in r.stdout
