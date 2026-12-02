#!/bin/sh
# Claude Code PreToolUse/PostToolUse hook for Edit|Write|MultiEdit|NotebookEdit.
# Tells each Neovim whose claudecode.nvim workspace (~/.claude/ide/*.lock) holds the
# edited file, so agent follow mode (<leader>aF, nvim lua/config/agent_follow.lua)
# snapshots the file before the edit ("pre") and jumps to the change after ("post").
#
# Usage (wired by modify_settings.json.tmpl): nvim-follow.sh pre|post < hook JSON
# Needs jq and nvim. Finds Neovim by its default socket $XDG_RUNTIME_DIR/nvim.<pid>.0,
# so a Neovim started with --listen elsewhere (or macOS) is skipped. Never blocks the
# tool: every failure exits 0, and each Neovim call has a 2s timeout.

phase=$1
file=$(jq -r '.tool_input.file_path // .tool_input.notebook_path // empty' 2>/dev/null)
[ -n "$file" ] || exit 0
command -v nvim >/dev/null 2>&1 || exit 0
run=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
quoted=$(printf '%s' "$file" | sed "s/'/''/g")

for lock in "$HOME"/.claude/ide/*.lock; do
  [ -f "$lock" ] || continue
  jq -e --arg f "$file" \
    '.ideName == "Neovim" and any(.workspaceFolders[]?; . as $w | $f | startswith($w + "/"))' \
    "$lock" >/dev/null 2>&1 || continue
  sock="$run/nvim.$(jq -r .pid "$lock").0"
  [ -S "$sock" ] || continue
  timeout 2 nvim --server "$sock" \
    --remote-expr "v:lua.require'config.agent_follow'.claude_edit('$phase', '$quoted')" \
    >/dev/null 2>&1
done
exit 0
