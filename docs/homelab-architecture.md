# DLCO Homelab Architecture

Canonical fleet overview for the three headless Arch servers (`DLCO-1`, `DLCO-2`,
`DLCO-3`). Last verified 2026-12-21 after migrating network/monitoring services
off `DLCO-4` (retired) and trimming server package sets.

Deeper component docs:
- Reverse proxy, Cloudflare tunnel & Keepalived VIP: `home/docker-appdata/caddy/AGENTS.md`
- Media split & cross-host mounts/sockets: `docs/media-host-split.md`
- Podman Quadlets & VPN namespace: `home/dot_config/containers/systemd/AGENTS.md`
- Package ownership & convergence: `packages/README.md`
- DLCO-1 host-local DB refresh & cleanup runbook: `~/SERVER.md` (on DLCO-1 only)

## Fleet summary

All three nodes run Arch Linux (`server` chezmoi profile), boot the `linux-lts`
UKI through Limine (`scripts/server-limine.sh`), use wired Ethernet with Wi-Fi
radios disabled, and run identical Caddy + `cloudflared` + Keepalived edge
stacks.

| Host | LAN IP | Tailscale IP | Role | Hardware | Storage |
|---|---|---|---|---|---|
| **DLCO-1** | `192.168.0.11` (`lan0`) | `100.82.212.87` | Dev, AI/LLM, FleetChaser, heavy media & ZFS | Core Ultra 7 270K Plus (24c), 62 GiB RAM, RTX 5080 (16G) + RTX 5060 Ti (16G) + Intel iGPU | 913G NVMe (`/`), 233G NVMe ZFS `fcdb` (`/fcdb/pg`), 22T ZFS stripe `data` (`/data`, **no redundancy**, `ashift=9`), 900G ZFS `scratch` (`/scratch`) |
| **DLCO-2** | `192.168.0.12` (`enp7s0`) | `100.64.171.25` | GPU VFIO hypervisor + edge backup | Core i7-11700K (16t), 46 GiB RAM, RTX 3080 + RTX 3060 (both VFIO-passed to `vspc`) | 465G NVMe (`/`), plus VFIO-passed Realtek NVMe & Intel I225-V NIC |
| **DLCO-3** | `192.168.0.13` (`eno1`), VIP `192.168.0.3`, `omada0` `192.168.0.2` | `100.88.14.3` | Always-on prod, home infra, network control plane & light media | Ryzen 7 6800U (16t), 30 GiB RAM, Radeon 680M | 931G NVMe Btrfs (`/`), 465G ext4 SSD (`/data`) |

**Retired:** `DLCO-4` (`192.168.0.14`, Omarchy desktop on i5-10210U / 8G RAM)
previously hosted AdGuard Home, Omada Controller, and Uptime Kuma. All three
moved to `DLCO-3` on 2026-12-21.

## Network, DNS & ingress

- **VLANs (Omada Router `192.168.0.1`):**
  - `Default` (`192.168.0.1/24`, VLAN 1): primary LAN. DHCP hands out IPv4 DNS
    `192.168.0.13` (DLCO-3 AdGuard Home) and `192.168.0.12` (DLCO-2 secondary
    AdGuard Home), plus IPv6 RDNSS `2603:6081:6500:d817:7a55:36ff:fe00:7e00`
    (DLCO-3 EUI-64 on `eno1`) and `2603:6081:6500:d817:ac4:dee8:4a5:6ac5`
    (DLCO-2 on `enp7s0`).
  - `Vlad VM` (`192.168.2.1/24`, VLAN 2): isolated subnet (`dhcpns: auto`).
- **Public ingress (`*.dlco.us`):** Cloudflare Tunnel `dlco` with active-active
  `cloudflared` + Caddy replicas on DLCO-1, DLCO-2, and DLCO-3. No router port
  forwards are needed for HTTP/HTTPS.
- **LAN VIP (`192.168.0.3`):** Keepalived VRRP across DLCO-3 (priority 150,
  primary), DLCO-1 (priority 100), and DLCO-2 (priority 50).
- **Private admin names (`*.init.dlco.us`):** served by Caddy over Tailscale
  (`adguard`, `adguard2`, `omada`, `kuma`/`uptime`, `torrent`, `dlco1`/`dlco2`/`dlco3` Cockpit).

## Service placement

### DLCO-1 (`192.168.0.11`)

- **Docker Compose stacks:**
  - `fleetchaser` (`~/Projects/backend/docker/`): backend (`:8000`), `fleetchaser-db-1`
    (live volume `fleetchaser_db_volume`, ~165G on `/`), redis, redis-stack, NSQ,
    Meilisearch, Bigtable emulator, liveevents (`:8080`), chat (`:8083`), tusd, workers.
  - `ops-center` (`~/Projects/ops-center/docker/`) + `llm-server` (`~/Projects/llm-server/`):
    `ops-backend` (`:8050`), `ops-mcp` (`:8052`), workers/beat, `ops-db` (pgvector),
    `ops-platform-db` (bind-mounts `/fcdb/pg`), `ops-whisperx` (GPU), `llm-server`
    (`:11435`, Qwen4-35B-A3B split across RTX 5080 + RTX 5060 Ti), `llm-reranker`
    (`:11436`), `llm-embedder` (`:11437`, CPU). Active GGUFs live in
    `~/.cache/llama.cpp/manual/`; archived unused models live in
    `/data/backups/dlco1-archive/llm-models/`.
  - `cer-staging` (`~/Projects/cer-backend/docker/`): `:18001` + postgres.
  - `billingapp` (`~/Projects/billingapp/docker/`): Streamlit `:8501`.
  - `caddy` (`~/docker-appdata/caddy/`): Caddy + `cloudflared` + `keepalived`.
