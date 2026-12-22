#!/usr/bin/env bash
# Emit Homepage service cards (YAML list items, indented for one group) for the `@name host …` sites of a rendered
# Caddyfile that belong to one category.
# Usage: homepage-caddy-services.sh <Favorites|Media|"Home & Network"|Servers|Personal|Work> [/path/to/Caddyfile]
# Default Caddyfile: ~/docker-appdata/caddy/Caddyfile. Each card links to the first host (or the `prefer` override
# plus an optional `paths` suffix), shows the hostname(s), and gets a siteMonitor on that same URL. Sites in `skip`
# already have a widget card elsewhere. Cards with a `rank` come first (lowest first); the rest keep Caddyfile order.
# `Favorites` emits a second card (id `fav-<name>`) for each site in `fav`, in that order, whatever its category.
# sync-media-homepage.sh places the output under the group.
set -euo pipefail
category=$1
if [[ -n ${2:-} ]]; then
    caddyfile=$2
elif [[ -r $HOME/komodo/stacks/caddy-dlco3/shared/caddy/Caddyfile ]]; then
    caddyfile=$HOME/komodo/stacks/caddy-dlco3/shared/caddy/Caddyfile
else
    caddyfile=$HOME/docker-appdata/caddy/Caddyfile
fi
awk -v want="$category" '
function icon(name) {
    if (name in icons) return icons[name]
    return "mdi-web"
}
BEGIN {
    cat["audiobooks"] = "Media"; cat["books"] = "Media"; cat["calibre"] = "Media"; cat["plex"] = "Media"; cat["seerr"] = "Media"
    cat["adguard"] = "Home & Network"; cat["adguard2"] = "Home & Network"; cat["omada"] = "Home & Network"; cat["ha"] = "Home & Network"
    cat["dlco1"] = "Servers"; cat["dlco2"] = "Servers"; cat["dlco3"] = "Servers"; cat["komodo"] = "Servers"
    cat["chat"] = "Work"; cat["cer"] = "Personal"; cat["cer-staging"] = "Personal"; cat["vsl"] = "Personal"
    cat["backend"] = "Work"; cat["console"] = "Work"
    cat["fcbot"] = "Work"; cat["liveevents"] = "Work"
    cat["platform-db"] = "Work"; cat["whisperx"] = "Work"; cat["llm"] = "Work"; cat["embeder"] = "Work"; cat["ranker"] = "Work"
    skip["home"] = 1; skip["sonarr"] = 1; skip["radarr"] = 1; skip["prowlarr"] = 1; skip["torrent"] = 1; skip["kuma"] = 1; skip["komodo-hook"] = 1
    icons["audiobooks"] = "audiobookshelf.png"; icons["books"] = "shelfmark.png"; icons["calibre"] = "calibre-web.png"
    icons["plex"] = "plex.png"; icons["seerr"] = "overseerr.png"; icons["vsl"] = "supabase.png"
    icons["adguard"] = "adguard-home.png"; icons["adguard2"] = "adguard-home.png"; icons["ha"] = "home-assistant.png"; icons["omada"] = "omada.png"
    icons["dlco1"] = "cockpit.png"; icons["dlco2"] = "cockpit.png"; icons["dlco3"] = "cockpit.png"; icons["komodo"] = "komodo.png"
    icons["cer"] = "mdi-office-building"; icons["cer-staging"] = "mdi-office-building-outline"; icons["backend"] = "mdi-api"
    icons["chat"] = "mdi-chat-outline"; icons["console"] = "mdi-console"
    icons["fcbot"] = "mdi-robot-outline"; icons["liveevents"] = "mdi-broadcast"
    prefer["fcbot"] = "ops.dlco.us"
    label["fcbot"] = "Ops Center"; label["ha"] = "Home Assistant"; label["adguard"] = "AdGuard Home"; label["adguard2"] = "AdGuard Home (DLCO-2)"; label["omada"] = "Omada"
    label["plex"] = "Plex"; label["seerr"] = "Seerr"; label["audiobooks"] = "Audiobookshelf"; label["books"] = "Shelfmark"
    label["calibre"] = "Calibre"; label["dlco1"] = "DLCO-1 Cockpit"; label["dlco2"] = "DLCO-2 Cockpit"
    label["dlco3"] = "DLCO-3 Cockpit"; label["komodo"] = "Komodo"; label["cer"] = "CER Admin"; label["cer-staging"] = "CER Admin (staging)"
    label["vsl"] = "VSL"; label["backend"] = "Backend"; label["chat"] = "Chat"
    label["console"] = "Console"; label["liveevents"] = "Live Events"
    fav["plex"] = 1; fav["seerr"] = 2; fav["ha"] = 3; fav["fcbot"] = 4; fav["cer"] = 5
    rank["plex"] = 1; rank["seerr"] = 2; rank["ha"] = 1; rank["fcbot"] = 1; rank["cer"] = 1; rank["cer-staging"] = 2
    paths["cer"] = "/admin"; paths["cer-staging"] = "/admin"; paths["fcbot"] = "/admin/"
    paths["platform-db"] = "/health"; paths["whisperx"] = "/health"
}
/^\*\.dlco\.us \{/ || /^\*\.init\.dlco\.us \{/ { inblock = 1; next }
/^\}/ { inblock = 0; next }
inblock && $1 ~ /^@/ && $2 == "host" {
    name = substr($1, 2); primary = $3; extra = ""
    if (name in prefer) primary = prefer[name]
    else for (i = 4; i <= NF; i++) extra = extra (extra == "" ? "" : ", ") $i
    pending = name; hosts[name] = primary; extras[name] = extra; next
}
inblock && pending != "" && $1 == "reverse_proxy" {
    name = pending; pending = ""
    if (name in skip) next
    group = (name in cat) ? cat[name] : "Personal"
    idprefix = "caddy"
    if (want == "Favorites") { if (!(name in fav)) next; idprefix = "fav" }
    else if (group != want) next
    desc = hosts[name]; if (extras[name] != "") desc = desc " · " extras[name]
    path = (name in paths) ? paths[name] : ""
    title = (name in label) ? label[name] : name
    n++; ord[n] = (want == "Favorites") ? fav[name] : (name in rank) ? rank[name] : 50
    card[n] = sprintf("    - %s:\n        id: %s-%s\n        icon: %s\n        href: https://%s%s\n        description: %s\n        siteMonitor: https://%s%s\n", title, idprefix, name, icon(name), hosts[name], path, desc, hosts[name], path)
}
END {
    for (i = 1; i <= n; i++) {
        best = 0
        for (j = 1; j <= n; j++) if (!(j in done) && (best == 0 || ord[j] < ord[best])) best = j
        done[best] = 1; printf "%s", card[best]
    }
}
' "$caddyfile"
