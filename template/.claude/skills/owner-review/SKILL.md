---
name: owner-review
description: Use when the owner is asked to approve a design, ADRs or a milestone. Not for reviewing a PR or code.
argument-hint: "new <slug> | status <slug> <state>"
---

# owner-review — one document the owner can check, one ADR that records the decision

A terminal summary is hard to review. This skill puts the review in a document with a fixed shape.
The document is where the owner reviews; the decision always lands in the repo as an ADR.

## Format
Default: Markdown in the project, `reviews/YYYY-MM-DD-<slug>.md`, with Mermaid diagrams, plus the
index `reviews/index.md` (newest first; status `open`, `in review`, `approved`, `rejected`).
If your environment offers a collaborative doc tool with diagrams and comments, you can use it instead:
same structure, and keep the index in the repo with a link to the doc.

## Steps
1. **Create.** `python3 .claude/skills/owner-review/scripts/new_review.py new <slug> --title "<title>"` copies
   `references/review-template.md` to the file and adds an index row (`open`). Run it from the project root.
2. **Fill it** in the order of the structure below. Keep it short: the owner has to read all of it.
3. **Hand over.** Give the owner the path and the one-line ask. Set the row to `in review`:
   `new_review.py status <slug> "in review"`.
4. **Wait.** You cannot see comments made in an external tool or an editor on your own. The owner tells you
   when the review is done; then read the comments (or the edited file), revise, and re-ask if needed.
5. **Record.** Write the decision as an ADR (`architect` skill): accepted or rejected (see below), owner overrides,
   and the build order if any. Set the ADRs it covers to `accepted`. A rejected proposal: keep the ADR `proposed` with a dated
   "Rejected by owner: <reason>" line, or supersede it if a replacement exists (ADR statuses are
   `proposed | accepted | superseded`). Then
   `new_review.py status <slug> approved|rejected --adr <NNNN>` sets the status and links the ADR in the index.

## Structure of the document
1. **Approve first** (top): what exactly the owner is asked to approve, in 3 to 5 lines, and the deadline or blocker if any.
2. **Context**: why now, what changes, what stays. A short paragraph.
3. **One diagram per part that has a shape**: architecture, flows, stores, phases. Mermaid in a fenced
   code block. Nothing drawn for parts without a shape.
4. **Tables** for rules and decisions: id, the rule or decision, options considered, recommendation, effect.
5. **Risks**: what can go wrong, how likely, what limits it.
6. **Checklist** the owner ticks, ending with the line `- [ ] Go`.
7. **Terms used here**: a short table that explains every abbreviation and project word in plain words
   (stage names, ids, branch names such as `main`). If a reader could stumble, add a row.

## Rules
- **Design only.** No real data: no names, mail addresses, tokens, customer or personal content, not even
  redacted. Use invented examples.
- The review doc does not replace the ADR; the ADR is the record, the doc is the working copy.
- One review per decision batch; do not mix unrelated asks.
- Run `status … approved` only after the owner's explicit approval in chat.
