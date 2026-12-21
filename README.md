# Dmitry's dotfiles

Chezmoi manages one shared configuration across `omarchy`, `server`, and `mac`
profiles. A separate `work` role enables Fleet Chaser tooling without encoding
work ownership in a hostname. The source of truth is this directory; do not edit
managed targets in `$HOME` directly.

Agents working on this source repository should read [.claude/AGENTS.md](.claude/AGENTS.md).

Layout: `.chezmoiroot` makes `home/` the chezmoi source state, so everything under `home/` deploys
(run scripts in `home/.chezmoiscripts/`). The rest is repo tooling: `scripts/`, `tests/`, `secrets/`,
`packages/` with `playbook.yml`, `system/` and `docs/`.

## Set up a new Arch server

Install chezmoi, then run **one command** as your normal login user:

```bash
chezmoi init --apply dmitrylito
```

Choose `server` and whether this machine needs the Fleet Chaser work configuration.
Basic internet connectivity and working sudo access are the starting prerequisites.
You do not need Ansible, Git, a running SSH daemon, or the age key beforehand.
Chezmoi uses its built-in Git implementation when Git is absent.

Each stage offers **Enter** to run, **s** to skip, or **q** to pause setup. The
keys take effect at the stage prompt; they do not interrupt a running installer.
Completed package/tool stages are skipped automatically when resuming.

1. Install Git, Ansible, Python/uv, OpenSSH, Tailscale, rsync, and bootstrap dependencies.
2. Enable `sshd`, Tailscale SSH (`tailscale up --ssh`), and the persistent systemd
   user manager. Open Tailscale's login URL if authentication is needed.
3. Preinstall shared server packages and install mise tools, Neovim, and
   native Codex. These are separate stages you can skip when already set up.
4. Pull the age key **from the new server** using rsync. The source prompt defaults
   to `dmitrylito@DLCO-1`; enter another `user@hostname` or `user@TAILSCALE_IP` if needed.
5. Apply the managed configuration and normal package policy, then optionally
   select Zsh as your login shell and verify the services.

Bootstrap does not run GitHub login, change Git credentials, or set your commit
identity. Existing SSH keys and Git configuration remain yours. Configure GitHub
write access later when convenient if you want automatic package publication;
the public repository can be cloned without signing in.

Skipping a stage assumes its prerequisites are already available. Skipping the
preinstall stage does not disable the normal package policy in the separately
prompted full apply. If you skip the key transfer without an existing key, setup
pauses before encrypted files are applied and preserves completed tool stages.

Log out and back in after selecting Zsh; `cz` is then an alias for `chezmoi`.
Claude/Codex account login remains an application-level first-use action.

### Encryption-key transfer

The bootstrap runs this on the **new server**, using the source you choose:

```bash
rsync --protect-args --perms --chmod=F600 -e ssh -- dmitrylito@DLCO-1:.config/chezmoi/key.txt LOCAL_PRIVATE_INBOX/key.txt
```

It supplies the actual local inbox path, installs the received key privately, and
verifies decryption before applying configuration. You do not need to operate
a second terminal on DLCO-1. An existing local age key skips the transfer.

The source machine must have rsync and Tailscale SSH enabled. For tagged machines,
the tailnet must permit port 22 traffic and have an SSH `accept` rule from the
**new server's tag to DLCO-1's tag**, allowing the requested source login user.
Tagged-source SSH rules cannot use `check` mode. Bootstrap enables Tailscale SSH
on the new server but does not change tailnet policy or the source machine.

A newly generated age key cannot decrypt this repository. Keep the existing
identity outside Git; never paste it into logs or chat. An existing key is not
overwritten. If it cannot decrypt the baseline, setup stops for correction.

### Already-installed software

Bootstrap dependencies use Pacman's `--needed`, and Ansible computes missing
native/AUR packages from the installed package inventory. Mise reuses installed
requested versions without forcing reinstalls. Existing native Codex
binaries and Bob's Neovim installation are retained. Completed bootstrap stages
are skipped on resume.

The server's existing maintenance policy still upgrades outdated OS/AUR packages;
version declarations such as `latest` may also require a newer tool version.
Skipping reinstalls does not freeze package versions.

### Resume and boundaries

If a stage fails, fix its reported error and rerun:

```bash
chezmoi init --apply
```

Completed package/tool stages are recorded under
`~/.local/state/chezmoi/server-bootstrap/` (or `$XDG_STATE_HOME/chezmoi/server-bootstrap/`).
A `prepared` marker means the key was verified and full apply was selected; `complete` is written
only after the full apply reaches its final service checks. Reinitializing a
completed bootstrap skips provisioning. Ordinary status/diff commands and init
dry runs never provision through the bootstrap hook.

