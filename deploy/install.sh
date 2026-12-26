#!/bin/bash
# Ubuntu Server 24.04. Run as root from the project folder.
#   deploy/install.sh main      database, panel, worker and RADIUS server 1
#   deploy/install.sh radius2   RADIUS server 2 (copy /etc/wifi-manager/env and the certificates first)
#   deploy/install.sh sites     site control by name on the main server; no Wi-Fi traffic passes through it
#   deploy/install.sh gateway   site control with data and time (copy /etc/wifi-manager/env first)
# Safe to run again after "git pull" to upgrade.
set -euo pipefail
umask 022
role=${1:-}; name=${WM_NAME:-wifi.office.local}
[[ $role =~ ^(main|radius2|sites|gateway)$ ]] || { sed -n '3,7p' "$0"; exit 1; }
. /etc/os-release; [[ $VERSION_ID == 24.04 ]] || { echo "This needs Ubuntu 24.04, but this is $PRETTY_NAME"; exit 1; }
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
src=$(cd "$(dirname "$0")/.." && pwd); app=/opt/wifi-manager; etc=/etc/wifi-manager
export DEBIAN_FRONTEND=noninteractive

pk=(python3-venv openssl rsync)
[[ $role == main ]] && pk+=(postgresql apache2 gnupg fonts-dejavu-core fonts-noto-core)
[[ $role == gateway ]] && pk+=(conntrack nftables)
apt-get update -q; apt-get install -y -q "${pk[@]}"

id wifi-manager &>/dev/null || useradd --system --home /var/lib/wifi-manager --shell /usr/sbin/nologin wifi-manager
install -d -m 755 "$app"; install -d -m 750 -g wifi-manager "$etc"
rsync -a --delete --chown=root:root --chmod=a+rX,go-w --exclude .git --exclude node_modules --exclude /venv --exclude .env "$src/" "$app/"
[[ -d $app/venv ]] || /usr/bin/python3 -m venv "$app/venv"
"$app/venv/bin/pip" install -q -r "$app/backend/requirements.lock"

if [[ ! -e $etc/env ]]; then
	[[ $role == main ]] || { echo "Copy $etc/env from the main server first. See deploy/README.md"; exit 1; }
	db=$(openssl rand -hex 20)
	umask 027
	sed -e "s|CHANGE_ME|$db|" -e "s|^DATA_KEY=.*|DATA_KEY=$(openssl rand -base64 32)|" \
		-e "s|^RADIUS_STATUS_SECRET=.*|RADIUS_STATUS_SECRET=$(openssl rand -hex 16)|" \
		-e "s|^BACKUP_PASSPHRASE=.*|BACKUP_PASSPHRASE=$(openssl rand -hex 24)|" \
		-e 's|^RADIUS_SERVERS=.*|RADIUS_SERVERS="RADIUS server 1=127.0.0.1:1812"|' \
		"$app/backend/.env.example" > "$etc/env"
	umask 022
	chgrp wifi-manager "$etc/env"
fi
set -a; . "$etc/env"; set +a

