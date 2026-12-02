-- Claude runs in a herdr pane next to Neovim instead of a Neovim split, so herdr's
-- Ctrl+H/J/K/L move between them. claudecode.nvim still runs its WebSocket server
-- (hence VeryLazy, not on-key): `claude --ide` connects to the Neovim whose folder
-- matches, so proposed edits open as diffs here and <leader>ab / <leader>as send
-- context. A Claude already running in this folder connects with /ide.
local function claude_in_herdr(extra)
  return function()
    local argv = vim.list_extend({ "claude", "--ide" }, extra or {})
    local spec = vim.json.encode({ place = "right", folder = vim.fn.getcwd(), argv = argv })
    vim.system({ "herdr-app", "do", "terminal.open", spec }, { text = true }, function(r)
      if r.code ~= 0 then
        local msg = vim.trim(r.stderr ~= "" and r.stderr or r.stdout)
        vim.schedule(function()
          vim.notify("herdr-app could not open Claude: " .. msg .. "\nRun `claude --ide` in another pane.", vim.log.levels.WARN)
        end)
      end
    end)
  end
end

return {
  {
    "coder/claudecode.nvim",
    event = "VeryLazy",
    -- moshi-hook HTTP-probes new loopback listeners, which claudecode logs as rejected
    -- clients ("Missing or invalid Upgrade header"). Its scan-ports setting skips this range.
    opts = { terminal = { provider = "none" }, port_range = { min = 47100, max = 47199 } },
    keys = {
      { "<leader>ac", claude_in_herdr(), desc = "Claude (herdr pane)" },
      { "<leader>ar", claude_in_herdr({ "--resume" }), desc = "Resume Claude (herdr pane)" },
      { "<leader>aC", claude_in_herdr({ "--continue" }), desc = "Continue Claude (herdr pane)" },
      { "<leader>af", false },
    },
  },
}
