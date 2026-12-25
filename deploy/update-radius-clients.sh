#!/bin/bash
# Run on each RADIUS server after changing access points in the panel.
set -euo pipefail
f=/etc/freeradius/3.0/clients.wifi.conf
set -a; . /etc/wifi-manager/env; set +a
new=$(mktemp); old=$(mktemp); trap 'rm -f "$new" "$old"' EXIT
(cd /opt/wifi-manager/backend && /opt/wifi-manager/venv/bin/python -m app.cli radius-clients) > "$new"
cp "$f" "$old"
install -o freerad -g freerad -m 600 "$new" "$f"
if ! freeradius -XC > /dev/null 2>&1; then
	install -o freerad -g freerad -m 600 "$old" "$f"
	echo "FreeRADIUS did not accept the new list, so the old one was kept" >&2; exit 1
fi
systemctl restart freeradius
echo "Access points updated"
