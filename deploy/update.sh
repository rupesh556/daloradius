#!/bin/bash
# Get the newest version from GitHub into /opt/wifi-manager and start it. Run as root.
# The new version is prepared in the folder .next first, while the present one keeps running. If anything goes
# wrong, also after the new one has started, the present version comes back. No copy of the data is made.
set -uo pipefail
{
	[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
	cd "$(dirname "$0")/.." || exit 1
	umask 022; app=$PWD; next=$app/.next; py=venv/bin/python; unit=wifi-manager.service
	[[ -d .git ]] || { echo "This folder was not made with git clone. See deploy/README.md"; exit 1; }
	[[ -e /etc/systemd/system/$unit && -x $py ]] || { echo "The install was never finished. Run: sudo $app/deploy/install.sh main"; exit 1; }
	exec 9< "$app"; flock -n 9 || { echo "Another update is running. Wait for it to end."; exit 1; }
	role=main; if grep -qx 'PARTS=radius' config/env; then role=radius2; fi
	trap '' HUP  # go on if the connection to the server drops
	export PYTHONDONTWRITEBYTECODE=1
	stay() { echo "$1"; echo "NOT UPDATED. Nothing was changed, and the present version keeps running."; rm -rf "$next"; trap - INT TERM; exit 1; }
	# Runs a program of the version in folder $1 with this server's settings.
	with() { local d=$1 v=$2; shift 2; (set -a; . "$app/config/env"; set +a; cd "$d/backend" && "$v" "$@"); }
	trap 'stay "Stopped."' INT TERM

	git fetch -q || stay "The new version could not be fetched from GitHub."
	old=$(git rev-parse HEAD) || stay "The present version could not be read."
	new=$(git rev-parse '@{u}') || stay "The new version could not be found."
	if [[ $old == "$new" ]]; then
		echo "This is already the newest version. Setting it up again."
		trap - INT TERM; exec deploy/install.sh "$role"
	fi
	git merge-base --is-ancestor "$old" "$new" || stay "This server's version is not one from GitHub."
	mine=$(git status --porcelain --untracked-files=no)
	[[ -z $mine ]] || stay "These files were changed on this server, and an update would lose that:
$mine
To drop the changes, run: sudo git -C $app checkout . and then update again."

	echo "1 of 3: Preparing the new version. The present one keeps running."
	rm -rf "$next"; mkdir "$next" || stay "The folder $next could not be made."
	git archive "$new" | tar -x -C "$next" || stay "The new version could not be unpacked. Is the disk full?"
	cp -a venv "$next/venv" || stay "The Python packages could not be copied. Is the disk full?"
	"$next/$py" -m pip install -q --disable-pip-version-check -r "$next/backend/requirements.lock" || stay "The Python packages could not be installed."
	with "$next" "$next/$py" -c 'import app.cli, app.main, app.run' || stay "The new version cannot start."
	pages=$(grep -o 'assets/[^"]*' "$next/frontend/dist/index.html") || stay "The new version has no panel pages."
	for f in $pages; do [[ -s $next/frontend/dist/$f ]] || stay "The new version's panel pages are not complete."; done

	echo "2 of 3: Changing the database, if the new version needs it."
	rev=
	if [[ $role == main ]]; then
		rev=$(with "$app" "$app/$py" -m alembic current 2>/dev/null | awk 'NR==1{print $1}')
		[[ $rev =~ ^[0-9a-z]+$ ]] || stay "The database could not be read."
	fi
	back() {  # the present version again: database, code, packages, service
		trap '' INT TERM
		echo; echo "The new version did not work here. Bringing the previous version back."
		systemctl stop wifi-manager
		if [[ -n $rev ]]; then
			with "$next" "$([[ -d $next/venv ]] && echo "$next/$py" || echo "$app/$py")" -m alembic downgrade "$rev" ||
				echo "The database could not be changed back. The previous version will use it as it is."
		fi
		git reset -q --hard "$old"
		if [[ -d $next/venv.old ]]; then rm -rf venv; mv "$next/venv.old" venv; fi
		cp "deploy/systemd/$unit" /etc/systemd/system/; systemctl daemon-reload; systemctl restart wifi-manager
		if with "$app" "$app/$py" -m app.cli check; then echo "NOT UPDATED. The previous version is running again."
		else echo "NOT UPDATED, and the previous version does not answer either. See: journalctl -u wifi-manager -n 50"; fi
		rm -rf "$next"; exit 1
	}
	trap back INT TERM
	if [[ $role == main ]]; then
		# PostgreSQL makes all of the change or none of it.
		with "$next" "$next/$py" -m alembic upgrade head || { trap - INT TERM; stay "The database could not be changed."; }
	fi

	echo "3 of 3: Starting the new version."
	git merge -q --ff-only "$new" && mv venv "$next/venv.old" && mv "$next/venv" venv || back
	WM_UPDATE=1 deploy/install.sh "$role" || back
	trap - INT TERM
	rm -rf "$next"
	echo "UPDATED to the version of $(git log -1 --format=%cd --date=format:'%d %b %Y, %H:%M')."
	exit 0
}
