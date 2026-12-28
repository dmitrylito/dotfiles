#!/usr/bin/env bash
# Converge the server's explicit package intent without removing packages that
# are still hard dependencies of the declared set.

set -euo pipefail

mode=apply
if [[ ${1:-} == --check ]]; then
  mode=check
  shift
fi

if [[ $# -lt 2 || $# -gt 5 ]]; then
  printf 'usage: %s [--check] PACMAN_LIST AUR_LIST [EXCLUDED_PACMAN_LIST] [ADDED_PACMAN_LIST] [ADDED_AUR_LIST]\n' "${0##*/}" >&2
  exit 2
fi

pacman_list=$1
aur_list=$2
excluded_list=${3:-}
added_list=${4:-}
added_aur_list=${5:-}
desired_file=$(mktemp "${TMPDIR:-/tmp}/server-packages.XXXXXXXX")
trap 'rm -f -- "$desired_file"' EXIT

{
  sed -E '/^[[:space:]]*(#|$)/d' "$pacman_list"
  sed -E '/^[[:space:]]*(#|$)/d' "$aur_list"
  if [[ -n $added_list && -f $added_list ]]; then
    sed -E '/^[[:space:]]*(#|$)/d' "$added_list"
  fi
  if [[ -n $added_aur_list && -f $added_aur_list ]]; then
    sed -E '/^[[:space:]]*(#|$)/d' "$added_aur_list"
  fi
} | sort -u | comm -23 - <(
  if [[ -n $excluded_list && -f $excluded_list ]]; then
    sed -E '/^[[:space:]]*(#|$)/d' "$excluded_list"
  fi | sort -u
) >"$desired_file"

list_prunable() {
  comm -23 <(pacman -Qettq | sort -u) "$desired_file"
}

list_extra_explicit() {
  comm -23 <(pacman -Qeq | sort -u) "$desired_file"
}

# makepkg -debug companions install as dependencies, so pruning never sees them.
list_debug_packages() {
  pacman -Qqm | grep -E -- '-debug$' || true
}

list_desired_as_dependencies() {
  comm -23 \
    <(comm -12 <(pacman -Qq | sort -u) "$desired_file") \
    <(pacman -Qeq | sort -u)
}

if [[ $mode == check ]]; then
  prunable=$(list_prunable)
  extra=$(list_extra_explicit)
  desired_asdeps=$(list_desired_as_dependencies)
  debug=$(list_debug_packages)
  [[ -n $debug ]] && printf 'would remove debug packages:\n%s\n' "$debug"
  [[ -n $prunable ]] && printf 'would remove explicit leaves:\n%s\n' "$prunable"
  [[ -n $extra ]] && printf 'current undeclared explicit packages (required entries are demoted after pruning):\n%s\n' "$extra"
  [[ -n $desired_asdeps ]] && printf 'would mark declared packages explicit:\n%s\n' "$desired_asdeps"
  [[ -z $debug && -z $prunable && -z $extra && -z $desired_asdeps ]] && printf 'server package set already canonical\n'
  exit 0
fi

# Protect every installed declared package from pacman -Rs recursion and make
# install-reason metadata identical across the two servers.
mapfile -t desired_asdeps < <(list_desired_as_dependencies)
if (( ${#desired_asdeps[@]} )); then
  pacman -D --asexplicit "${desired_asdeps[@]}"
fi

mapfile -t debug < <(list_debug_packages)
if (( ${#debug[@]} )); then
  printf 'Removing undeclared debug packages: %s\n' "${debug[*]}"
  pacman -Rns --noconfirm "${debug[@]}"
fi

# Removing one obsolete leaf can expose another explicit package that was only
# required (or optionally required) by it. Recompute until the graph settles.
while mapfile -t prunable < <(list_prunable) && (( ${#prunable[@]} )); do
  printf 'Removing undeclared explicit packages: %s\n' "${prunable[*]}"
  pacman -Rns --noconfirm "${prunable[@]}"
done

# Drop broken enablement symlinks left behind by uninstalled packages so
# systemd doesn't keep failed/not-found units around.
mapfile -t broken_units < <(find /etc/systemd/system -maxdepth 2 -path '/etc/systemd/system/*.wants/*' -xtype l 2>/dev/null || true)
if (( ${#broken_units[@]} )); then
  printf 'Removing stale systemd unit links: %s\n' "${broken_units[*]}"
  rm -f -- "${broken_units[@]}"
  systemctl daemon-reload
fi
mapfile -t notfound_failed < <(systemctl --failed --no-legend --plain 2>/dev/null | awk '$2 == "not-found" {print $1}')
if (( ${#notfound_failed[@]} )); then
  systemctl reset-failed "${notfound_failed[@]}" 2>/dev/null || true
fi

# Anything undeclared that remains is a hard dependency of a retained package.
# Keep the package but canonicalize its reason so the inventory generator does
# not publish it as user intent on this host.
mapfile -t required_extras < <(list_extra_explicit)
if (( ${#required_extras[@]} )); then
  printf 'Marking retained dependencies non-explicit: %s\n' "${required_extras[*]}"
  pacman -D --asdeps "${required_extras[@]}"
fi
