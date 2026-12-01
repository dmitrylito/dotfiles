require("config.remote_clipboard").setup()
require("config.herdr_nav").setup()

-- LazyVim leaves this empty over SSH; remote_clipboard routes it through OSC 52.
vim.opt.clipboard = "unnamedplus"
vim.opt.mousescroll = "ver:1,hor:1"
vim.opt.guicursor = "n-v-c-t-sm:block,i-ci-ve:ver25,r-cr-o:hor20"
vim.opt.colorcolumn = "100"
vim.opt.swapfile = false
vim.opt.autoread = true

vim.g.ai_cmp = false

vim.g.root_spec = { { ".git", "lua", "package.json" }, "cwd" }
