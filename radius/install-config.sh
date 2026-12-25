#!/bin/sh
# Puts our FreeRADIUS files in place. Usage: install-config.sh <freeradius config folder>
set -eu
here=$(cd "$(dirname "$0")" && pwd); r=${1:-/etc/freeradius/3.0}
rm -f "$r/sites-enabled/default" "$r/sites-enabled/inner-tunnel" "$r/mods-enabled/rest" "$r/mods-enabled/eap"
cp "$here/mods/rest" "$here/mods/eap" "$r/mods-enabled/"
cp "$here/sites/wifi" "$r/sites-enabled/wifi"
[ -e "$r/clients.wifi.conf" ] || { umask 077; : > "$r/clients.wifi.conf"; }
grep -q clients.wifi.conf "$r/clients.conf" 2>/dev/null || \
	printf '# Access points come from the panel. See deploy/README.md\n$INCLUDE clients.wifi.conf\n' > "$r/clients.conf"
