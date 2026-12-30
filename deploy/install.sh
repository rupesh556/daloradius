#!/bin/bash
# Ubuntu Server 24.04. Run as root. All the code lives in /opt/wifi-manager: clone it there.
#   deploy/install.sh main      database, panel, worker and RADIUS server 1
#   deploy/install.sh radius2   RADIUS server 2 (copy config/env and the certificates first)
# Safe to run again. To upgrade, use deploy/update.sh
set -euo pipefail
trap 'echo; echo "STOPPED BEFORE THE END (line $LINENO). The panel may not work properly until this is finished. Run the same command again. If it stops again, keep the lines above."' ERR
umask 022
role=${1:-}; name=${WM_NAME:-wifi.office.local}
[[ $role =~ ^(main|radius2)$ ]] || { sed -n '3,5p' "$0"; exit 1; }
. /etc/os-release; [[ $VERSION_ID == 24.04 ]] || { echo "This needs Ubuntu 24.04, but this is $PRETTY_NAME"; exit 1; }
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
src=$(cd "$(dirname "$0")/.." && pwd); app=/opt/wifi-manager; etc=$app/config; was=/etc/wifi-manager  # settings were in $was before
if [[ $src != "$app" && -e $app/.git ]]; then
	echo "The software lives in $app now, and this folder is not used. To update: sudo $app/deploy/update.sh"
	exit 1
fi
export DEBIAN_FRONTEND=noninteractive

pk=(python3-venv openssl rsync git)
[[ $role == main ]] && pk+=(postgresql apache2 gnupg fonts-dejavu-core fonts-noto-core)
apt-get update -q; apt-get install -y -q "${pk[@]}"

id wifi-manager &>/dev/null || useradd --system --home /var/lib/wifi-manager --shell /usr/sbin/nologin wifi-manager
install -d -m 755 "$app"
if [[ $src != "$app" ]]; then  # started from another folder: move the code to its one place, with its link to GitHub
	rsync -a --delete --chown=root:root --exclude /.git --exclude /.git.new --exclude node_modules --exclude /venv --exclude /config --exclude .env "$src/" "$app/"
	if [[ -d $src/.git ]]; then
		rsync -a --delete --chown=root:root "$src/.git/" "$app/.git.new/"
		mv "$app/.git.new" "$app/.git"
	fi
	moved=$src; src=$app
fi
find "$app" -mindepth 1 -maxdepth 1 ! -name config -exec chown -R root:root {} +
find "$app" -mindepth 1 -maxdepth 1 ! -name config ! -name .git ! -name venv -exec chmod -R a+rX,go-w {} +
[[ ! -d $app/.git ]] || chmod 700 "$app/.git"
if [[ -e $was/env ]]; then  # copied now, and removed at the end, when everything runs from the new place
	rm -rf "$etc.new"; cp -a "$was" "$etc.new"; rm -rf "$etc"; mv "$etc.new" "$etc"
	sed -i "s|$was/|$etc/|g" "$etc/env"
fi
install -d -m 750 -g wifi-manager "$etc"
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

