#!/usr/bin/env bash
# Claude Code status line (statusline skill). Receives a JSON object on stdin.
# Needs: bash, jq, awk, git (no network).
#
# Format: (branch) | <Model> <effort> | ctx:<tokens> [↻pct] | 5h:x% 7d:x% [VIM MODE]
#
# The ctx color uses ABSOLUTE tokens: context rot is driven by token count, not by the share of
# the window. `used_percentage` is relative to the auto-compact window since Claude Code v2.1.336,
# so it only drives the dim "↻NN%" hint (shown at >= COMPACT_HINT_PCT: auto-compaction is near).
# 5h:/7d: values are colored by their own percent (green <50, yellow <75, orange <90, red >=90).
# Rationale and sources: references/context-thresholds.md. Tune the thresholds below.

# --- thresholds (tokens): below YELLOW is green, then yellow, orange, red ---
DEFAULT_YELLOW=150000; DEFAULT_ORANGE=250000; DEFAULT_RED=500000
# Haiku: stricter (higher per-token price above 100k, no measured quality data)
HAIKU_YELLOW=100000;   HAIKU_ORANGE=200000;   HAIKU_RED=400000
COMPACT_HINT_PCT=80
# Rate limits (5h/7d, percent): each value colored by its own percentage, same scheme
RATE_YELLOW=50; RATE_ORANGE=75; RATE_RED=90

# printf and awk must use "." as decimal point whatever the user locale (under de_DE, printf %.0f of 85.5 fails)
export LC_ALL=C LC_NUMERIC=C

input=$(cat)

# --- helpers ---
jq_val() { echo "$input" | jq -r "$1 // empty" 2>/dev/null; }

# ANSI colors (rendered in the terminal's dimmed palette)
RESET="\033[0m"
DIM="\033[2m"
GREEN="\033[32m"
YELLOW="\033[33m"
BLUE="\033[34m"
MAGENTA="\033[35m"
CYAN="\033[36m"
RED="\033[31m"
ORANGE="\033[38;5;208m"

# --- data extraction ---
cwd=$(jq_val '.workspace.current_dir')
[ -z "$cwd" ] && cwd=$(jq_val '.cwd')
[ -z "$cwd" ] && cwd="$(pwd)"

# git branch (fast, no optional-locks)
branch=""
if git --no-optional-locks -C "$cwd" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    branch=$(git --no-optional-locks -C "$cwd" symbolic-ref --short HEAD 2>/dev/null)
    [ -z "$branch" ] && branch=$(git --no-optional-locks -C "$cwd" rev-parse --short HEAD 2>/dev/null)
fi

# reasoning effort (only present when model supports it)
effort_level=$(jq_val '.effort.level')
# fallback: show "think" when extended thinking is enabled but no effort field
if [ -z "$effort_level" ]; then
    thinking=$(jq_val '.thinking.enabled')
    [ "$thinking" = "true" ] && effort_level="think"
fi

# model name — use display_name from the model object; fall back to humanizing a string ID
model_display=$(jq_val '.model.display_name')
if [ -z "$model_display" ]; then
    model_raw=$(echo "$input" | jq -r '.model | strings // empty' 2>/dev/null)
    if [ -n "$model_raw" ]; then
        model_display=$(echo "$model_raw" | awk '{
            sub(/.*claude-/, "")
            n = split($0, parts, "-")
            family = parts[1]
            family = toupper(substr(family,1,1)) substr(family,2)
            ver = ""
            for (i=2; i<=n; i++) {
                if (parts[i] ~ /^[0-9]+$/) {
                    ver = (ver == "") ? parts[i] : ver "." parts[i]
                    if (split(ver, vp, ".") >= 2) break
                } else break
            }
            print family " " ver
        }')
    fi
fi