- **Podman (rootless Quadlets):** `media` pod (Plex `:32400` w/ Intel iGPU,
  Sonarr `:8989`, Radarr `:7878`), `gluetun` + `qbittorrent` (`:8181`, VPN namespace),
  `minecraft-vanilla` (`:25565`, Omada port-forward).
- **Host services:** `kuma-heartbeat.timer`, Claude Code Remote Control
  (`claude-rc` + repo instances), Samba, Cockpit + PCP, nightly `import-db` cron.

### DLCO-2 (`192.168.0.12`)

- **KVM/libvirt:** `vspc` VM (12 vCPU, 32 GiB RAM, OVMF Secure Boot) with VFIO
  passthrough of RTX 3080 (`01:00`), RTX 3060 (`02:00`), Intel I225-V NIC
  (`06:00`), and Realtek NVMe (`09:00`).
- **Docker Compose:**
  - `caddy` (`~/docker-appdata/caddy/`): Caddy + `cloudflared` + `keepalived`
    (priority 50).
  - `adguard` (`~/docker-appdata/adguard/`): secondary **AdGuard Home**
    (`192.168.0.12:53`, `[::]:53`, Web UI `:3008`; firewalld `dns` + `3008/tcp`)
    + `adguardhome-sync` (syncs from `DLCO-3` `192.168.0.13:3008` every 15 min
    using `~/.config/secrets/adguard.env`).
- **Host services:** `kuma-heartbeat.timer` (monitors `vspc`), Cockpit (`:9090`).

### DLCO-3 (`192.168.0.13`)

- **Network & monitoring (Docker Compose under `/data/docker-appdata/`):**
  - **Omada Controller** (`/data/docker-appdata/omada-controller`,
    `mbentley/omada-controller:6`, `network_mode: host`):
    - Reaches the LAN as `192.168.0.2` via NetworkManager `macvlan` interface
      `omada0@eno1` (mode `bridge`, `cloned-mac-address=96:99:61:70:65:35`,
      `ipv4.never-default=true`, `ipv6.method=disabled`) matching the Omada
      router DHCP reservation + IP-MAC binding.
    - Sets `PORTAL_HTTP_PORT=8089` and `WEB_CONFIG_OVERRIDE=true` so it does
      not collide with Calibre-Web on `192.168.0.13:8084`.
    - Required firewalld ports on DLCO-3: `8043/tcp`, `8088/tcp`, `8089/tcp`,
      `8843/tcp`, `27001/udp`, `29810/udp`, `29811-29817/tcp`.
  - **AdGuard Home** (`/data/docker-appdata/adguard`):
    - Publishes DNS on `192.168.0.13:53` (TCP/UDP) and `[::]:53` (TCP/UDP) —
      leaving `127.0.0.53:53` free for `systemd-resolved` — and Web UI on `:3008`
      (Caddy owns `:80`), proxied at `https://adguard.init.dlco.us`.
  - **Uptime Kuma** (`/data/docker-appdata/uptime-kuma`):
    - Publishes `:3001`, proxied at `https://uptime.init.dlco.us` /
      `https://kuma.init.dlco.us`, embedded in Homepage, and receives push
      heartbeats from `kuma-heartbeat` on DLCO-1 and DLCO-2.
- **Production apps (Docker Compose):**
  - `caddy` (`~/docker-appdata/caddy/`): Caddy + `cloudflared` + `keepalived` (priority 150).
  - `cer-prod` (`~/.local/state/cer-production/releases/...`): `:18000` + worker + postgres.
  - `cdl-webapp` (`~/Projects/cdl-webapp/`): `:18200`.
  - `vsl-supabase` (`~/vsl-supabase/`): `:18100`.
- **Home automation:** `homeassistant.service` (`:8123`, rootful container) +
  rootless Podman `matter-server`.
- **Podman (rootless Quadlets, storage on `/data/containers/storage`):**
  `media` pod holding Homepage (`:3000`), Seerr (`:5055`), Prowlarr (`:9696`),
  FlareSolverr (`:8191`), Audiobookshelf (`:13378`), Calibre-Web Automated
  (`:8084`), and Shelfmark (`:8085`), plus `media-downloads.service` (SSHFS) and
  `media-podman-tunnel.service`.

## Configuration & package management

- **Dotfiles & units:** chezmoi `master` branch; `chezmoi-sync-listener` applies
  pushes across all nodes within ~30s.
- **Packages:** `packages/server/{pacman,aur}.txt` + per-host
  `packages/server/hosts/<HOST>/{added,excluded}-pacman.txt`. Pushes that change
  those lists trigger root-owned `chezmoi-server-package-converge.service`,
  which runs `playbook.yml` and prunes undeclared explicit leaves.
- **Deliberate server exclusions (debloated 2026-12-21):**
  - Dropped from shared server set: `bluez`, `bluez-utils`, `cups`,
    `cups-filters`, mainline `linux`/`linux-headers` (all servers boot
    `linux-lts`), `noto-fonts`.
  - Scoped to DLCO-1 only (`hosts/DLCO-1/added-pacman.txt`): `zfs-linux-lts`,
    `zfs-utils`, `samba`, `gdal`, `geos`, `imagemagick`, `libvips`, `chromium`
    (`ollama`/`ollama-cuda` removed — `ops-center` uses `llm-embedder` on `:11437`).
  - Excluded on DLCO-2 (`hosts/DLCO-2/excluded-pacman.txt`): `nvidia-open-lts`,
    `nvidia-container-toolkit` (GPUs are VFIO-bound).
  - Excluded on DLCO-3 (`hosts/DLCO-3/excluded-pacman.txt`): `intel-ucode`,
    `nvidia-open-lts`, `nvidia-container-toolkit` (AMD CPU/iGPU).
