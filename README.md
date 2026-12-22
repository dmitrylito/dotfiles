# Dmitry's dotfiles

Cross-platform dotfiles managed with [chezmoi](https://www.chezmoi.io/) across
`omarchy`, `debug`, `server`, and `mac` profiles, plus an independent `work`
role for Fleet Chaser tooling.

Edit source files here — never edit managed targets in `$HOME` directly.
Agents working on this repo should read [.claude/AGENTS.md](.claude/AGENTS.md).

## Set up a new machine

### Omarchy, macOS, or debug USB

Install `chezmoi` (`sudo pacman -S chezmoi` / `brew install chezmoi`), copy the
existing age key (with Tailscale/SSH access to `DLCO-1`), then init and apply:

```bash
install -d -m 700 ~/.config/chezmoi
rsync --protect-args --perms --chmod=F600 -e ssh -- dmitrylito@DLCO-1:.config/chezmoi/key.txt ~/.config/chezmoi/key.txt
chezmoi init --apply dmitrylito
```

Follow-ups once applied:
- Switch your login shell to Zsh (`chsh -s /usr/bin/zsh`) and open a new shell.
- Add your GitHub SSH key when ready to push source changes.
- On work machines (and `DLCO-1`), clone the private `fc-tools` repo to
  `~/.local/share/fc-tools` and run its `install.sh`.

### Arch server

Install `chezmoi` and run one command as your normal user with `sudo` access:

```bash
chezmoi init --apply dmitrylito
```

Choose `server`. The interactive bootstrap installs prerequisites, configures
SSH/Tailscale, preinstalls packages and tools, pulls the age key from `DLCO-1`,
applies dotfiles, and verifies services. If interrupted, resume with
`chezmoi init --apply`. See [docs/server-bootstrap.md](docs/server-bootstrap.md)
for stage details, tailnet SSH rules, and boundaries.

## Profiles and roles

| Profile | Platform layer | Shared layer |
|---|---|---|
| `omarchy` | Hyprland, Omarchy shell, Linux desktop apps, user services | Zsh, Neovim, mise, Herdr, Moshi, AI tooling |
| `debug` | Minimal Omarchy debug USB (`packages/debug/pacman.txt`, no daemons) | Zsh, Hyprland/Omarchy, Herdr, Neovim, git, Claude/Codex |
| `server` | Headless Arch fleet packages, Limine UKI, server user services | Zsh, Neovim, mise, native Codex, Moshi |
| `mac` | Karabiner, Homebrew casks/formulae, LaunchAgents | Zsh, Neovim, mise, Herdr, Moshi, AI tooling |

- `work = true` adds Fleet Chaser launchers, `work-mode`, and `fc-api.env`.
- `home/.chezmoiignore` is the single deployment boundary for profiles, roles, and hosts.

## Daily use

```bash
chezmoi status                 # pending target drift
chezmoi diff                   # full diff
chezmoi apply --dry-run -v     # preview without changing $HOME
chezmoi apply                  # apply changes (and reconcile packages if lists changed)
```

Shell aliases: `cz` (`chezmoi`), `ce <target>` (`chezmoi edit --apply`), `cza`
(`chezmoi apply`), `czu` (pull, review Omarchy package drift, apply, prune
orphans), `cdz` (`cd ~/.local/share/chezmoi`).

- Chezmoi commands auto-commit and push; plain editor edits stay local until committed.
- Pushes to `master` auto-apply across machines within ~30s via `chezmoi-sync-listener`
  (`--exclude scripts`; servers also trigger package convergence).
- Secrets live encrypted in `home/.secrets.yaml.age` (edit with `secrets-edit`)
  and `secrets/*.age`. Never commit plaintext secrets.

## Validation

Run the 18-case isolated template suite, then preview only the targets you changed:

```bash
tests/test-templates.sh
chezmoi apply --dry-run -v ~/.aliases ~/.zshrc
```

See [docs/validation.md](docs/validation.md) for prerequisites and the
`--installed-omarchy` check.

## Repository layout

`.chezmoiroot` points chezmoi at `home/`, so only `home/` deploys.

- `home/` — managed dotfiles, templates, `modify_` scripts, `.chezmoi.toml.tmpl`, `.chezmoiignore`, and `.chezmoiscripts/`
- `packages/` & `playbook.yml` — OS/Homebrew package lists and Ansible reconciliation ([packages/README.md](packages/README.md))
- `scripts/` — package reconciliation, Omarchy drift review (`update_package_lists.sh`), server bootstrap, Homepage sync
- `secrets/` — whole-file age seeds (Codex baseline, Moshi pairing token, Chrome extension signing key)
- `system/` — root-owned system drop-ins (never-sleep logind config, udev rules)
- `tests/` — template and statusline validation suite
- `docs/` — [homelab-architecture.md](docs/homelab-architecture.md), [server-bootstrap.md](docs/server-bootstrap.md), [validation.md](docs/validation.md), [codex-setup.md](docs/codex-setup.md), [media-host-split.md](docs/media-host-split.md)
