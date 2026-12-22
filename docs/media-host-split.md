# Media services on DLCO-1 and DLCO-3

All media and book services run as independent Docker Compose stacks declared in
`dmitrylito/dlco-infra` (`prod` branch) and deployed by Komodo (`https://komodo.init.dlco.us`).

- **DLCO-1 (`192.168.0.11`)** owns the heavy video & torrent stacks next to the
  22 TB ZFS `/data/media` pool, `/scratch` download pool, and Intel iGPU:
  - `plex` (`:32400`, Intel Quick Sync `/dev/dri`, `/dev/shm` transcode)
  - `sonarr` (`:8989`), `radarr` (`:7878`)
  - `downloads`: `gluetun` (ProtonVPN WireGuard + dynamic port forward sync) +
    `qbittorrent` (`:8181`, `network_mode: service:gluetun`)
- **DLCO-3 (`192.168.0.13`)** owns the always-on front-end, indexers, dashboard,
  and book libraries under `/data/docker-appdata` and `/data/media`:
  - `homepage` (`:3000`), `seerr` (`:5055`), `prowlarr` (`:9696`), `flaresolverr` (`:8191`)
  - `audiobookshelf` (`:13378`), `calibre-web` (`:8084` → `:8083`, with `/data/docker-appdata/calibre-web-init` patches), `shelfmark` (`:8085`)

## Cross-host storage & mounts

Shelfmark uses `media-downloads.service` on DLCO-3: a read-only SSHFS mount of
`dlco-1:/scratch/downloads` at `~/mnt/dlco1-downloads`, bind-mounted into the
`shelfmark` Docker container at `/scratch/downloads` with `propagation: rslave` so
mount reconnects propagate into the container without a restart. Application
databases and the Calibre library stay strictly local on DLCO-3's `/data` SSD.

## Integrations and routing

- **Prowlarr (`192.168.0.13:9696`)** reaches Sonarr (`192.168.0.11:8989`), Radarr
  (`192.168.0.11:7878`), qBittorrent (`192.168.0.11:8181`), and FlareSolverr
  (`192.168.0.13:8191`) directly over LAN.
- **Sonarr & Radarr** reach qBittorrent at `172.17.0.1:8181` (or `192.168.0.11:8181`),
  Prowlarr at `192.168.0.13:9696`, and Plex at `192.168.0.11:32400`.
- **Seerr (`192.168.0.13:5055`)** connects to Plex, Sonarr, and Radarr on `192.168.0.11`.
- **Shelfmark (`192.168.0.13:8085`)** connects to qBittorrent at `192.168.0.11:8181`
  and drops ingested books into `/data/media-scratch/calibre-ingest` for Calibre-Web Automated.
- **Homepage (`192.168.0.13:3000`)** renders its `services.yaml` from chezmoi via
  `scripts/sync-media-homepage.sh` using the Caddyfile from `dlco-infra` (`caddy-dlco3`).
  No Docker/Podman sockets are mounted into Homepage; container status and logs are
  handled by Komodo and Uptime Kuma (`http://192.168.0.13:3001`).
- **Caddy ingress:** All three nodes serve `*.dlco.us` and `*.init.dlco.us` from
  `shared/caddy/Caddyfile` in `dlco-infra`, rolled out sequentially
  (`caddy-dlco2` → `caddy-dlco1` → `caddy-dlco3`) by the `deploy-dlco-infra` Komodo Procedure.
