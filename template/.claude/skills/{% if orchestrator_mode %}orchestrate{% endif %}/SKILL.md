---
name: orchestrate
description: Use when you are the orchestrating session and are about to hand work to a worker or reviewer subagent (write the brief from the template), to open or clean up parallel worktrees, or before a break, a long background run or a context compaction (write the handover). Not for solo edits.
argument-hint: "brief | review | worktrees | handover"
---

# orchestrate — steer, don't type

The roles and the hard rules are in `CLAUDE.md` ("How we work"). This skill holds the parts you
copy from. Open only the reference you need.

If `CLAUDE.md` has no "How we work (orchestrator mode)" block (the option was enabled later; `CLAUDE.md`
is never overwritten by `copier update`), ask the user to paste it from the template.

## brief — hand work to a worker
Copy `references/brief-template.md` into the Agent prompt (or save it as `specs/briefs/<task>.md`
for long jobs and give the path). A worker starts with no context: whatever the brief omits, the
worker guesses. Fill every field; write "none" instead of leaving one out. Put the project's real
test and lint commands in the template once (`tailor`, op init, does this).

## review — hand a change to a reviewer
Copy `references/review-brief-template.md`. Give the reviewer the diff or branch and the specs,
not your conclusion: an agent that is told "this is fine" tends to agree. The reviewer must not
be the worker that wrote the code.

## worktrees — parallel workers
One worktree per worker. Prefer the harness's own isolation (Agent call with `isolation: "worktree"`);
fall back to a sibling worktree: `git worktree add ../wt-<task> -b feat/<task>`. Merge only after
review is green. Worktrees pile up (disk, watcher limits, a slow git panel), so clean up after each merge:
`python3 .claude/skills/orchestrate/scripts/worktrees.py` lists them (merged, UNMERGED, new, dirty,
locked, stale, current); `remove --merged` is a dry run, add `--yes` to do it. Fresh worktrees
(no commits) are kept unless `--include-new`; `--branches --prefix feat/` also deletes merged branches
with that prefix (branches with an upstream are kept unless `--include-upstream`). Unmerged work is
removed only when you name its path and pass `--unmerged --yes` (a detached HEAD first gets a
`wt-rescue/<dir>` branch). Your own worktree and the main checkout are never removed. Session start
prints a hint when more than 8 merged or stale branches/worktrees exist.

## handover — before a break or compaction
Update the "Running" section of `eng-wiki/status.md` (`wiki` skill, op status): background jobs
and agents with ids and worktrees, brief paths, open questions for the owner, the next step once
the wait is over. Do it before ending a day, before any run longer than an hour, and when the
context is near compaction. History goes to `eng-wiki/log.md`, not into status.

## Models
The template names roles only. A mapping is your call, e.g. the strongest model for orchestrator
and reviewers, a faster one for workers: pass `model` in the Agent call, or have `tailor` (op skill)
generate `.claude/agents/worker.md` and `reviewer.md` once the project has settled on one.
