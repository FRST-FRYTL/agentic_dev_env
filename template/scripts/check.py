#!/usr/bin/env python3
"""The one check command: pre-commit and CI both run this, so the local gate equals the CI gate.

  python3 scripts/check.py                 run every cheap check (what CI runs)
  python3 scripts/check.py --staged        only checks whose `paths` match staged files (pre-commit)
  python3 scripts/check.py --tier expensive|all
  python3 scripts/check.py --only NAME     one check
  python3 scripts/check.py --signoff FILE  commit-msg: require a Signed-off-by line

Built-in checks live here (they update with the template); the project's own are in scripts/checks.json
(project-owned; `tailor` adds lint and test commands there; `cmd` is an argument list).
Exit code is that of the checks, never of a pipe. Skipped tests are printed, not hidden; with
CHECK_FAIL_ON_SKIP=1 (CI) or `max_skips` they fail the run. A missing `requires` tool fails in CI
(CI=true or CHECK_STRICT=1) and is a loud SKIP elsewhere. Stdlib only.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STRICT = os.environ.get("CI") == "true" or os.environ.get("CHECK_STRICT") == "1"
SKIPPED = re.compile(r"(\d+) skipped")


BUILTIN = [
    {"name": "wiki-lint", "cmd": ["python3", ".claude/skills/wiki/scripts/wiki_lint.py", "eng-wiki"],
     "paths": ["eng-wiki/*", ".claude/skills/wiki/*"]},
    {"name": "hook-tests", "cmd": ["uv", "run", "--with", "pytest", "pytest", ".claude/hooks/tests", "-q", "-rs"],
     "requires": "uv", "paths": [".claude/hooks/*", ".claude/skills/*", "scripts/check.py"]},
]
WORKFLOW_TEST = {"name": "workflow-triggers", "cmd": ["uv", "run", "--with", "pytest", "pytest", "scripts/test_workflows.py", "-q", "-rs"],
                 "requires": "uv", "paths": [".github/*", "scripts/*"]}
# Present when the project opted into `sensitive_data` (the data-guard config exists): CI scans the whole tree.
# Pre-commit already runs the repo guard on the staged files, so --staged leaves it out.
REPO_GUARD = {"name": "repo-guard", "cmd": ["python3", ".claude/hooks/repo_guard.py", "--all"], "not_staged": True}
TIERS = ("cheap", "expensive", "all")


def staged_files() -> list[str]:
    r = subprocess.run(["git", "diff", "--cached", "--name-only", "-z"], cwd=ROOT, capture_output=True)
    return [f for f in r.stdout.decode("utf-8", "replace").split("\0") if f]


def run_check(chk: dict) -> bool:
    name, cmd = chk["name"], chk["cmd"]
    if not isinstance(cmd, list) or not all(isinstance(a, str) for a in cmd) or not cmd:
        print(f"FAIL {name}: 'cmd' must be a list of arguments, e.g. [\"uv\", \"run\", \"pytest\"], not {type(cmd).__name__} {cmd!r}")
        return False
    need = chk.get("requires")
    if need and not shutil.which(need):
        print(f"{'FAIL' if STRICT else 'SKIP'} {name}: '{need}' is not installed" + ("" if STRICT else " (this check did NOT run)"))
        return not STRICT
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    except OSError as exc:
        print(f"FAIL {name}: cannot run {cmd[0]!r}: {exc.strerror or exc}")
        return False
    out = (r.stdout or "") + (r.stderr or "")
    ok = r.returncode == 0
    skips = sum(int(n) for n in SKIPPED.findall(out))
    limit = chk.get("max_skips", 0 if os.environ.get("CHECK_FAIL_ON_SKIP") == "1" else None)
    over = ok and skips and limit is not None and skips > limit
    if over:
        print(f"FAIL {name}: skips over limit ({skips} > {limit}); a skip is not a pass")
        print("\n".join(ln for ln in out.splitlines() if ln.startswith("SKIPPED")))
        return False
    if ok:
        tail = out.strip().splitlines()[-1:] if out.strip() else []
        print(f"ok   {name}" + (f"  ({tail[0]})" if tail else ""))
        if skips:
            print(f"WARN {name}: {skips} test(s) skipped; see the SKIPPED lines (run with -rs) and compare with main")
            print("\n".join(ln for ln in out.splitlines() if ln.startswith("SKIPPED")))
    else:
        print(f"FAIL {name} (exit {r.returncode})\n{out.rstrip()}")
    return ok


def merging() -> bool:
    r = subprocess.run(["git", "rev-parse", "--git-path", "MERGE_HEAD"], cwd=ROOT, capture_output=True, text=True)
    p = Path(r.stdout.strip())
    return bool(r.stdout.strip()) and (p if p.is_absolute() else ROOT / p).exists()


def check_signoff(path: str) -> int:
    if merging() or re.search(r"^Signed-off-by: .+ <.+>", Path(path).read_text(errors="replace"), re.M):
        return 0
    print("commit message lacks a 'Signed-off-by:' line: commit with `git commit -s`")
    return 1


def main(argv: list[str]) -> int:
    if "--signoff" in argv:
        rest = [a for a in argv if a != "--signoff"]
        return check_signoff(rest[0]) if rest else 1
    tier = argv[argv.index("--tier") + 1] if "--tier" in argv else "cheap"
    if tier not in TIERS:
        print(f"unknown --tier {tier!r}; use one of {', '.join(TIERS)}")
        return 2
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    custom = json.loads((ROOT / "scripts" / "checks.json").read_text()).get("checks", [])
    checks = BUILTIN + ([WORKFLOW_TEST] if (ROOT / "scripts" / "test_workflows.py").exists() else []) \
        + ([REPO_GUARD] if (ROOT / ".claude" / "hooks" / "data_guard.json").exists() else []) + custom
    if only:
        checks = [c for c in checks if c["name"] == only]  # an explicit name ignores the tier
        if not checks:
            print(f"no check named {only!r}")
            return 2
    else:
        checks = [c for c in checks if tier == "all" or c.get("tier", "cheap") == tier]
    if "--staged" in argv:
        files = staged_files()
        checks = [c for c in checks if not c.get("not_staged")]
        checks = [c for c in checks if not c.get("paths") or any(fnmatch.fnmatch(f, p) for f in files for p in c["paths"])]
    if not checks:
        if only == "repo-guard" and "--staged" in argv:
            print("repo-guard runs as its own pre-commit hook on staged files; nothing to do here")
            return 0
        print(f"no {tier} checks to run")
        return 0
    results = [run_check(c) for c in checks]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