# context window usage
ctx_used=$(jq_val '.context_window.total_input_tokens')
# fallback: sum of the last call's usage (input + cache read + cache creation)
if [ -z "$ctx_used" ]; then
    ctx_used=$(echo "$input" | jq -r '.context_window.current_usage // empty
        | ((.input_tokens // 0) + (.cache_read_input_tokens // 0) + (.cache_creation_input_tokens // 0))' 2>/dev/null)
fi
model_id=$(jq_val '.model.id')
ctx_used_pct=$(jq_val '.context_window.used_percentage')

# rate limits (Claude.ai subscribers)
rate_5h=$(jq_val '.rate_limits.five_hour.used_percentage')
rate_7d=$(jq_val '.rate_limits.seven_day.used_percentage')

# vim mode (optional)
vim_mode=$(jq_val '.vim.mode')

# --- format helpers ---
# round to an integer; colors and thresholds use the rounded value so the color matches what is shown
round0() { awk -v n="$1" 'BEGIN { printf "%.0f", n }'; }

fmt_k() {
    local n="$1"
    [ -z "$n" ] && return
    awk -v n="$n" 'BEGIN { if (n >= 1000) printf "%.1fk", n/1000; else printf "%d", n }'
}

# color by absolute tokens: args = tokens, yellow-at, orange-at, red-at
fmt_tok_color() {
    awk -v t="$1" -v y="$2" -v o="$3" -v r="$4" -v G="$GREEN" -v Y="$YELLOW" -v O="$ORANGE" -v R="$RED" \
        'BEGIN { if (t < y) print G; else if (t < o) print Y; else if (t < r) print O; else print R }'
}

# color by percentage (rate limits): arg = percent; thresholds RATE_* from the top
fmt_pct_color() {
    awk -v p="$1" -v y="$RATE_YELLOW" -v o="$RATE_ORANGE" -v r="$RATE_RED" -v G="$GREEN" -v Y="$YELLOW" -v O="$ORANGE" -v R="$RED" \
        'BEGIN { if (p < y) print G; else if (p < o) print Y; else if (p < r) print O; else print R }'
}

# --- build segments ---
parts=()

# 1. git branch (no machine name or project path)
if [ -n "$branch" ]; then
    parts+=("$(printf "%b(%s)%b" "$MAGENTA" "$branch" "$RESET")")
fi

# 2. model name + reasoning level (omitted when both absent)
if [ -n "$model_display" ] || [ -n "$effort_level" ]; then
    label="${model_display}"
    [ -n "$effort_level" ] && label="${label:+$label }${effort_level}"
    parts+=("$(printf "%b%s%b" "$CYAN" "$label" "$RESET")")
fi

# 3. context: raw token count, color-coded by absolute tokens (see header)
if [ -n "$ctx_used" ]; then
    case "$(printf '%s %s' "$model_id" "$model_display" | tr '[:upper:]' '[:lower:]')" in
        *haiku*) tok_color=$(fmt_tok_color "$ctx_used" "$HAIKU_YELLOW" "$HAIKU_ORANGE" "$HAIKU_RED") ;;
        *)       tok_color=$(fmt_tok_color "$ctx_used" "$DEFAULT_YELLOW" "$DEFAULT_ORANGE" "$DEFAULT_RED") ;;
    esac
    ctx_str=$(printf "ctx:%b%s%b" "$tok_color" "$(fmt_k "$ctx_used")" "$RESET")
    # auto-compact hint (used_percentage is relative to the auto-compact window)
    ctx_pct_r=$(round0 "$ctx_used_pct")
    if [ -n "$ctx_used_pct" ] && [ "$ctx_pct_r" -ge $COMPACT_HINT_PCT ]; then
        ctx_str="${ctx_str}$(printf "%b ↻%s%%%b" "$DIM" "$ctx_pct_r" "$RESET")"
    fi
    parts+=("$ctx_str")
fi

# 4. rate limits: label in default color, each value colored by its own percentage (see header)
rate_str=""
add_rate() { # args: label, value (skipped when empty)
    [ -z "$2" ] && return
    local r c; r=$(round0 "$2"); c=$(fmt_pct_color "$r")
    rate_str="${rate_str:+$rate_str }$(printf "%s:%b%s%%%b" "$1" "$c" "$r" "$RESET")"
}
add_rate 5h "$rate_5h"
add_rate 7d "$rate_7d"
[ -n "$rate_str" ] && parts+=("$rate_str")

# 5. vim mode (appended only when active)
[ -n "$vim_mode" ] && parts+=("$(printf "%b[%s]%b" "$YELLOW" "$vim_mode" "$RESET")")

# --- join with " | " separator and print ---
sep="$(printf "%b | %b" "$DIM" "$RESET")"
result=""
for part in "${parts[@]}"; do
    if [ -z "$result" ]; then
        result="$part"
    else
        result="${result}${sep}${part}"
    fi
done

printf "%s\n" "$result"
