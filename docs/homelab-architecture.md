# DLCO Homelab Architecture

Canonical fleet overview for the three headless Arch servers (`DLCO-1`, `DLCO-2`,
`DLCO-3`). Last verified 2026-12-22 after enabling 3-manager Docker Swarm
(`dlco-swarm`) and migrating `cer-prod` to 3-node HA Postgres (Patroni + etcd +
HAProxy) + Swarm managed by Komodo GitOps (`dmitrylito/dlco-infra`).

Deeper component docs:
- Media split & cross-host mounts: `docs/media-host-split.md`
- Package ownership & convergence: `packages/README.md`
- GitOps Compose stacks: `~/Projects/dlco-infra/README.md` (`dmitrylito/dlco-infra`)
- DLCO-1 host-local DB refresh & cleanup runbook: `~/SERVER.md` (on DLCO-1 only)

## Fleet summary

All three nodes run Arch Linux (`server` chezmoi profile), boot the `linux-lts`
UKI through Limine (`scripts/server-limine.sh`), use wired Ethernet with Wi-Fi
radios disabled, run Docker-only containers (3-manager Docker Swarm `dlco-swarm`
plus standalone Compose stacks) with Komodo Periphery (`--user` systemd), and
run identical Caddy + `cloudflared` + Keepalived edge stacks.

| Host | LAN IP | Tailscale IP | Role | Hardware | Storage |
|---|---|---|---|---|---|
| **DLCO-1** | `192.168.0.11` (`lan0`) | `100.82.212.87` | Dev, AI/LLM, FleetChaser, heavy media & ZFS | Core Ultra 7 270K Plus (24c), 62 GiB RAM, RTX 5080 (16G) + RTX 5060 Ti (16G) + Intel iGPU | 913G NVMe (`/`), 233G NVMe ZFS `fcdb` (`/fcdb/pg`), 22T ZFS stripe `data` (`/data`, **no redundancy**, `ashift=9`), 900G ZFS `scratch` (`/scratch`) |
| **DLCO-2** | `192.168.0.12` (`enp7s0`) | `100.64.171.25` | GPU VFIO hypervisor + edge backup | Core i7-11700K (16t), 46 GiB RAM, RTX 3080 + RTX 3060 (both VFIO-passed to `vspc`) | 465G NVMe (`/`), plus VFIO-passed Realtek NVMe & Intel I225-V NIC |
| **DLCO-3** | `192.168.0.13` (`eno1`), VIP `192.168.0.3`, `omada0` `192.168.0.2` | `100.88.14.3` | Always-on prod, Komodo control plane, home infra, network control plane & light media | Ryzen 7 6800U (16t), 30 GiB RAM, Radeon 680M | 931G NVMe Btrfs (`/`), 465G ext4 SSD (`/data`) |

**Retired:** `DLCO-4` (`192.168.0.14`) retired 2026-12-21; Podman/Quadlets retired
across all nodes 2026-12-21.

## Network, DNS & ingress

- **VLANs (Omada Router `192.168.0.1`):**
  - `Default` (`192.168.0.1/24`, VLAN 1): primary LAN. DHCP hands out IPv4 DNS
    `192.168.0.13` (DLCO-3 AdGuard Home) and `192.168.0.12` (DLCO-2 secondary
    AdGuard Home), plus IPv6 RDNSS `2603:6081:6500:d817:7a55:36ff:fe00:7e00`
    (DLCO-3 EUI-64 on `eno1`) and `2603:6081:6500:d817:ac4:dee8:4a5:6ac5`
    (DLCO-2 on `enp7s0`).
  - `Vlad VM` (`192.168.2.1/24`, VLAN 2): isolated subnet (`dhcpns: auto`).
- **Public ingress (`*.dlco.us`):** Cloudflare Tunnel `dlco` with active-active
  `cloudflared` + Caddy replicas on DLCO-1, DLCO-2, and DLCO-3 (`shared/caddy/Caddyfile`
  in `dmitrylito/dlco-infra`). No router port forwards are needed for HTTP/HTTPS.
- **LAN VIP (`192.168.0.3`):** Keepalived VRRP across DLCO-3 (priority 150,
  primary), DLCO-1 (priority 100), and DLCO-2 (priority 50).
