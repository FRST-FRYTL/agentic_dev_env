# Hooks

Barebone guardrails and memory hooks. Python stdlib only, ~20 ms each, no model calls.
Every rule has a **domain** (what it protects) and a **class** (how hard).

| Class | Decision | On hook error | Override |
|---|---|---|---|
| P0 Lock | deny | deny | only the user, outside the session |
| P1 Block | deny | allow (fail open) | `gitleaks:allow` marker / `secret_allowlist.txt` |
| P2 Confirm | ask (→ P1 when autonomous) | allow | the user's answer |
| P3 Advise | context note | allow | ignore it |
| P4 Audit | log only | allow | — |

Domains: **SEC** secrets · **DST** destructive · **OUT** outward · **GRD** guardrails · **KNW** knowledge.

| Script | Event | Rules |
|---|---|---|
| `user_prompt_submit.py` | UserPromptSubmit | S1 secret in prompt (SEC/P1) |
| `pre_tool_use.py` | PreToolUse | G1 test/lint exit code lost in a pipe, G2 `nohup`/`setsid`/`&` detached run (GRD/P3, once per session) · S2 bash guard (DST/OUT P1–P2, SEC P1) · S3 secret + guard paths for file tools, Grep and shell write targets (P0, fails closed) · S4 commit scan incl. `add && commit`, `-a`, pathspecs (SEC/P1) · D1 data-dir guard (SEC, P1 or P0 by config) · project rules |
| `post_tool_use.py` | PostToolUse | S6 output redaction (SEC/P1) · W2 wiki page checks (KNW/P3) · commit nudge when HEAD moves (KNW/P3) |
| `stop.py` | Stop | W3 fallback wiki nudge once per session, from git changes since session start; unindexed-page reminder (KNW/P3) |
| `session_start.py` | SessionStart | W1 status injection (KNW/P3) · git snapshot for change tracking · tool hints · hint when more than 8 linked git worktrees exist · allowlist change detection |
| `config_change.py` | ConfigChange | S5 settings audit (GRD/P4) |
| `_dataguard.py` | PreToolUse (via `pre_tool_use.py`) | D1 blocks file tools, Grep/Glob roots and shell text naming the data dir; active only with `data_guard.json` (`sensitive_data` option) |
| `repo_guard.py`, `boundary_check.py` | pre-commit / pre-push | repo guard (no real data in commits) and boundary check (no product terms in a generic repo); wired by the `sensitive_data` / `boundary_check` options |
| `_policy.py` | — | classes, secret patterns, session state, audit log, evolution events |

**Autonomous sessions** (`bypassPermissions`, `dontAsk`, `auto`, or `AGENT_AUTONOMOUS=1`) turn
every P2 confirm into a P1 block. For long unattended runs, also start Claude with the strict
sandbox profile: `claude --settings .claude/sandbox-autonomous.json` (needs bubblewrap; on Ubuntu
24.04+ a one-time AppArmor profile, see the Claude Code sandboxing docs).

**Switches** (set in `.claude/settings.local.json` → `env`):
`SECURITY_HOOKS=0` turns off SEC/DST/OUT P1–P4 and the G1/G2 hints (GRD/P3); the D1 data guard at P1 · `ENG_WIKI_HOOKS=0` turns off KNW ·
`CLAUDE_HOOK_GUARD=1` silences KNW for headless jobs · `DEV_ENV_EVOLUTION=0` stops evolution
events for this project. **Nothing turns off P0.**

**Project rules**: `.claude/project-rules.json` may add Bash rules of class P1–P3 (tighten only):
`{"rules": [{"id": "deploy", "domain": "OUT", "class": "P2", "pattern": "\\bmake deploy\\b", "reason": "Deploys to prod"}]}`

**Data guard** (`sensitive_data`): `data_guard.json` lists `data_dirs` (paths, globs, env var names), `class` and `allowed_commands` (full-match regexes of count-only commands, no shell metacharacters). Claude may run those even though they name the data dir; everything else naming it is blocked and the message says what to do instead. Messages never print the path. Prefer a `~/...` data dir; an env var entry matches by name when unset (SessionStart warns); a broken config pauses file tools with a clear message but never disables S2/S4. Commands that print real data **without naming the dir** (e.g. `uv run app dump`) cannot be seen by this guard: add them as deny rules to `.claude/project-rules.json`.

**Guard files** (P0 for writes): `.claude/hooks/**`, `.claude/settings*.json` (project and `~/.claude/`),
`.claude/sandbox*.json`, `.claude/statusline.sh` (project and `~/.claude/`), `.mcp.json`, `.pre-commit-config.yaml`, `.repo-guard-allow`; running `apply_user_settings.py` or `apply_statusline.py` counts as a write (the user runs them with `!`). The statusline script tests skip when `jq` is missing.

**Evolution events** are written only when evolution mode is on *and* the project is registered
in the evolution repo's `projects.md` (`evolve setup`).

**Logs**: `${XDG_STATE_HOME:-~/.local/state}/dev-env-hooks/audit.jsonl` (values redacted).

**Gates**: pre-commit (also at `pre-merge-commit`) and CI run the same `python3 scripts/check.py`;
built-in checks are in `check.py`, the project's own in `scripts/checks.json`. Skipped tests are printed and fail with `CHECK_FAIL_ON_SKIP=1`.

**Tests**: `uv run --with pytest pytest .claude/hooks/tests -q`

Hooks are tripwires, not a security boundary: `bash -c`, `python -c` or encoding gets around
regex guards. The deny rules in `settings.json`, the gitleaks pre-commit hook, and the sandbox
profile are the other layers.
