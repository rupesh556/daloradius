#!/bin/bash
# Get the newest version from GitHub into /opt/wifi-manager and install it. Run as root.
set -euo pipefail
{
	[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
	cd "$(dirname "$0")/.."; umask 022
	[[ -d .git ]] || { echo "This folder was not made with git clone. See deploy/README.md"; exit 1; }
	units=/etc/systemd/system
	if [[ -e $units/wifi-manager.service ]]; then
		role=main; if grep -qx 'PARTS=radius' config/env; then role=radius2; fi
	elif [[ -e $units/wifi-panel.service ]]; then role=main  # before everything became one service
	elif [[ -e $units/wifi-radius.service ]]; then role=radius2
	else echo "The install was never finished. Run: sudo $PWD/deploy/install.sh main"; exit 1; fi
	git pull -q --ff-only || { echo "The new version could not be fetched. Nothing was changed."; exit 1; }
	exec deploy/install.sh "$role"
}