- **Private admin names (`*.init.dlco.us`):** served by Caddy over Tailscale
  (`komodo`, `adguard`, `adguard2`, `omada`, `kuma`/`uptime`, `torrent`).
- **Komodo GitHub webhook (`komodo-hook.dlco.us`):** public Caddy route forwarding
  only `/listener/*` to `192.168.0.13:9120` (all other paths return `404`),
  verified by `KOMODO_WEBHOOK_SECRET`.

## GitOps & container management (Komodo)

- **Control plane:** Komodo Core `v2.4.0` + FerretDB `2.7.0` + Postgres DocumentDB
  in `/data/docker-appdata/komodo/` on `DLCO-3` (`:9120`, UI at `https://komodo.init.dlco.us`).
  Managed outside Komodo so bad deploys cannot lock out the control plane.
- **Agents:** Native bare-metal Komodo Periphery `v2.4.0` (`periphery.service`
  `--user` systemd unit under `dmitrylito`, `zsh` default shell) on `DLCO-1`,
  `DLCO-2`, and `DLCO-3`, connecting outbound to Core with pinned Ed25519 +
  post-quantum keys.
- **Deploy workflow:** Infrastructure Compose stacks live in private repo
  `dmitrylito/dlco-infra` (`hosts/dlco-{1,2,3}/<stack>/compose.yaml`,
  `shared/caddy/`, `shared/cer-pg/`, `shared/cer-prod/`). Pushing to `prod`
  fires a single GitHub webhook into the `deploy-dlco-infra` Procedure:
  1. `BatchDeployStackIfChanged` for all `dlco-infra`-tagged stacks
  2. Sequential validated Caddy rollout (`caddy-dlco2` → `caddy-dlco1` → `caddy-dlco3`)
  3. Sequential HA Postgres rollout (`cer-pg-dlco2` → `cer-pg-dlco1` → `cer-pg-dlco3`)
- **Docker Swarm (`dlco-swarm`):** 3-manager Swarm across `DLCO-3`, `DLCO-1`,
  and `DLCO-2` registered as a Komodo Swarm resource. Currently hosts `cer-prod`
  using `host` networking (avoids VXLAN kernel-module breakage after Arch
  `linux-lts` upgrades prior to reboot).
- **Secrets:** Komodo encrypted Variables (`[[...]]`) for Komodo-managed stacks;
  host `.env` files stay in chezmoi's `.secrets.yaml.age`, rendered to
  `~/.config/secrets/*.env`.

### Fleet control portal (`DLCO-1`)

`DLCO-1` acts as the single operator workstation for managing the 3-node fleet:

- **`fleet` CLI (`~/.local/bin/fleet`):** unified interface for fleet status,
  pre-deploy validation, Komodo deploys, chezmoi sync, cross-host logs, `vspc`
  VM control, bounded diagnostics, and coordinated Arch updates.
- **Docker contexts (`dlco-2`, `dlco-3`):** SSH-backed remote contexts for
  inspecting containers and `dlco-swarm` services directly from `DLCO-1`.
- **Komodo API:** authenticated via `~/.config/secrets/komodo.env` (rendered
  from `.secrets.yaml.age` on `DLCO-1` only).
- **Push-mode Ansible:** host OS, `/etc`, `firewalld`, and rolling reboot
  playbooks live in `~/Projects/dlco-infra/ansible/` and run from `DLCO-1`
  (preview with `--check --diff` first).
- **`dlco-fleet` skill:** `~/.agents/skills/dlco-fleet/SKILL.md` (linked into
  Claude and Codex skill dirs and loaded by Antigravity via `skills.json` on
  `DLCO-1`) captures the 4-plane routing table and fleet safety invariants.

## Service placement

### DLCO-1 (`192.168.0.11`)

