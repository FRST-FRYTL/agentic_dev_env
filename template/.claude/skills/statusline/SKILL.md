---
name: statusline
description: Use when the user wants to set up, change or debug the Claude Code status line (the bar under the prompt), e.g. show branch, model, context size or rate limits, or warn about context rot.
argument-hint: "setup | tune | debug"
---

# statusline — a status line that warns about context rot

Claude Code runs a command, pipes a JSON object into it, and shows what it prints under the prompt.
This skill installs `scripts/statusline.sh` (bash + jq + awk + git, no network) that shows

```
(branch) | Model effort | ctx:213.4k ↻82% | 5h:12% 7d:40% [VIM MODE]
```

The context size is colored by **absolute tokens** (green, yellow, orange, red). A dim `↻NN%`
appears when auto-compaction is near. The `5h:` and `7d:` values are colored by their own percentage
(green below 50, yellow below 75, orange below 90, red from 90; variables `RATE_*` at the top of the script). Why and which numbers: `references/context-thresholds.md`.

## setup
1. Look before writing. Check `~/.claude/settings.json`, `.claude/settings.json` and
   `.claude/settings.local.json` for an existing `statusLine`, and the target script path for an
   existing file. If either exists, show it to the user and ask whether to replace it; back up
   the old script (`<name>.bak-<date>`) first. Never overwrite silently.
2. Check `jq` and `awk` exist (`command -v jq awk`); if `jq` is missing, tell the user how to
   install it and stop.
3. Install and register in one step. The script and `settings.json` are guard files (P0): you cannot
   write them, so give the user this command to run themselves with `!` (use `--project` for a
   project-level install, add `--force` only if they agreed to replace an existing different script
   or `statusLine`):
   `! python3 .claude/skills/statusline/scripts/apply_statusline.py`
   It copies `statusline.sh` to `~/.claude/statusline.sh` (project: `.claude/statusline.sh`), makes it
   executable, and merges `"statusLine": {"type": "command", "command": "bash ~/.claude/statusline.sh"}`
   (project: `bash .claude/statusline.sh`) into `~/.claude/settings.json` (project:
   `.claude/settings.json`), keeping every other key, with backups, and prints what it did. If this
   skill is not in the project (`.claude/skills/statusline/`), tell the user to run the helper from
   where the skill lives.
4. Wait for the user to confirm it ran.
5. Test with sample payloads (below) and show the output to the user. The new line appears on
   the next interaction; a restart is not needed.
6. Briefly explain the segments and thresholds (below) and where to tune them.

## test payloads
```bash
S=~/.claude/statusline.sh
echo '{"model":{"display_name":"Opus 5.5"},"context_window":{"total_input_tokens":120000}}' | bash $S | cat -v   # green
echo '{"model":{"display_name":"Opus 5.5"},"context_window":{"total_input_tokens":300000}}' | bash $S | cat -v   # orange (38;5;208)
echo '{"model":{"display_name":"Haiku 5.5"},"context_window":{"total_input_tokens":150000}}' | bash $S | cat -v   # yellow (haiku scale)
echo '{"model":{"display_name":"Opus 5.5"},"context_window":{"total_input_tokens":340000,"used_percentage":85}}' | bash $S | cat -v  # + ↻85%
echo '{}' | bash $S                                                                                          # no ctx segment, no error
```

## segments
| Segment | Source field | Shown when |
|---|---|---|
| `(branch)` | git in `workspace.current_dir` | inside a git repo |
| model + effort | `model.display_name`, `effort.level` | present |
| `ctx:<tokens>` | `context_window.total_input_tokens`, else sum of `current_usage.*` | present |
| `↻NN%` | `context_window.used_percentage` | at or above 80 |
| `5h:% 7d:%` | `rate_limits.*.used_percentage` | subscription accounts only; each value colored by its own percent |
| `[MODE]` | `vim.mode` | vim mode on |

## thresholds (variables at the top of the script)
| Color | Default (Opus, Sonnet, Fable, unknown) | Haiku |
|---|---|---|
| green | < 150k | < 100k |
| yellow | 150k to < 250k | 100k to < 200k |
| orange | 250k to < 500k | 200k to < 400k |
| red | >= 500k | >= 400k |

Yellow means finish the sub-task, then `/compact <focus>` or `/clear` with a handover. Orange
means measurable quality loss: compact or restart now. Red means well past every reported
quality drop. The numbers are provisional (no dense per-length measurements exist for the
newest models); raise them when better data shows later degradation.

## tune
Edit the variables at the top of the installed script: `DEFAULT_*`, `HAIKU_*` (tokens), `RATE_*`
(percent) and `COMPACT_HINT_PCT`. The change shows on the next interaction.

## debug
- Nothing shows: run the script by hand with a payload; check `jq` is installed and that the
  `statusLine` command path is right. A script that prints nothing or errors hides the line.
- Wrong color: `used_percentage` is not used for color on purpose. Check `total_input_tokens`
  with a payload and the model name match (`haiku` in id or display name selects the Haiku scale).
- Slow: the script must stay pure bash/jq/awk with no network; it runs often.
