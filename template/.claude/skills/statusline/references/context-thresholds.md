# Context thresholds: why absolute tokens

Summary of a research pass (December 2026) on when quality drops in long Claude Code sessions.
Numbers are provisional; see "Uncertainty".

## Findings
- Anthropic describes context rot as a gradient without a cliff and names no number. More
  context is not automatically better; recall and precision fall as tokens grow.
- Independent agentic-coding measurement (Opus 5, 20 terminal tasks, context pre-filled): flat
  with unrelated filler; with task-related material the solve rate fell about 15% relative at
  250k tokens and about 20% at 500k. Real sessions are mostly task-related material, so the
  pessimistic curve applies.
- Opus 5.5 on a graph-reasoning benchmark: 90.6% up to 128k, 66.8% for 256k to 1M tokens. The
  knee lies between 128k and 256k.
- Previous generation (Opus 4.6, MRCR v2 8 needles): 93% at 256k, 76% at 1M. Agentic tool use
  degrades earlier than pure retrieval (an older Opus: 96 at 8k, 65 at 64k, 34 at 128k).
- Practitioners without controlled data land on similar bands: comfortable below about 100k to
  150k, caution to about 250k, clearly worse above.
- Confusable distractor content hurts at small amounts; a session with many failed attempts on
  the same file rots earlier than its token count suggests. Anthropic advises `/clear` after two
  failed corrections.

## Why absolute tokens, not percent of the window
- A bigger window lengthens the degradation curve, it does not shift it. A percent rule cannot
  be right for a 200k and a 1M window at once ("red at 80%" is 160k or 800k).
- Anthropic's own tools use fixed values: the `exceeds_200k_tokens` status line field is "a
  fixed threshold regardless of actual context window size"; server-side compaction defaults to
  150k input tokens and tool-result clearing to 100k.
- `used_percentage` changed meaning in Claude Code v2.1.336: it is `total_input_tokens` as a
  percentage of the **auto-compact window** (400k when `autoCompactWindow` is `auto` on 1M
  models, 1M when set to 1000000). Percent of the full window is
  `total_input_tokens * 100 / context_window_size`. So `used_percentage` answers "how close is
  auto-compaction", which is a cost and overflow limit, not a quality limit. It can be null
  early in a session.
- `total_input_tokens` is the fill of the last API call (input + cache read + cache creation).
  `/context` can show more until the next response.

## Thresholds
| Color | Default | Haiku | Meaning |
|---|---|---|---|
| green | < 150k | < 100k | quality at short-context level |
| yellow | 150k to < 250k | 100k to < 200k | finish the sub-task, then `/compact <focus>` or `/clear` |
| orange | 250k to < 500k | 200k to < 400k | measurable loss; compact or restart now |
| red | >= 500k | >= 400k | clearly degraded by all sources |
| hint `↻NN%` | `used_percentage` >= 80 | same | auto-compaction is near |

Haiku is stricter as caution plus a cost signal (prompts above 100k tokens cost more per token
on Haiku 5.5); there is no measured quality curve for it.

## Uncertainty
- No dense per-length curve exists for the current 5.x models; the thresholds are transferred
  from Opus 5, Opus 5.5 graph reasoning, the 4.x generation and practitioner reports.
- The agentic study has three measurement points and 20 tasks, without confidence intervals.
- A token count underestimates rot in sessions with many retries.
- Expect the yellow limit to move first when new data arrives; 250k rests on a measurement and
  several independent reports.

## Sources
- https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- https://platform.claude.com/docs/en/build-with-claude/context-windows
- https://code.claude.com/docs/en/statusline (context window fields)
- https://code.claude.com/docs/en/model-config#compaction-near-400k-on-a-1m-model
- https://code.claude.com/docs/en/best-practices
- https://platform.claude.com/docs/en/build-with-claude/compaction-threshold
- https://platform.claude.com/docs/en/build-with-claude/context-editing
- https://www.boolean.ai/blog/context-rot-quantified
- https://www.datacamp.com/blog/gemini-4-neon-vs-claude-opus-5-5
- https://www.anthropic.com/news/claude-opus-4-6
- https://arxiv.org/html/2602.07962v1 (LOCA-bench)
- https://github.com/anthropics/claude-code/blob/main/CHANGELOG.md
