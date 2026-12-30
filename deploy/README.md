# Setting up

Ubuntu Server 24.04 on the office's own machines.

| Machine | Command | Holds |
|---|---|---|
| Main server | `deploy/install.sh main` | Panel, database, worker, RADIUS server 1 |
| Second server | `deploy/install.sh radius2` | RADIUS server 2 and a live copy of the database |

Start with the main server and one test access point or SSID. Do not change the
office's working Wi-Fi until the lab checklist below has passed.

## 1. Main server

All the code lives in one place, `/opt/wifi-manager`. It is downloaded there, runs
from there and is updated there. The settings are in its `config` folder:

```bash
sudo git clone https://github.com/rupesh556/daloradius.git /opt/wifi-manager
```
```bash
sudo WM_NAME=wifi.office.local /opt/wifi-manager/deploy/install.sh main
```

An update never touches these:

| Place | Holds |
|---|---|
| `/opt/wifi-manager/config` | Settings, keys and certificates. Secret, and ignored by git |
| `/var/lib/wifi-manager` | Backups, and events waiting for the database |
| PostgreSQL | Users, devices, sessions and logs |
| `/etc/apache2/sites-available/wifi-manager.conf` | Panel's web address and allowed networks |
| `/etc/systemd/system/wifi-*.service` | How Ubuntu starts the three services |

Then make the first Admin account. It asks for a password, and the first sign-in
sets up 2FA:

```bash
sudo bash -c 'set -a; . /opt/wifi-manager/config/env; cd /opt/wifi-manager/backend && ../venv/bin/python -m app.cli create-admin rupesh --name "Office Admin"'
```

- Point the name to the server in the office DNS, and edit the allowed networks
  in `/etc/apache2/sites-available/wifi-manager.conf`. Leave guest Wi-Fi out.
- The panel certificate is self-signed. Replace `/opt/wifi-manager/config/tls/panel.*`
  with one that office computers trust.
- **Make a recovery file** (see "New server after a crash" below), then delete
  `/opt/wifi-manager/config/radius/wifi-ca.key` from the server. Phones need only
  `/opt/wifi-manager/config/radius/wifi-ca.pem`.
- Close everything else with the firewall. Replace the network with the office's:
  ```bash
  sudo ufw allow OpenSSH && sudo ufw allow from 192.168.1.0/24 to any port 80,443 proto tcp && sudo ufw allow from 192.168.1.0/24 to any port 1812,1813 proto udp && sudo ufw enable
  ```
- Never forward the panel's ports from the internet router. Use a VPN from outside.

## 2. Aruba Instant

**Not tested on the real AP-225 yet.** The names below may differ in 6.5.4.10.
Take a config backup first and work after office hours.

1. In the panel, open System health and add the virtual controller's IP address
   with a long shared secret. The RADIUS server uses it within a few seconds.
2. In Aruba Instant, add the server as an external RADIUS server: authentication
   port 1812, accounting port 1813, the same shared secret, and RFC 3576
   (disconnect) enabled.
3. Turn on Dynamic RADIUS Proxy, so requests come from the one address added in
   step 1. Otherwise add every access point's address.
4. Make a **test** SSID: WPA2-Enterprise, our RADIUS server, accounting on with
   the shortest interval offered.

### Phone settings

The certificate can be downloaded from Help desk in the panel.

EAP method PEAP, phase 2 MSCHAPV2, CA certificate `wifi-ca.pem`, domain the name
given at install, and the user's username and password. The phone must use its
device MAC, not a random one, for this network. Installing the CA certificate is
what stops a fake access point from collecting passwords, so do not choose "Do
not validate".

### Lab checklist

- [ ] Right username, password and MAC connect
- [ ] Wrong password, and the right password on another phone, are refused
- [ ] The MAC reaches the panel correctly (Users, Manage, Last seen)
- [ ] Live sessions shows the phone, and its data grows
- [ ] Disconnect in the panel really disconnects the phone
- [ ] Blocking a user disconnects them and keeps them out
- [ ] The phone's IP address appears in Live sessions
- [ ] Android, iPhone and Windows all connect

## 3. Second RADIUS server (optional)

The owner decided on 2026-12-30 not to set one up. While the only server is off, nobody
can log in to the Wi-Fi, so keep the recovery file current. If a second one is wanted later:

On the main server (replace the addresses and password):

```bash
sudo -u postgres createuser --replication --pwprompt wifi_replica
```

- In `/etc/postgresql/16/main/postgresql.conf` set
  `listen_addresses = 'localhost,192.168.1.21'`.
