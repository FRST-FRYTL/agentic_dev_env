# Worker brief — <task>

Copy, fill every field, delete this line. The worker sees only this text.

## Goal
One or two sentences: what must be true when done, and why.

## Files
- To change or create: <paths>
- Read first (context): <paths>
- Do NOT touch: <paths, areas, other workers' branches, guard files, the main checkout>

## Spec and decisions
- Spec: <specs/...>  · ADRs and every other ADR still valid on this topic: <eng-wiki/decisions/...>
- Rules that apply now: <pages or lines from CLAUDE.md "Owner rules", project rules>

## Acceptance tests
- Commands that must pass: <test>, <lint>   (exact commands, from the repo root)
- New or changed behaviour that needs its own test: <list>
- Long runs (over ~1 minute): start them as background runs, never in the foreground, never `nohup`.

## Working rules
- Work in your own worktree/branch (the orchestrator starts you with the Agent `isolation: "worktree"` option, or names a sibling `git worktree add ... -b feat/<task>`). Small commits, signed off,
  message ends with the usual trailer. Never skip hooks. Do not merge, do not push.
- If you must choose a key, name, default, limit or fallback that no spec or ADR fixes: record it
  in <eng-wiki/decisions/ ... or the place the project uses>, flagged "open" for the owner.
- If the brief is unclear or contradicts the code: stop and say so in the report; do not guess.

## Report
Reply with: branch and commit ids · files changed · test output (pass/fail counts) · choices made
that nobody decided · open questions · anything you did not finish. No code dumps.
