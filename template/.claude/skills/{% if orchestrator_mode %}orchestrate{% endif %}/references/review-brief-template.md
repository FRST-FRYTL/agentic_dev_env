# Review brief — <change>

Copy, fill every field, delete this line. You review code you did not write.

## Under review
- Branch/diff: <branch, commit range or `git diff` command>
- Intent: <the goal from the worker's brief, in your words — not a verdict on whether it succeeded>

## Check against
- Spec: <specs/...>
- Decisions and rules that apply now: <ADRs, "Owner rules" lines, project rules>
- The brief the worker got: <path or pasted>

## Look for
- Behaviour that deviates from the spec or an ADR, including decisions silently reversed.
- Gaps the worker filled on its own (keys, defaults, limits, fallbacks) and whether they were recorded.
- Missing or weak tests; tests that pass without proving the behaviour. Run them yourself.
- Files touched outside the brief's list; secrets or personal data; skipped hooks.

## Report
Verdict (approve / changes needed) · findings ordered by severity, each with file:line and the
rule or spec it breaks · what you ran and its result · open questions for the owner.
Do not edit the code; the orchestrator sends fixes back to a worker.