- In `pg_hba.conf`, add these two lines, then restart PostgreSQL:
  ```
  hostssl wifi        wifi         192.168.1.22/32 scram-sha-256
  hostssl replication wifi_replica 192.168.1.22/32 scram-sha-256
  ```
- In `/opt/wifi-manager/config/env`, set
  `RADIUS_SERVERS="RADIUS server 1=127.0.0.1:1812,RADIUS server 2=192.168.1.22:1812"`
  and restart `wifi-worker`.

On the second server, install PostgreSQL 16, stop it, empty its data folder and
copy the database:

```bash
sudo -u postgres pg_basebackup -h 192.168.1.21 -U wifi_replica -D /var/lib/postgresql/16/main -R -X stream -W
```

Copy over `/opt/wifi-manager/config/env` and the files `wifi-server.key`,
`wifi-server.pem` and `wifi-ca.pem` in `/opt/wifi-manager/config/radius`, to the same
places. In its `env`:

- `DATABASE_URL`: the main server's address in place of `127.0.0.1`
- `RADIUS_READ_DATABASE_URL`: the same as the main server's `DATABASE_URL`, so it
  reads its own copy
- `RADIUS_STATUS_FROM`: the main server's address

Then clone the code to `/opt/wifi-manager` as above and run
`sudo /opt/wifi-manager/deploy/install.sh radius2`. If the main server stops, logins continue
from the copy and records wait on disk until it is back. The panel does not work
during that time.

## Daily work

- **Never delete `/opt/wifi-manager`** to install again: the keys in `config` go with
  it, and without them saved Wi-Fi passwords cannot be read. Make a recovery file first.
- **Upgrade:** `sudo /opt/wifi-manager/deploy/update.sh`. If the
  database has to change, a checked backup is made first. A read-only
  deploy key (GitHub: repository Settings, Deploy keys) lets the server pull while
  the repository stays private.
- **Backups:** none is made automatically (the owner's choice, 2026-12-30). Make one
  with the button in System health; an upgrade that changes the database and
  `recover.sh save` also make one. Each is encrypted, and proven by restoring it into
  a test database. The last 14 are kept in `/var/lib/wifi-manager/backups`.
- **Go back to an earlier backup on this server:**
  ```bash
  sudo /opt/wifi-manager/deploy/recover.sh data /var/lib/wifi-manager/backups/FILE
  ```
- **Admin lost the phone and recovery codes:** `app.cli reset-2fa USERNAME`, run
  like `create-admin` above.
- **Renew the Wi-Fi certificate:** it lasts a little over two years, and the panel
  warns 60 days before. Phones that have the installed certificate need no change.
  ```bash
  sudo /opt/wifi-manager/deploy/make-certs.sh /opt/wifi-manager/config/radius wifi.office.local renew && sudo systemctl restart wifi-radius
  ```
- **Logs:** `journalctl -u wifi-panel -u wifi-worker -u wifi-radius`

## New server after a crash

The repository holds the program, not the office's data. The recovery file holds
the rest: settings and keys, certificates and the whole database, locked with a
password you choose. Make a new one after every settings
change and after adding users, because no backup is made automatically, and copy it to
another computer or a pen drive:

```bash
sudo /opt/wifi-manager/deploy/recover.sh save ~/wifi-recovery.gpg
```

Without this file **and** its password, users and Wi-Fi passwords cannot be
brought back. Never put the file in the repository.

On the new Ubuntu 24.04 server, clone the code to `/opt/wifi-manager` (see "Main
server" above), copy the file to the server, then:

```bash
sudo /opt/wifi-manager/deploy/recover.sh server ~/wifi-recovery.gpg
```

If you also saved a newer backup, bring it in afterwards with
`recover.sh data FILE`. Give the new server the **old server's IP address** and
Aruba needs no change. With another address, change it in Aruba's RADIUS server
settings. Phones need no change either way.

## Development

```bash
cd backend && pip install -r requirements-dev.txt && pytest
```

```bash
cd frontend && npm ci && npm run build
```

`requirements.lock` holds the exact tested versions that servers install. After
changing it, run `pip-audit -r requirements.lock`.

Building needs Node 22, which Ubuntu 24.04 does not have, so `frontend/dist` is
kept in the repository. Build and commit it after every change to the panel.

Tests need PostgreSQL, and wipe the database in `TEST_DATABASE_URL`. The login
tests also need the `eapoltest` package, a phone's Wi-Fi login on its own.
