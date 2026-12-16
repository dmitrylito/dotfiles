#!/usr/bin/env bash
#
# Give the desktop user access to ZSA keyboards and the Topping DX5 II over USB.
#
# Purpose:       install every *.rules file next to this script into /etc/udev/rules.d,
#                reload udev, and re-run the rules on connected devices from the vendors
#                they name, so the ACLs apply without replugging.
# Usage:         sudo ./install-udev-rules.sh
# Preconditions: run as root, from any cwd. Idempotent — safe to re-run.

set -euo pipefail

src_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)

if [[ $EUID -ne 0 ]]; then
	echo "must run as root: sudo $0" >&2
	exit 1
fi

install -m 0644 -t /etc/udev/rules.d "$src_dir"/*.rules
udevadm control --reload

vendors=$(grep -ohP 'idVendor\}=="\K[0-9a-f]{4}' "$src_dir"/*.rules | sort -u)
for dev in /sys/bus/usb/devices/*; do
	grep -qxF -- "$(cat "$dev/idVendor" 2>/dev/null || echo none)" <<<"$vendors" || continue
	udevadm trigger --action=change --parent-match="$dev"
done
udevadm settle