The `server` profile shares [OS package declarations](packages/README.md) across
the DLCO fleet (`packages/server/`), with host-specific additions (e.g. ZFS on
DLCO-1, libvirt on DLCO-2) and exclusions (e.g. NVIDIA on DLCO-2/DLCO-3) under
`packages/server/hosts/`. See [docs/homelab-architecture.md](docs/homelab-architecture.md)
for the live 3-node server topology. Bootstrap postpones undeclared-package
pruning and package publication/convergence until the full apply. The full apply
activates those shared policies; this is not a minimal generic Arch profile.
Every server boots Limine into the `linux-lts` UKI. Disk layouts, bootloader
entries, network identity, application data, and hostname-gated production
services are not cloned from DLCO-1. Existing dotfiles should be backed up
before enrolling an established account.

Bootstrap uses the official [chezmoi init](https://www.chezmoi.io/reference/commands/init/)
and [hooks](https://www.chezmoi.io/reference/configuration-file/hooks/) interfaces,
[Tailscale Linux setup](https://tailscale.com/docs/install/linux),
[Tailscale SSH](https://tailscale.com/docs/features/tailscale-ssh),
[mise install](https://mise.jdx.dev/cli/install.html), and the vendor
[Codex](https://learn.chatgpt.com/docs/codex/cli) installer.

## Safe daily use

```bash
chezmoi status
chezmoi diff
chezmoi apply --dry-run -v
chezmoi apply
```

`ce <target>` is the shell alias for `chezmoi edit --apply <target>`.
Chezmoi auto-commits and pushes source changes made through its commands. Plain
editor writes remain dirty until committed deliberately; package reconciliation
does not generate commits. The separate server package publisher does.

## Configuration dimensions

| Profile | Platform layer | Shared layer |
|---|---|---|
| `omarchy` | Hyprland, Omarchy shell, Linux desktop apps | shell, editor, Herdr, Moshi, AI tooling |
| `server` | headless Arch packages and user services | shell, editor, Herdr/Moshi support |
| `mac` | Karabiner, macOS apps | shell, editor, Herdr/Moshi clients |

`work = true` adds the work launchers and the Omarchy work layout. `home/.chezmoiignore`
is the single deployment boundary for both profile and role.

## Package reconciliation

Packages reconcile automatically on a full `chezmoi apply` when the active machine's lists
change. [packages/README.md](packages/README.md) owns the rules: which list does what, what
gets removed, and how the server publisher works.

```bash
scripts/update_package_lists.sh   # review Omarchy package drift (czu runs it)
scripts/reconcile-packages.sh --check
scripts/reconcile-packages.sh     # install declared and remove removed.txt entries
```

## Major subsystems

- `home/.chezmoi.toml.tmpl` and `home/.chezmoiignore`: profile/role selection and target
  routing.
- `home/dot_zshenv.tmpl`, `home/dot_zshrc.tmpl`, `home/dot_aliases.tmpl`: shared environment,
  interactive shell, and role-gated aliases.
- `home/dot_config/mise/config.toml.tmpl`: authoritative runtimes and CLI tools,
  including `agy` on all three profiles; server Codex remains native-owned.
- `home/dot_config/herdr-app/`: the Herdr desktop app's keys and mods. tmux, Tmuxifier,
  sesh, and the terminal `herdr` CLI are intentionally retired.
- `moshi-transcript-repair`, Moshi hook modifiers, and Linux user units: keep the Moshi
  phone app's Claude/Codex chats working. Codex Moshi handlers are removed on the Mac
  profile. Linux bootstraps the vendor binary, agent hooks,
  encrypted pairing token, and systemd user service during `chezmoi apply`;
  macOS service setup remains Homebrew-owned.
- `home/dot_config/nvim/`: LazyVim configuration, Sidekick integration, and the
  Neovim remote clipboard implementation. Shell `ff`/`yf` use the managed
  `clipboard-copy` helper for local Wayland/macOS and terminal OSC 52 copying.
- `home/dot_config/hypr/` and `home/dot_config/omarchy/`: Omarchy-only desktop behavior.
  The Hyprland entrypoint is derived from Omarchy's installed default by a
  `modify_` script; chezmoi owns only the post-default `hypr.chezmoi` module.
- `home/dot_config/private_karabiner/`:
  macOS-only desktop behavior.
- `home/dot_claude/`, `home/dot_codex/`, `home/dot_config/opencode/`: agent settings, hooks,
  rules, and plugins.
- Work launchers and `work-mode`: work-role-only configuration. The Fleet Chaser CLI tools
  and skills live in the private `fc-tools` repo: clone it to `~/.local/share/fc-tools` and
  run its `install.sh` on DLCO-1 and the work machines.

## Validation before applying

Validate all 18 cases (omarchy, debug, server and mac, plus fcoffice, the Apple Silicon
Omarchy laptop and DLCO-1/2/3, each
with work off and on),
then preview only the intended targets on the active machine:

```bash
tests/test-templates.sh
chezmoi apply --dry-run -v ~/.aliases ~/.zshrc
```

The dry run matters because live target drift can be intentional. A global
apply should not be used to erase drift that was not part of the current task.

The validator uses disposable configuration, a generated age identity, and
nonsecret fixtures. It runs modifiers, but never deployment hooks. See
[docs/validation.md](docs/validation.md) for prerequisites, coverage, and the
optional check against installed Omarchy.
