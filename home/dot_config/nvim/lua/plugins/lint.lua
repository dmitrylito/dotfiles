-- Route mypy through fc-dmypy: the mypy daemon with the django-stubs plugin, so
-- Django's dynamic ORM resolves (pyright cannot). The wrapper loads docker/envs
-- for django.setup() and filters output to the current file; output format flags
-- live in ~/.config/fleetchaser-mypy.ini, so no CLI args are passed.
-- fc-dmypy only deploys to work machines; elsewhere Python gets no mypy linter.
-- Registered under its own name: overriding `mypy` through LazyVim's deep merge
-- would keep mypy's default args.
return {
  {
    "mfussenegger/nvim-lint",
    opts = function(_, opts)
      local fc_dmypy = vim.fn.expand("~/.local/bin/fc-dmypy")
      if vim.fn.executable(fc_dmypy) == 1 then
        opts.linters.fc_dmypy = vim.tbl_extend("force", require("lint.linters.mypy"), { cmd = fc_dmypy, args = {} })
        opts.linters_by_ft.python = { "fc_dmypy" }
      end
    end,
  },
}
