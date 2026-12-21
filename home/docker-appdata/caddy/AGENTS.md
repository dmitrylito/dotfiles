# Caddy reverse proxy (dlco-1, dlco-2, dlco-3)

Every public `*.dlco.us` and Tailscale `*.init.dlco.us` site is served by Caddy running
identically on all three servers. Public traffic reaches it through the Cloudflare tunnel
below. keepalived still moves the LAN VIP `192.168.0.3` to a healthy node. This replaced Nginx
Proxy Manager on DLCO-2.

## Nodes

| Host | LAN IP | Interface | VIP priority |
|---|---|---|---|
| DLCO-1 | `192.168.0.11` | `lan0` | 100 |
| DLCO-2 | `192.168.0.12` | `enp7s0` | 50 |
| DLCO-3 | `192.168.0.13` | `eno1` | 150 |

`192.168.0.3` is the floating VIP. DLCO-3 has the highest priority and reclaims
it after recovery with a 10-second preemption delay. The `$dlco2` backend
variable in `Caddyfile.tmpl` points to DLCO-2's fixed `.12` address.
DLCO-3 hosts CER production (`192.168.0.13:18000`), CDL practice quiz
(`192.168.0.13:18200`), VSL Supabase (`192.168.0.13:18100`), AdGuard Home Web UI
(`192.168.0.13:3008`), Uptime Kuma (`192.168.0.13:3001`), and Omada Controller
(`192.168.0.2:8043` via `omada0` macvlan). See `docs/homelab-architecture.md`
in the chezmoi repo for the full 3-node inventory.

## Public ingress: Cloudflare tunnel `dlco`

`dlco.us` and `*.dlco.us` are proxied CNAMEs to the remotely-managed tunnel `dlco`
(`bc482de8-274d-42ba-bd94-1269cb008ecd.cfargotunnel.com`). Each node runs a `cloudflared`
replica from this compose file; Cloudflare keeps serving while any one replica is up.

- Ingress rules live in Cloudflare, not in this repo: `dlco.us` → `http://caddy:80`,
  `*.dlco.us` → `https://caddy:443` with `matchSNItoHost`, so the Caddyfile still decides routing.
  Change them with `PUT /accounts/<id>/cfd_tunnel/<tunnel>/configurations`.
- `TUNNEL_TOKEN` (replica credential) is in the `caddy` secrets group next to
  `CLOUDFLARE_API_TOKEN`, the one API token for tunnel, WAF and DNS changes.
- Nothing public depends on the home IP any more: `cloudflare-ddns` and the `*.staging.dlco.us`
  record are gone (staging is `cer-staging.dlco.us`), and the router's 80/443 forwards to the VIP
  are disabled in Omada (rules kept, `status: false`). The VIP now only matters to LAN clients
  that address `192.168.0.3` directly.
- Rollback: re-enable the two Omada forwards and turn `dlco.us` and `*.dlco.us` back into proxied
  A records on the public IP. Without DDNS those records need updating by hand when the IP changes.

- Source of truth is chezmoi: `docker-appdata/caddy/` in `~/.local/share/chezmoi`. Never edit
  the deployed copy in `~/docker-appdata/caddy/`.
- Add or change a site in `Caddyfile.tmpl` as a `@name host …` + `handle` pair inside the
  matching wildcard block. Keep sites inside the wildcard blocks: per-host site blocks issue a
  certificate per name per node and hit Let's Encrypt's 50-per-week domain limit.
- Backend IPs are the variables at the top of `Caddyfile.tmpl`; change them there.
- Per-node keepalived settings (interface, node IP, priority) are the `$nodes` map in
  `keepalived/keepalived.conf.tmpl`.
- The Cloudflare token comes from the `caddy` group of `.secrets.yaml.age` (`secrets-edit`),
  rendered to `~/.config/secrets/caddy.env`. It is an account-owned token (Manage Account →
  Account API Tokens, `cfat_` prefix) with Cloudflare Tunnel Edit, zone WAF and DNS Edit on
  `dlco.us`; Caddy only needs the zone read and DNS Edit parts.

Deploy to one node (repeat per node; do them one at a time so the VIP always has a holder):

    chezmoi apply ~/docker-appdata/caddy ~/.config/secrets/caddy.env
    cd ~/docker-appdata/caddy && docker compose up -d --build
    docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile

After a `Caddyfile` edit, recreate only Caddy and validate it:

    chezmoi apply ~/docker-appdata/caddy/Caddyfile
    cd ~/docker-appdata/caddy && docker compose up -d --no-deps --force-recreate caddy
    docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile

Chezmoi replaces the rendered file atomically. Docker's single-file bind mount keeps pointing
at the old inode until the Caddy container is recreated; `caddy reload` alone reads the old file.

Check a node directly, bypassing the VIP:

    curl -sI --resolve radarr.dlco.us:443:192.168.0.13 https://radarr.dlco.us/

`ip -4 addr show | grep 192.168.0.3` shows which node holds the VIP.
