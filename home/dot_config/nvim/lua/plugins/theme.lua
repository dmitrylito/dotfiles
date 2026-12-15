return {
  {
    "omacom/aether.nvim",
    branch = "v3",
    name = "aether",
    priority = 1000,
    opts = {
      colors = {
        bg = "#010101",
        dark_bg = "#010101",
        darker_bg = "#010101",
        lighter_bg = "#010101",

        fg = "#cdd6f4",
        dark_fg = "#585b70",
        light_fg = "#cdd6f4",
        bright_fg = "#a6adc8",
        muted = "#585b70",

        red = "#f38ba8",
        yellow = "#f9e2af",
        orange = "#f9e2af",
        green = "#a6e3a1",
        cyan = "#94e2d5",
        blue = "#89b4fa",
        magenta = "#f5c2e7",
        brown = "#7d7158",

        bright_red = "#f38ba8",
        bright_yellow = "#f9e2af",
        bright_green = "#a6e3a1",
        bright_cyan = "#94e2d5",
        bright_blue = "#89b4fa",
        bright_magenta = "#f5c2e7",

        accent = "#89b4fa",
        cursor = "#a6adc8",
        foreground = "#cdd6f4",
        background = "#010101",
        selection = "#f5e0dc",
        selection_foreground = "#a6adc8",
        selection_background = "#f5e0dc",
      },
    },
  },
  {
    "LazyVim/LazyVim",
    opts = {
      colorscheme = "aether",
    },
  },
}
