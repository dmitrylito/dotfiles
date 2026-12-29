# Local Herdr app setup notes

Read this alongside `AGENTS.md` before changing Herdr's UI, keys, settings, or mods.

## Source of truth (chezmoi)

Managed files under `~/.config/herdr-app/` come from `~/.local/share/chezmoi/home/dot_config/herdr-app/`:
- `keys.json` — global and terminal keybindings (`alt-*` for spaces/tabs/agents/splits, `ctrl-hjkl` for pane navigation, `alt-c` for `claude`, `alt-g` for `agy`, `alt-shift-c` for `nvim-claude`, `alt-shift-n` for `space-new`)
- `programs.json` — `+` menu override (`claude` launches `claude agents`)
- `modify_settings.json.tmpl` — enforces `worktrees.directory` (`~/Projects/worktrees`) and seeds default look/font/layout options without overwriting Settings UI tweaks
- `mods/nvim-claude/` — opens a 75/25 Neovim + Claude split in the focused folder
- `mods/space-new/` — machine picker overlay for creating a space on local or remote `hc` machines
- `AGENTS.local.md` — this file

Edit the chezmoi source and run `chezmoi apply` (preview first with `chezmoi apply --dry-run`) rather than editing deployed targets in place.

## Theme & desktop integration

- On Omarchy (`DLCO-5` and other Omarchy hosts), `themes/omarchy.json` is generated and synced automatically by `omarchy-theme-set-herdr-app`. Do not hand-edit `themes/omarchy.json`.
- Never edit shipped layouts (`main`, `terminals`, `win98`) or shipped mods in place — clone first with `layout.clone` / `mod.clone`.

## Verification

After any mod or layout change:
1. `herdr-app check ~/.config/herdr-app/mods/<name>` (for mods)
2. `herdr-app status` (confirm zero `layout.error` / `keys.error` / `settings.error` / mod errors)
3. `herdr-app shot /tmp/herdr-check.png` and inspect the screenshot
