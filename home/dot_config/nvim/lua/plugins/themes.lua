-- Fallback for hosts without Omarchy. On Omarchy, lua/plugins/theme.lua (a symlink
-- to the current Omarchy theme) sets the colorscheme. It sorts before this file, so
-- this one must not set a colorscheme when it exists.
local omarchy_theme = vim.uv.fs_stat(vim.fn.stdpath("config") .. "/lua/plugins/theme.lua")

return {
  {
    "folke/tokyonight.nvim",
    opts = {
      style = "night",
      transparent = true,
      styles = {
        sidebars = "transparent",
        floats = "transparent",
        functions = {},
      },
      on_colors = function(colors)
        colors.hint = colors.orange
        colors.error = "#ff0000"
      end,
    },
  },
  {
    "LazyVim/LazyVim",
    opts = omarchy_theme and {} or { colorscheme = "catppuccin" },
  },
  {
    "catppuccin/nvim",
    name = "catppuccin",
    priority = 1000,
    opts = {
      flavour = "mocha",
      transparent_background = true,
      float = {
        transparent = true,
        solid = true,
      },
      auto_integrations = true,
      on_colors = function(colors)
        colors.hint = colors.orange
        colors.error = "#ff0000"
      end,
    },
  },
}
