#!/bin/bash
# Ubuntu Server 24.04. Run as root from the project folder.
#   deploy/install.sh main      database, panel, worker and RADIUS server 1
#   deploy/install.sh radius2   RADIUS server 2 (copy /etc/wifi-manager/env and the certificates first)
#   deploy/install.sh gateway   site control (copy /etc/wifi-manager/env first)
# Safe to run again after "git pull" to upgrade.
set -euo pipefail
umask 022
role=${1:-}; name=${WM_NAME:-wifi.office.local}
[[ $role =~ ^(main|radius2|gateway)$ ]] || { sed -n '3,6p' "$0"; exit 1; }
. /etc/os-release; [[ $VERSION_ID == 24.04 ]] || { echo "This needs Ubuntu 24.04, but this is $PRETTY_NAME"; exit 1; }
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
src=$(cd "$(dirname "$0")/.." && pwd); app=/opt/wifi-manager; etc=/etc/wifi-manager
export DEBIAN_FRONTEND=noninteractive

pk=(python3-venv openssl rsync)
[[ $role == main ]] && pk+=(postgresql apache2 gnupg fonts-dejavu-core fonts-noto-core)
[[ $role != gateway ]] && pk+=(freeradius freeradius-rest freeradius-utils)
[[ $role == gateway ]] && pk+=(conntrack nftables)
apt-get update -q; apt-get install -y -q "${pk[@]}"

# apt does not put back FreeRADIUS files that were deleted by hand, for example by an earlier attempt.
r=/etc/freeradius/3.0
if [[ $role != gateway ]] && ! [[ -e $r/radiusd.conf && -d $r/certs && -d $r/mods-enabled && -d $r/sites-enabled ]]; then
	echo "FreeRADIUS files are missing, so it is installed afresh"
	if [[ -d /etc/freeradius ]]; then
		old=/etc/freeradius.old-$(date +%Y%m%d-%H%M%S); mv /etc/freeradius "$old"; echo "What was left is kept in $old"
	fi
	apt-get purge -y -q freeradius freeradius-config freeradius-common freeradius-rest freeradius-utils
	apt-get install -y -q freeradius freeradius-rest freeradius-utils
fi

id wifi-manager &>/dev/null || useradd --system --home /var/lib/wifi-manager --shell /usr/sbin/nologin wifi-manager
install -d -m 755 "$app"; install -d -m 750 -g wifi-manager "$etc"
rsync -a --delete --chown=root:root --chmod=a+rX,go-w --exclude .git --exclude node_modules --exclude /venv --exclude .env "$src/" "$app/"
[[ -d $app/venv ]] || /usr/bin/python3 -m venv "$app/venv"
"$app/venv/bin/pip" install -q -r "$app/backend/requirements.lock"

if [[ ! -e $etc/env ]]; then
	[[ $role == main ]] || { echo "Copy $etc/env from the main server first. See deploy/README.md"; exit 1; }
	db=$(openssl rand -hex 20)
	runuser -u postgres -- psql -qc "CREATE ROLE wifi LOGIN CREATEDB PASSWORD '$db'" -c "CREATE DATABASE wifi OWNER wifi"
	umask 027
	sed -e "s|CHANGE_ME|$db|" -e "s|^DATA_KEY=.*|DATA_KEY=$(openssl rand -base64 32)|" \
		-e "s|^RADIUS_API_TOKEN=.*|RADIUS_API_TOKEN=$(openssl rand -hex 24)|" \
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
if [[ $role != gateway ]]; then
	"$app/radius/make-certs.sh" "$r/certs" "$name"
	"$app/radius/install-config.sh" "$r"
	chown -R freerad:freerad "$r"
	install -m 600 <(printf 'RADIUS_API_TOKEN=%s\n' "$RADIUS_API_TOKEN") "$etc/radius.env"
	install -d /etc/systemd/system/freeradius.service.d
	printf '[Unit]\nAfter=wifi-radius-api.service\nWants=wifi-radius-api.service\n[Service]\nEnvironmentFile=%s/radius.env\n' "$etc" \
		> /etc/systemd/system/freeradius.service.d/wifi-manager.conf
	units+=(wifi-radius-api)
fi
if [[ $role == gateway ]]; then
	printf 'net.ipv4.ip_forward=1\nnet.netfilter.nf_conntrack_acct=1\n' > /etc/sysctl.d/60-wifi-manager.conf
	modprobe nf_conntrack; echo nf_conntrack > /etc/modules-load.d/wifi-manager.conf
	sysctl -q --system
	units+=(wifi-gateway)
fi
for u in "${units[@]}"; do cp "$app/deploy/systemd/$u.service" /etc/systemd/system/; done
systemctl daemon-reload
systemctl enable -q "${units[@]}"; systemctl restart "${units[@]}"
if [[ $role != gateway ]]; then
	systemctl enable -q freeradius
	set +e; bash "$app/deploy/update-radius-clients.sh"; set -e
fi
echo "Done. Next steps are in deploy/README.md"
