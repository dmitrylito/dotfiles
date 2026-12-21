#!/usr/bin/env bash
# Claude Code / Antigravity CLI status line: "<cwd> | 5h: N% | 7d: N%" on the left,
# model/effort/context right-aligned. Reads the status JSON on stdin.
input=$(cat)

model=$(echo "$input" | jq -r '.model.display_name // empty')
# Drop the trailing context-window note, e.g. "Claude Opus 4.8 (1M context)" -> "Claude Opus 4.8"
model="${model%% (*}"
effort=$(echo "$input" | jq -r '.effort.level // .model.effort // empty')
[ -n "$effort" ] && model="$model · $effort"
ctx_used=$(echo "$input" | jq -r '.context_window.used_percentage // empty')
[ -n "$ctx_used" ] && model="$model ($(printf '%.0f' "$ctx_used")%)"

five=$(echo "$input" | jq -r '.rate_limits.five_hour.used_percentage // empty')
five_reset=$(echo "$input" | jq -r '.rate_limits.five_hour.resets_at // empty')
week=$(echo "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty')
week_reset=$(echo "$input" | jq -r '.rate_limits.seven_day.resets_at // empty')

# Antigravity CLI sends .quota.{gemini,3p}-{5h,weekly} with remaining_fraction (0..1)
# and reset_time instead of Claude Code's .rate_limits.
if [ -z "$five" ] && [ -z "$week" ]; then
  bucket_prefix=$(echo "$input" | jq -r '
    ((.model.id // "") + " " + (.model.display_name // "")) | ascii_downcase
    | if test("claude|gpt|sonnet|opus|haiku") then "3p" else "gemini" end
  ')
  five=$(echo "$input" | jq -r --arg k "${bucket_prefix}-5h" '
    .quota[$k] | select(. != null and .disabled != true and .remaining_fraction != null)
    | (1 - .remaining_fraction) * 100
  ')
  five_reset=$(echo "$input" | jq -r --arg k "${bucket_prefix}-5h" '
    .quota[$k] | select(. != null and .disabled != true) | .reset_time // empty
  ')
  week=$(echo "$input" | jq -r --arg k "${bucket_prefix}-weekly" '
    .quota[$k] | select(. != null and .disabled != true and .remaining_fraction != null)
    | (1 - .remaining_fraction) * 100
  ')
  week_reset=$(echo "$input" | jq -r --arg k "${bucket_prefix}-weekly" '
    .quota[$k] | select(. != null and .disabled != true) | .reset_time // empty
  ')
fi

cwd=$(echo "$input" | jq -r '.workspace.current_dir // .cwd // empty')
[ -n "$cwd" ] && cwd="${cwd##*/}"

# Format a resets_at value (unix epoch or ISO 8601) with the given date format;
# prints nothing if the timestamp can't be parsed. GNU date takes -d; macOS BSD date
# has no -d, so fall back to an epoch (jq parses ISO) formatted with date -r.
fmt_reset() {
  local ts=$1 fmt=$2 out
  case "$ts" in
    '')         return ;;
    *[!0-9]*)   out=$(date -d "$ts" "$fmt" 2>/dev/null) ;;
    *)          out=$(date -d "@$ts" "$fmt" 2>/dev/null) ;;
  esac
  if [ -z "$out" ]; then
    case "$ts" in
      *[!0-9]*) ts=$(jq -rn --arg t "$ts" '$t | sub("\\.[0-9]+"; "") | fromdateiso8601' 2>/dev/null) ;;
    esac
    [ -n "$ts" ] && out=$(date -r "$ts" "$fmt" 2>/dev/null)
  fi
  [ -n "$out" ] && printf '%s' "${out# }"
}

# Time left until a resets_at value, e.g. "1hr 20m"; prints nothing if unparseable or past.
fmt_remaining() {
  local epoch mins hours
  epoch=$(fmt_reset "$1" +%s)
  [ -n "$epoch" ] || return
  mins=$(( (epoch - $(date +%s) + 59) / 60 ))
  [ "$mins" -gt 0 ] || return
  hours=$(( mins / 60 ))
  mins=$(( mins % 60 ))
  if [ "$hours" -eq 0 ]; then printf '%dm' "$mins"
  elif [ "$mins" -eq 0 ]; then printf '%dhr' "$hours"
  else printf '%dhr %dm' "$hours" "$mins"
  fi
}

join() {
  local acc=""
  for part in "$@"; do
    [ -z "$part" ] && continue
    [ -n "$acc" ] && acc="$acc | $part" || acc="$part"
  done
  printf '%s' "$acc"
}

five_short="" five_full=""
if [ -n "$five" ]; then
  five_short="5h: $(printf '%.0f' "$five")%"
  reset_str=$(fmt_remaining "$five_reset")
  [ -n "$reset_str" ] && five_full="$five_short (resets in $reset_str)" || five_full="$five_short"
fi
week_short="" week_full=""
if [ -n "$week" ]; then
  week_short="7d: $(printf '%.0f' "$week")%"
  reset_str=$(fmt_reset "$week_reset" '+%a %-l:%M%p')
  [ -n "$reset_str" ] && week_full="$week_short (resets $reset_str)" || week_full="$week_short"
fi

[ -z "$model" ] && [ -z "$cwd$five_short$week_short" ] && exit 0

# Claude Code normally supplies COLUMNS; use 80 when the hook has no terminal.
width="${COLUMNS:-$(echo "$input" | jq -r '.terminal_width // 80')}"
# The status box is narrower than the terminal (border + padding). Padding out to the
# full width makes the line word-wrap inside the box, and the wrapped tail — the model,
# effort and context — is not displayed. Reserve enough columns that it never wraps.
margin="${CLAUDE_STATUSLINE_MARGIN:-6}"
usable=$(( width - margin ))
[ "$usable" -lt 20 ] && usable=20

# Give up detail on the left before ever losing the model block on the right.
left=""
for candidate in \
  "$(join "$cwd" "$five_full" "$week_full")" \
  "$(join "$cwd" "$five_short" "$week_short")" \
  "$cwd" \
  ""
do
  if [ -z "$candidate" ] || [ $(( ${#candidate} + 1 + ${#model} )) -le "$usable" ]; then
    left="$candidate"
    break
  fi
done

if [ -n "$model" ] && [ -n "$left" ]; then
  pad=$(( usable - ${#left} - ${#model} ))
  [ "$pad" -lt 1 ] && pad=1
  printf '%s%*s%s' "$left" "$pad" "" "$model"
elif [ -n "$model" ]; then
  printf '%s' "${model:0:$usable}"
else
  printf '%s' "${left:0:$usable}"
fi