units=()
if [[ $role == main ]]; then
	# The password comes from the settings file, so a server rebuilt from a recovery file works too.
	db=$(sed -E 's|^[^:]+://wifi:([0-9a-f]+)@.*|\1|' <<< "$DATABASE_URL")
	[[ $db =~ ^[0-9a-f]{20,}$ ]] || { echo "DATABASE_URL in $etc/env is not as this script made it"; exit 1; }
	sql() { (cd / && runuser -u postgres -- psql -qAtv ON_ERROR_STOP=1 "$@"); }
	[[ $(sql -c "select 1 from pg_roles where rolname='wifi'") ]] || sql <<< "CREATE ROLE wifi LOGIN CREATEDB PASSWORD '$db'"
	[[ $(sql -c "select 1 from pg_database where datname='wifi'") ]] || sql -c "CREATE DATABASE wifi OWNER wifi"
	(cd "$app/backend" && "$app/venv/bin/alembic" upgrade head)
	if [[ ! -e $etc/tls/panel.pem ]]; then
		install -d -m 700 "$etc/tls"
		openssl req -x509 -newkey rsa:2048 -nodes -days 820 -subj "/CN=$name" -addext "subjectAltName=DNS:$name" \
			-keyout "$etc/tls/panel.key" -out "$etc/tls/panel.pem" 2>/dev/null
	fi
	# Keep local changes to the site file (allowed networks, name) when upgrading.
	[[ -e /etc/apache2/sites-available/wifi-manager.conf ]] || \
		sed "s|wifi.office.local|$name|" "$app/deploy/apache2-wifi-manager.conf" > /etc/apache2/sites-available/wifi-manager.conf
	a2enmod -q ssl headers proxy proxy_http; a2dissite -q 000-default || true; a2dismod -q -f status autoindex; a2disconf -q serve-cgi-bin javascript-common 2>/dev/null || true; a2ensite -q wifi-manager
	apache2ctl configtest; systemctl enable --now apache2; systemctl reload apache2
	units+=(wifi-panel wifi-worker)
fi
if [[ $role == main || $role == radius2 ]]; then
	c=$etc/radius; install -d -m 750 -g wifi-manager "$c"
	[[ $role == main || -e $c/wifi-server.key ]] || { echo "Copy the files in $c from the main server first. See deploy/README.md"; exit 1; }
	"$app/deploy/make-certs.sh" "$c" "$name"
	chgrp wifi-manager "$c/wifi-server.key"; chmod 640 "$c/wifi-server.key"
	# Earlier versions used FreeRADIUS, which would hold the same network ports.
	if systemctl cat freeradius &>/dev/null; then systemctl disable -q --now freeradius; fi
	if [[ -e /etc/systemd/system/wifi-radius-api.service ]]; then systemctl disable -q --now wifi-radius-api; fi
	rm -f /etc/systemd/system/wifi-radius-api.service /etc/systemd/system/freeradius.service.d/wifi-manager.conf "$etc/radius.env"
	units+=(wifi-radius)
fi
if [[ $role == gateway ]]; then
	printf 'net.ipv4.ip_forward=1\nnet.netfilter.nf_conntrack_acct=1\n' > /etc/sysctl.d/60-wifi-manager.conf
	modprobe nf_conntrack; echo nf_conntrack > /etc/modules-load.d/wifi-manager.conf
	sysctl -q --system
	units+=(wifi-gateway)
fi
if [[ $role == sites ]]; then
	# Listen on the office address only: 127.0.0.53 belongs to Ubuntu's own DNS.
	ip=$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
	up=${WM_DNS:-$(sed -n 's/^nameserver \([0-9.]*\)$/\1/p' /run/systemd/resolve/resolv.conf 2>/dev/null | head -1)}
	[[ -n $ip && -n $up ]] || { echo "Cannot find this server's address or its DNS. Run: sudo WM_DNS=<DNS address> $0 sites"; exit 1; }
	sed -i '/^\(SITE_MODE\|DNS_LISTEN\|DNS_UPSTREAM\)=/d' "$etc/env"
	printf 'SITE_MODE=dns\nDNS_LISTEN=%s\nDNS_UPSTREAM=%s\n' "$ip" "$up" >> "$etc/env"
	units+=(wifi-gateway)
	echo "Site control answers DNS on $ip and asks $up"
elif [[ $role == main ]] && systemctl is-enabled -q wifi-gateway 2>/dev/null; then
	units+=(wifi-gateway)
fi
for u in "${units[@]}"; do cp "$app/deploy/systemd/$u.service" /etc/systemd/system/; done
systemctl daemon-reload
systemctl enable -q "${units[@]}"; systemctl restart "${units[@]}"
echo "Done. Next steps are in deploy/README.md"
