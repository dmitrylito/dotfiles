-- Neovim half of Ctrl+H/J/K/L navigation under herdr-app (like vim-tmux-navigator).
-- herdr-app sends those keys to its nvim-nav mod, which reads
-- ~/.cache/herdr-nav/<HC_TERMINAL_ID> (line 1: RPC socket, line 2: nvim binary) and calls
-- HerdrNav(dir). It answers "moved" after switching windows here, or "edge" so the
-- mod moves to the neighboring Herdr pane instead.
local M = {}

local dir = vim.fn.expand("~/.cache/herdr-nav")

function _G.HerdrNav(key)
  local win = vim.api.nvim_get_current_win()
  if vim.api.nvim_win_get_config(win).relative ~= "" then
    return "edge"
  end
  local target = vim.fn.win_getid(vim.fn.winnr(key))
  if target == 0 or target == win then
    return "edge"
  end
  vim.api.nvim_set_current_win(target)
  return "moved"
end

function M.setup()
  local id = vim.env.HC_TERMINAL_ID
  if not id or id == "" or vim.v.servername == "" then
    return
  end
  vim.fn.mkdir(dir, "p")
  local file = dir .. "/" .. id
  vim.fn.writefile({ vim.v.servername, vim.v.progpath }, file)
  vim.api.nvim_create_autocmd("VimLeavePre", {
    callback = function()
      local lines = vim.fn.readfile(file)
      if lines[1] == vim.v.servername then
        vim.fn.delete(file)
      end
    end,
  })
end

return M
