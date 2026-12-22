# Server bootstrap

New Arch servers are set up with one command as your normal login user:

```bash
chezmoi init --apply dmitrylito
```

Choose `server` and whether the machine needs the Fleet Chaser `work` role.
Basic internet connectivity and working `sudo` access are the only starting
prerequisites — Ansible, Git, `sshd`, and the age key are not required
beforehand (chezmoi uses its built-in Git implementation when Git is absent).

## Stages

Each stage prompts **Enter** to run, **s** to skip, or **q** to pause setup.
Keys take effect at the prompt and do not interrupt a running installer.
Completed package and tool stages are skipped automatically on resume.

1. Install Git, Ansible, Python/uv, OpenSSH, Tailscale, rsync, and bootstrap dependencies.
2. Enable `sshd`, Tailscale SSH (`tailscale up --ssh`), and the persistent systemd user manager.
3. Preinstall shared server packages and install mise tools, Neovim (Bob), and native Codex.
4. Pull the age key from another machine (defaults to `dmitrylito@DLCO-1`).
5. Apply the managed configuration and normal package policy, optionally set Zsh as the login shell, and verify services.

Bootstrap does not run GitHub login, alter Git credentials, or set commit identity.
Configure GitHub write access later if you want automatic package publication;
the public repository clones without signing in.

Skipping a stage assumes its prerequisites are already present. Skipping preinstall
does not disable the normal package policy during the full apply. Skipping key
transfer without an existing local key pauses setup before encrypted files are
applied while preserving completed tool stages.

## Encryption-key transfer

Bootstrap pulls the key **from the new server** into a private inbox, installs it
at `~/.config/chezmoi/key.txt` (`0600`), and verifies decryption before applying:

```bash
rsync --protect-args --perms --chmod=F600 -e ssh -- dmitrylito@DLCO-1:.config/chezmoi/key.txt <private-inbox>/key.txt
```

- The source host needs `rsync` and Tailscale SSH enabled.
- For tagged machines, the tailnet must permit port 22 and have an SSH `accept`
  rule (not `check` mode) from the new server's tag to `DLCO-1`'s tag for the
  requested login user.
- An existing local key skips transfer and is never overwritten; if it cannot
  decrypt the repository, setup stops. A newly generated key cannot decrypt
  existing secrets.

## Already-installed software

- Bootstrap dependencies use `pacman --needed`; Ansible computes missing native/AUR packages from installed inventory.
- `mise` reuses installed requested versions; existing native Codex and Bob Neovim installs are retained.
- Normal server maintenance still upgrades outdated OS/AUR packages and `latest` tool declarations.

## Resume and boundaries

Fix any failed stage and rerun:

```bash
chezmoi init --apply
```

Stage markers live under `~/.local/state/chezmoi/server-bootstrap/` (or
`$XDG_STATE_HOME/chezmoi/server-bootstrap/`):

- `prepared`: age key verified and full apply selected.
- `complete`: written only after full apply passes final service checks. Reinitializing a completed host skips provisioning.
- Ordinary `status`/`diff` commands and `--dry-run` inits never run bootstrap provisioning.

The `server` profile shares [OS package declarations](../packages/README.md) across
the DLCO fleet (`packages/server/`), with host overrides under `packages/server/hosts/`.
See [homelab-architecture.md](homelab-architecture.md) for the live 3-node topology.
Full apply activates undeclared-package pruning, automatic package capture/convergence,
and Limine + `linux-lts` UKI boot sync. Disk layouts, network identity, application
data, and hostname-gated production services are not cloned from `DLCO-1`. Back up
existing dotfiles before enrolling an established account.
