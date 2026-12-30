#!/bin/bash
# Bring the whole system back on a new server. Run as root from /opt/wifi-manager.
#   deploy/recover.sh save FILE      make the recovery file: settings, keys, certificates and database
#   deploy/recover.sh server FILE    build a new, empty server from it
#   deploy/recover.sh data BACKUP    replace the data on this server with a nightly backup
set -euo pipefail
umask 077
what=${1:-}; file=${2:-}
[[ $what =~ ^(save|server|data)$ && $file ]] || { sed -n '3,5p' "$0"; exit 1; }
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
file=$(realpath "$file"); here=$(cd "$(dirname "$0")" && pwd); app=/opt/wifi-manager; etc=$app/config
all=(wifi-panel wifi-worker wifi-radius)
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT

cli() { (set -a; . $etc/env; set +a; cd $app/backend; runuser -u wifi-manager -- "$app/venv/bin/python" -m app.cli "$@"); }
lock() { gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-fd 3 "$@" 3<<< "$pw"; }

load_data() {  # restore one encrypted database backup
	install -d -m 700 -o wifi-manager -g wifi-manager "$t/d"; chmod 711 "$t"
	install -m 600 -o wifi-manager "$1" "$t/d/db.gpg"
	cli check-backup "$t/d/db.gpg"  # read it fully before anything is replaced
	systemctl stop "${all[@]}"
	cli restore "$t/d/db.gpg" --into wifi <<< wifi
	(set -a; . $etc/env; cd $app/backend; "$app/venv/bin/alembic" upgrade head)
	systemctl start "${all[@]}"
}

ask() {
	if [[ -t 0 ]]; then read -rsp "$1: " pw; echo; else read -r pw; fi
}

case $what in
save)
	ask "Choose a password for this file (12 or more characters)"; one=$pw
	[[ ${#one} -ge 12 ]] || { echo "The password needs 12 or more characters"; exit 1; }
	[[ ! -t 0 ]] || { ask "Type it again"; [[ $pw == "$one" ]] || { echo "The two passwords are different"; exit 1; }; }
	cli backup || { echo "The database backup failed. See System health in the panel."; exit 1; }
	db=$(ls -1 /var/lib/wifi-manager/backups/wifi-*.dump.gpg | tail -1)
	install -d "$t/k"; cp -a $etc "$t/k/etc"; cp "$db" "$t/k/db.gpg"
	cp /etc/apache2/sites-available/wifi-manager.conf "$t/k/apache.conf"
	tar -C "$t/k" -cf "$t/k.tar" .
	lock --symmetric --cipher-algo AES256 -o "$t/out.gpg" "$t/k.tar"
	lock --decrypt "$t/out.gpg" | cmp - "$t/k.tar"
	install -m 600 "$t/out.gpg" "$file"; [[ -z ${SUDO_UID:-} ]] || chown "$SUDO_UID:$SUDO_GID" "$file"
	echo "Saved and checked: $file. Copy it to another computer or a pen drive, and remember its password." ;;
server)
	[[ ! -e $etc/env && ! -e /etc/wifi-manager/env ]] || { echo "This server is already set up ($etc/env exists). To replace only its data, use: $0 data BACKUP"; exit 1; }
	[[ -r $file ]] || { echo "Cannot read $file"; exit 1; }
	command -v gpg >/dev/null || { apt-get update -q; apt-get install -y -q gnupg; }
	ask "Password of the recovery file"
	lock --decrypt -o "$t/k.tar" "$file" || { echo "Wrong password, or the file is damaged. Nothing was changed."; exit 1; }
	mkdir "$t/k"; tar -C "$t/k" --no-same-owner -xf "$t/k.tar"
	id wifi-manager &>/dev/null || useradd --system --home /var/lib/wifi-manager --shell /usr/sbin/nologin wifi-manager
	chown -R root:root "$t/k/etc"; rm -rf "$t/new"; cp -a "$t/k/etc" "$t/new"
	install -d -m 750 -g wifi-manager $etc; cp -a "$t/new/." $etc/
	chgrp wifi-manager $etc $etc/env $etc/radius $etc/radius/wifi-server.key
	install -d -m 755 /etc/apache2/sites-available
	install -m 644 "$t/k/apache.conf" /etc/apache2/sites-available/wifi-manager.conf
	bash "$here/install.sh" main
	load_data "$t/k/db.gpg"
	echo "The server is back. Its addresses: $(hostname -I)"
	echo "If this is not the old server's address, change it in Aruba's RADIUS server settings." ;;
data)
	[[ -r $file ]] || { echo "Cannot read $file"; exit 1; }
	read -rp "This replaces all users, records and settings in the panel with the backup. Type YES to go on: " yes
	[[ $yes == YES ]] || { echo "Nothing was changed"; exit 1; }
	load_data "$file"
	echo "The data is back as it was in this backup" ;;
esac
