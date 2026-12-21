{{ if eq (.profile | lower) "mac" -}}
# Host {{ .chezmoi.hostname }} (macOS) — runtimes, packages
{{- else -}}
# Host {{ .chezmoi.hostname }} (Arch {{ if eq (.profile | lower) "omarchy" }}desktop{{ else }}server{{ end }}) — runtimes, packages, sudo
{{- end }}

- Runtimes via mise (`mise use -g <tool>`): node, python, uv, on-demand pnpm/bun.
  Neovim via bob. NEVER install node tooling or editors via {{ if eq (.profile | lower) "mac" }}homebrew — homebrew's{{ else }}pacman — pacman's{{ end }}
  node/npm/pnpm/bun/neovim/vim were deliberately removed. (claude-code is a native
  install, not the {{ if eq (.profile | lower) "mac" }}homebrew{{ else }}pacman{{ end }} package.)
{{ if eq (.profile | lower) "mac" -}}
- Packages are tracked under `packages/mac/`; reconciliation is an explicit reviewed command.
{{- else -}}
{{- if eq (.profile | lower) "server" -}}
- Packages are declared in `~/.local/share/chezmoi/packages/server/` (shared
  lists plus per-host `hosts/<HOST>/{added,excluded}-pacman.txt`). Pushing list
  changes triggers `chezmoi-server-package-converge.service` to install missing
  entries and prune undeclared explicit leaves; manual pacman/yay installs
  trigger debounced capture. See `packages/README.md` before changing lists, and
  run `scripts/reconcile-packages.sh --check` for manual audits.
{{- else -}}
- Omarchy package lists in `~/.local/share/chezmoi/packages/omarchy/` are hand-edited.
  `czu` runs `scripts/update_package_lists.sh` (interactive, needs a TTY) to record drift;
  run `scripts/reconcile-packages.sh --check` before a manual reconciliation.
{{- end }}
{{- end }}