- **Komodo-managed stacks (`dlco-infra`):**
  - `caddy-dlco1`: Caddy + `cloudflared` + `keepalived` (VIP priority 100).
  - `garage-dlco1`: Garage S3 node (`:3900` S3, `192.168.0.11:3901` RPC; 3 copies, `dlco-infra/shared/garage/README.md`).
  - `cer-pg-dlco1`: 3-node HA Postgres 16 (`etcd` v3.5.17 `:2379/:2380` + Patroni 5.0.0 `:5434/:8008` + local HAProxy `127.0.0.1:5435`).
  - `plex` (`:32400`, Intel iGPU Quick Sync via `/dev/dri`, `/dev/shm` transcode).
  - `sonarr` (`:8989`), `radarr` (`:7878`).
  - `downloads`: `gluetun` (ProtonVPN New York WireGuard + dynamic port forward sync)
    + `qbittorrent` (`:8181`, `network_mode: service:gluetun`).
  - `minecraft`: `minecraft-vanilla` (`:25565`, Fabric 26.4.1, Omada port-forward).
- **App / dev Docker Compose stacks (in their own repos):**
  - `fleetchaser` (`~/Projects/backend/docker/`): backend (`:8000`), `fleetchaser-db-1`
    (live volume `fleetchaser_db_volume`, ~165G on `/`), redis, redis-stack, NSQ,
    Meilisearch, Bigtable emulator, liveevents (`:8080`), chat (`:8083`), tusd, workers.
  - `ops-center` (`~/Projects/ops-center/docker/`), `llm-server` (`~/Projects/llm-server/`),
    `whisperx-server` (`~/Projects/whisperx-server/`), `platform-db-server`
    (`~/Projects/platform-db-server/`): `ops-backend` (`:8050`), `ops-mcp` (`:8052`),
    workers/beat, `ops-db` (pgvector), `platform-db` (bind-mounts `/fcdb/pg`),
    `whisperx-server` (`:11438`, GPU), `llm-server` (`:11435`, Qwen4-35B-A3B across
    RTX 5080 + RTX 5060 Ti), `llm-reranker` (`:11436`), `llm-embedder` (`:11437`, CPU).
  - `cer-staging` (`~/Projects/cer-backend/docker/`): `:18001` + postgres.
- **Host services:** `periphery.service`, `minecraft-save.timer` (Docker RCON save),
  `kuma-heartbeat.timer`, Claude Code Remote Control (`claude-rc`), Samba,
  nightly `import-db` cron.

### DLCO-2 (`192.168.0.12`)

- **KVM/libvirt:** `vspc` VM (12 vCPU, 32 GiB RAM, OVMF Secure Boot) with VFIO
  passthrough of RTX 3080 (`01:00`), RTX 3060 (`02:00`), Intel I225-V NIC
  (`06:00`), and Realtek NVMe (`09:00`).
- **Komodo-managed stacks (`dlco-infra`):**
  - `caddy-dlco2`: Caddy + `cloudflared` + `keepalived` (VIP priority 50).
  - `garage-dlco2`: Garage S3 node (`:3900` S3, `192.168.0.12:3901` RPC; 3 copies, `dlco-infra/shared/garage/README.md`).
  - `cer-pg-dlco2`: 3-node HA Postgres 16 (`etcd` + Patroni + local HAProxy `127.0.0.1:5435`).
  - `adguard-dlco2`: secondary **AdGuard Home** (`192.168.0.12:53`, `[::]:53`,
    Web UI `:3008`; firewalld `dns` + `3008/tcp`) + `adguardhome-sync` (syncs
    from `DLCO-3` `192.168.0.13:3008` every 15 min using `~/.config/secrets/adguard.env`).
- **Host services:** `periphery.service`, `kuma-heartbeat.timer` (monitors `vspc`).

### DLCO-3 (`192.168.0.13`)

- **Control plane (standalone Docker Compose, outside Komodo):**
  - `komodo` (`/data/docker-appdata/komodo/`): Komodo Core (`:9120`), FerretDB, Postgres DocumentDB.
