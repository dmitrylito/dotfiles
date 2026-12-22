---
name: dlco-fleet
description: Operational runbook for Dmitry's 3-node Arch homelab fleet (DLCO-1, DLCO-2, DLCO-3). Read BEFORE deploying stacks, inspecting containers or logs, working with Komodo, Docker Swarm (dlco-swarm), Patroni HA Postgres (cer-pg), Caddy/cloudflared/Keepalived edge ingress, Ansible host config, Arch packages, rolling reboots, DLCO-2 libvirt/VFIO VM (vspc), or fleet health checks.
---

# DLCO Fleet Operations (`DLCO-1`, `DLCO-2`, `DLCO-3`)

All three hosts run Arch Linux (`server` chezmoi profile, `linux-lts` UKI via Limine), Docker + 3-manager Swarm (`dlco-swarm`), Komodo Periphery (`--user` systemd), and active-active Caddy + `cloudflared` + Keepalived edge ingress (LAN VIP `192.168.0.3`).

| Host | LAN / Tailscale | Primary Role |
|---|---|---|
| **DLCO-1** | `192.168.0.11` / `100.82.212.87` | Dev, AI/LLM (`llm-server`, `whisperx`), FleetChaser, heavy media (`plex`, `*arr`, `downloads`, `minecraft`), ZFS (`fcdb`, `data`, `scratch`), operator workstation |
| **DLCO-2** | `192.168.0.12` / `100.64.171.25` | GPU VFIO hypervisor (`vspc` VM: RTX 3080/3060, I225-V, Realtek NVMe), secondary AdGuard Home (`adguard-dlco2`), Caddy/Patroni/Swarm node |
| **DLCO-3** | `192.168.0.13` (VIP `.3`, Omada `.2`) / `100.88.14.3` | Always-on prod: Komodo Core (`:9120`), Omada Controller, primary AdGuard Home, Home Assistant + Matter, Uptime Kuma, light media, `cer-prod` Swarm stack |

## 4-Plane Routing Table

**Never hot-edit managed configs over SSH.** Route every change through its owning plane:

| Plane | Scope | Source of Truth & Workflow |
|---|---|---|
| **1. Containers & Edge** | Docker Compose stacks, Caddy (`Caddyfile`), Patroni/etcd/HAProxy (`cer-pg`), Docker Swarm (`cer-prod`) | `~/Projects/dlco-infra` — develop on `main`, validate (`fleet validate` / `just`), merge/push to `prod` → triggers Komodo `deploy-dlco-infra` webhook |
| **2. Dotfiles, Units & Packages** | User dotfiles, `--user` systemd units, `packages/server/*`, encrypted host `.env` secrets (`.secrets.yaml.age`) | `~/.local/share/chezmoi` (`master`) — edit source, run `tests/test-templates.sh`, push to `master` → `chezmoi-sync-listener` applies (~30s) & `chezmoi-server-package-converge` converges packages |
| **3. Host OS & System Config** | `/etc`, `firewalld`, system systemd units, kernel/boot config, rolling reboots | `~/Projects/dlco-infra/ansible/` — push Ansible from `DLCO-1`; always preview with `--check --diff` first |
| **4. Live Telemetry & Break-Glass** | Health checks, live logs, container inspection, `vspc` VM control, emergency triage | `fleet` CLI, `docker --context dlco-2\|dlco-3`, Komodo API/UI (`https://komodo.init.dlco.us`), `ssh dlco-2 virsh -r …`, direct SSH |

## Primary CLI Commands

Run from `DLCO-1`:

- **Fleet CLI (`fleet`):**
  - `fleet` / `fleet tui` — interactive TUI cockpit for `DLCO-1/2/3`
  - `fleet auth [status|lock]` — ensure (or inspect/lock) 15-minute cross-node `sudo` auth via `dlco-askpass` + `ssh-agent`
  - `fleet status [--json]` — fleet-wide host, container, Swarm, Patroni, edge, and VM summary
  - `fleet validate` — validate `dlco-infra` Compose files, `Caddyfile`, and repo checks before deploying
  - `fleet deploy` — trigger/promote validated `dlco-infra` deployment through Komodo
  - `fleet sync` — check or trigger chezmoi/fleet state convergence across nodes
  - `fleet logs` — inspect service/container logs across fleet hosts
  - `fleet vm` — inspect or control `vspc` on `DLCO-2`
  - `fleet run` — execute bounded read-only diagnostics or ad-hoc commands across nodes
  - `fleet update [--host ...] [--reboot] [--include-local]` — parallel Arch/AUR/mise/chezmoi updates via `fleet auth`
  - `fleet reboot [--host ...] [--include-local] [--force]` — safe staggered rolling kernel reboot (`dlco-2 → dlco-3 → dlco-1`) with Patroni quorum checks
