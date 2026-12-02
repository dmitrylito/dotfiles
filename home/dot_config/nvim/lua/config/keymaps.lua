vim.keymap.set("i", "jj", "<ESC>", { silent = true })
-- Delete without yanking
vim.keymap.set({ "n", "v" }, "<leader>d", '"_d')
-- Terminal Mode Escape (double-tap Esc)
vim.keymap.set("t", "<Esc><Esc>", [[<C-\><C-n>]], { silent = true })

local agent_follow = require("config.agent_follow")
agent_follow.toggle():map("<leader>aF")
agent_follow.enable()