- **Komodo-managed stacks (`dlco-infra`, appdata under `/data/docker-appdata/`):**
  - `caddy-dlco3`: Caddy + `cloudflared` + `keepalived` (VIP priority 150).
  - `garage-dlco3`: Garage S3 node (`:3900` S3, `192.168.0.13:3901` RPC; 3 copies, `dlco-infra/shared/garage/README.md`).
  - `cer-pg-dlco3`: 3-node HA Postgres 16 (`etcd` + Patroni + local HAProxy `127.0.0.1:5435`).
  - `omada-controller` (`mbentley/omada-controller:6`, `network_mode: host`):
    reaches LAN as `192.168.0.2` via NetworkManager `macvlan` `omada0@eno1`
    (`PORTAL_HTTP_PORT=8089`, `WEB_CONFIG_OVERRIDE=true`; firewalld ports
    `8043/tcp`, `8088/tcp`, `8089/tcp`, `8843/tcp`, `27001/udp`, `29810/udp`,
    `29811-29817/tcp`).
  - `adguard-dlco3`: primary **AdGuard Home** (`192.168.0.13:53`, `[::]:53`,
    Web UI `:3008`, leaving `127.0.0.53:53` free for `systemd-resolved`).
  - `uptime-kuma` (`:3001`): receives push heartbeats from DLCO-1 and DLCO-2.
  - `homeassistant` (`:8123`, `network_mode: host`, `NET_ADMIN`/`NET_RAW`, `/run/dbus`).
  - `matter-server` (`:5580`, `network_mode: host`, persistent `/data/docker-appdata/matter-server:/data`).
  - `homepage` (`:3000`), `seerr` (`:5055`), `prowlarr` (`:9696`), `flaresolverr` (`:8191`),
    `audiobookshelf` (`:13378`), `calibre-web` (`:8084` → `:8083`), `shelfmark` (`:8085`,
    with host `media-downloads.service` read-only SSHFS mount of DLCO-1 `/scratch/downloads`).
  - `garage-backup`: `rclone copy` of the Garage buckets to the Backend Shared Drive every 15 min.
- **Production apps:**
  - `cer-prod` (**Komodo Swarm stack** on `dlco-swarm`, `shared/cer-prod/compose.yaml` in `dlco-infra`):
    `cer-prod_backend` (`mode: global`, 3/3 across `DLCO-1/2/3` on `:18000`, active-health-checked by Caddy) +
    `cer-prod_worker` (`replicas: 1` `qcluster`, self-healing across nodes), backed by `cer-pg` Patroni HA via each host's `127.0.0.1:5435` HAProxy.
    Nightly Google Drive DB dump runs via `cer-production-dump.timer` on `DLCO-3` against the live Patroni leader.
  - `cdl-webapp` (`~/Projects/cdl-webapp/`): `:18200`.
  - `vsl-supabase` (`~/vsl-supabase/`): `:18100`.
- **Host services:** `periphery.service`, `media-downloads.service` (SSHFS).

## Configuration & package management

- **Dotfiles & units:** chezmoi `master` branch; `chezmoi-sync-listener` applies
  pushes across all nodes within ~30s.
- **Packages:** `packages/server/{pacman,aur}.txt` + per-host
  `packages/server/hosts/<HOST>/{added,excluded}-pacman.txt`. Pushes that change
  those lists trigger root-owned `chezmoi-server-package-converge.service`,
  which runs `playbook.yml` and prunes undeclared explicit leaves.
- **Deliberate server exclusions:**
  - Dropped from shared server set: `cockpit` + all `cockpit-*` plugins, `pcp`,
    `udisks2-lvm2` (replaced by `fleet` CLI/TUI + Komodo; no LVM2 on any node),
    `ansible` collections mega-package (replaced by `ansible-core`), `podman-compose`,
    `cockpit-podman` (Podman retired), `bluez`, `bluez-utils`, `cups`, `cups-filters`,
    mainline `linux`/`linux-headers` (all servers boot `linux-lts`), `noto-fonts`.
  - Scoped to DLCO-1 only (`hosts/DLCO-1/added-{pacman,aur}.txt`): `zfs-linux-lts`,
    `zfs-utils`, `samba`, `gdal`, `geos`, `imagemagick`, `libvips`, `chromium`,
    `linux-lts-headers`, `mise`, `python-uv`, `cronie`, `carapace-bin`, plus dev/AI/NVIDIA packages.
  - Scoped to DLCO-2 only (`hosts/DLCO-2/added-pacman.txt`): `edk2-ovmf`, `libvirt`,
    `qemu-base`, `virt-install`.
  - Excluded on DLCO-2 (`hosts/DLCO-2/excluded-pacman.txt`): `docker-buildx`.
  - Excluded on DLCO-3 (`hosts/DLCO-3/excluded-pacman.txt`): `intel-ucode` (AMD CPU/iGPU).