- **Remote Docker contexts (read/inspect/triage without SSH boilerplate):**
  - `docker --context dlco-2 ps` / `docker --context dlco-3 ps`
  - `docker --context dlco-3 service ls` (Swarm services on `dlco-swarm`)
- **Infra repo tasks (`~/Projects/dlco-infra`):**
  - `just` — list and run repo validation, linting, and deployment recipes
- **Ansible host ops (`~/Projects/dlco-infra/ansible`):**
  - `ansible-playbook … --check --diff` first, then apply without `--check`
- **DLCO-2 VM (`vspc`) read-only check:**
  - `ssh dlco-2 virsh -r list --all` / `ssh dlco-2 virsh -r dominfo vspc`

## Hard Safety Invariants

1. **Never manage Komodo Core inside Komodo.** `DLCO-3`'s `/data/docker-appdata/komodo/` (Komodo Core `:9120`, FerretDB, Postgres DocumentDB) stays standalone outside Komodo so a broken deploy cannot lock out the control plane.
2. **Never deploy Caddy simultaneously across all 3 nodes.** Always run `caddy validate` first and stagger rollouts `DLCO-2 → DLCO-1 → DLCO-3` (as enforced by `deploy-dlco-infra`) so Cloudflare Tunnel (`*.dlco.us`) and Keepalived VIP (`192.168.0.3`) stay up.
3. **Check Patroni leader & quorum before touching `cer-pg` or rebooting any node.** Inspect Patroni REST API (`:8008`, e.g. `curl -s http://192.168.0.1{1,2,3}:8008/cluster`) and ensure 3-node etcd quorum will hold (`≥2/3` up). Never reboot or restart `cer-pg` on two nodes at once; switchover cleanly before rebooting the leader.
4. **Use `fleet auth` for cross-node `sudo` (15-minute timed window).** Before running mutating `sudo` on `DLCO-1`, `ssh dlco-2/3 sudo …`, or `ansible-playbook -b`, run `fleet auth`. It succeeds silently if the 15-minute `dlco-sudo` key is already loaded in `DLCO-1`'s shared `ssh-agent.socket`, or pops one password prompt via `dlco-askpass` (native Wayland `zenity` on Omarchy, `osascript` on macOS, or `cc-askpass` in Claude Code) that authenticates all 3 nodes via `pam_ssh_agent_auth` for 15 minutes. Read-only diagnostics (`journalctl` via `systemd-journal` group, `virsh` on `DLCO-2` via `libvirt` group, and `sudo` for `firewall-cmd --state|--list-all*|--get-active-zones`, `ss -tulpn/-tulpen`, `smartctl -H/-a`, `btrfs filesystem usage /`, `btrfs scrub status /`, `paccache -rk2`) need no prompt. Never add blanket `NOPASSWD` sudoers rules.
5. **Protect `DLCO-1` precious storage and live caches:**
   - Never delete or prune `fleetchaser_db_volume` (nor `~/Projects/tmp/docker/fleetchaser_db_volume`), `/fcdb/pg` (ZFS `fcdb` for `platform-db`), `ops-db`, or `caddy_caddy_data`. Never run `docker system prune --volumes` or `docker image prune -af`.
   - Never wipe `~/.cache/*` wholesale — `~/.cache/llama.cpp/manual/` (~76G live GGUFs) and `~/.cache/huggingface/` (~11G ASR/ONNX models) are live model weights.
   - Treat `/data` (22T ZFS stripe, **no redundancy**, `ashift=9`) as fragile — never run destructive ZFS operations against `/data/media` or `/data/backups`.

## Canonical Docs

- Fleet architecture, IPs, VLAN/DNS, service placement, and package exclusions: `~/.local/share/chezmoi/docs/homelab-architecture.md`
- `DLCO-1` ZFS layout, nightly `import-db`, precious vs. disposable paths, safe cleanup: `~/SERVER.md`
- `dlco-infra` Compose, branch (`main` → `prod`), and secret conventions: `~/Projects/dlco-infra/AGENTS.md`