if [[ $role == main ]]; then
	# The password comes from the settings file, so installing again with the same settings works too.
	db=$(sed -E 's|^[^:]+://wifi:([0-9a-f]+)@.*|\1|' <<< "$DATABASE_URL")
	[[ $db =~ ^[0-9a-f]{20,}$ ]] || { echo "DATABASE_URL in $etc/env is not as this script made it"; exit 1; }
	sql() { (cd / && runuser -u postgres -- psql -qAtv ON_ERROR_STOP=1 "$@"); }
	[[ $(sql -c "select 1 from pg_roles where rolname='wifi'") ]] || sql <<< "CREATE ROLE wifi LOGIN CREATEDB PASSWORD '$db'"
	[[ $(sql -c "select 1 from pg_database where datname='wifi'") ]] || sql -c "CREATE DATABASE wifi OWNER wifi"
	cd "$app/backend"
	at=$("$app/venv/bin/alembic" current 2>/dev/null || true)
	if [[ $at && $at != *head* ]]; then  # the database is about to change, so keep a checked copy first
		keep=/var/lib/wifi-manager/backups
		install -d -m 700 -o wifi-manager -g wifi-manager /var/lib/wifi-manager "$keep"
		if ! runuser -u wifi-manager -- "$app/venv/bin/python" -m app.cli backup; then
			# The reason is on the screen. Make a plain copy with PostgreSQL's own tool, which only root can read.
			f=$keep/before-upgrade-$(date +%Y%m%d-%H%M%S).dump
			if (umask 077; cd / && runuser -u postgres -- pg_dump -Fc wifi > "$f") && pg_restore --list "$f" | grep 'TABLE DATA public users ' >/dev/null; then
				echo "The first way of making a backup failed, so a plain copy was made instead: $f"
			else
				rm -f "$f"; df -h "$keep"
				echo "The backup before the upgrade failed, so the database was not changed. The reason is in the lines above."
				exit 1
			fi
		fi
		echo "Backup made before the upgrade: $keep"
	fi
	"$app/venv/bin/alembic" upgrade head
	cd "$src"
	if [[ ! -e $etc/tls/panel.pem ]]; then
		install -d -m 700 "$etc/tls"
		openssl req -x509 -newkey rsa:2048 -nodes -days 820 -subj "/CN=$name" -addext "subjectAltName=DNS:$name" \
			-keyout "$etc/tls/panel.key" -out "$etc/tls/panel.pem" 2>/dev/null
	fi
	# Keep local changes to the site file (allowed networks, name) when upgrading.
	[[ -e /etc/apache2/sites-available/wifi-manager.conf ]] || \
		sed "s|wifi.office.local|$name|" "$app/deploy/apache2-wifi-manager.conf" > /etc/apache2/sites-available/wifi-manager.conf
	sed -i "s|$was/|$etc/|g" /etc/apache2/sites-available/wifi-manager.conf
	a2enmod -q ssl headers proxy proxy_http; a2dissite -q 000-default || true; a2dismod -q -f status autoindex; a2disconf -q serve-cgi-bin javascript-common 2>/dev/null || true; a2ensite -q wifi-manager
	apache2ctl configtest; systemctl enable --now apache2; systemctl reload apache2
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
fi
if [[ $role == main ]]; then
	# Site blocking replaces the older wifi-gateway service, which held the same port.
	if [[ -e /etc/systemd/system/wifi-gateway.service ]]; then
		systemctl disable -q --now wifi-gateway || true
		rm -f /etc/systemd/system/wifi-gateway.service; sed -i '/^SITE_MODE=/d' "$etc/env"
	fi
	# Answer on the office address only: 127.0.0.53 belongs to Ubuntu's own DNS.
	ip=${WM_IP:-${DNS_LISTEN:-$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')}}
	up=${WM_DNS:-${DNS_UPSTREAM:-$(cat /run/systemd/resolve/resolv.conf /etc/resolv.conf 2>/dev/null | sed -n 's/^nameserver \([0-9.]*\)$/\1/p' | grep -v '^127\.' | awk '!x[$0]++' | head -2 | paste -sd, || true)}}
	if [[ -n $ip && -n $up ]]; then
		sed -i '/^\(DNS_LISTEN\|DNS_UPSTREAM\)=/d' "$etc/env"
		printf 'DNS_LISTEN=%s\nDNS_UPSTREAM=%s\n' "$ip" "$up" >> "$etc/env"
		echo "Site blocking answers DNS on $ip and asks $up"
	else
		echo "Site blocking is not started: this server's address or its DNS was not found."
		echo "Run: sudo WM_IP=ADDRESS WM_DNS=ADDRESS $app/deploy/install.sh main"
	fi
fi
sed -i '/^PARTS=/d' "$etc/env"
[[ $role == main ]] || echo "PARTS=radius" >> "$etc/env"
# One service runs everything. Earlier versions had one for each part, and those would hold the same ports.
cp "$app/deploy/systemd/wifi-manager.service" /etc/systemd/system/
for u in wifi-panel wifi-worker wifi-radius wifi-dns; do
	[[ -e /etc/systemd/system/$u.service ]] || continue
	systemctl disable -q --now "$u" || true
	rm -f "/etc/systemd/system/$u.service"
done
systemctl daemon-reload
systemctl enable -q wifi-manager; systemctl restart wifi-manager
[[ ! -e $was/env ]] || { rm -rf "$was"; echo "Settings, keys and certificates are now in $etc"; }
if [[ -n ${moved:-} && -d $app/.git ]]; then
	echo "All the code is now in $app. The folder $moved is no longer used."
fi
echo "Done. Next steps are in $app/deploy/README.md"
