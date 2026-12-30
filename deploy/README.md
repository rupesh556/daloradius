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
| `/etc/systemd/system/wifi-manager.service` | How Ubuntu starts the software |

Then make the first Admin account. It asks for a password, and the first sign-in
sets up 2FA:

```bash
sudo bash -c 'set -a; . /opt/wifi-manager/config/env; cd /opt/wifi-manager/backend && ../venv/bin/python -m app.cli create-admin rupesh --name "Office Admin"'
```

- Point the name to the server in the office DNS, and edit the allowed networks
  in `/etc/apache2/sites-available/wifi-manager.conf`. Leave guest Wi-Fi out.
- The panel certificate is self-signed. Replace `/opt/wifi-manager/config/tls/panel.*`
  with one that office computers trust.
- Copy `/opt/wifi-manager/config/radius/wifi-ca.key` to a safe place outside the
  server (it is needed to renew the certificate), then delete it from the server. Phones need only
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

### Blocking sites

**Not proven on the real access points yet.** Try it on the test Wi-Fi with one phone.
In the panel, block a site in the user's details (Users, Change blocked sites). For it to
work, Aruba must send the Wi-Fi's DNS lookups to this server:

1. Open port 53 on the server for the Wi-Fi network, UDP and TCP:
   ```bash
   sudo ufw allow from 192.168.0.0/16 to any port 53
   ```
2. From an office computer, `nslookup google.com SERVER-ADDRESS` must give an address. If it
   does not, stop here: with the next step the Wi-Fi could not open any site.
3. In Aruba, in the role of **the test Wi-Fi only**, add these rules at the top, in this order,
   and keep "Allow any" last:

   | Rule | Service | Action | Destination |
   |---|---|---|---|
   | 1 | Network, dns | Destination-NAT, IP `SERVER-ADDRESS`, port 53 | all destinations |
   | 2 | Network, custom, TCP 853 (the phone's private DNS) | Deny | all destinations |

4. Turn Private DNS off on the test phone, and mobile data and VPN too. Reconnect it.

System health, Site blocking tells what is wrong if a blocked site still opens:

| It shows | Meaning |
|---|---|
| Unknown | This part is not running: `journalctl -u wifi-manager -n 50` |
| No lookups from the Wi-Fi | Aruba rule 1, the server's firewall, or a private DNS on the phone |
| Lookups from unknown addresses only | Aruba sends them with its own address, or accounting is off, so the server cannot tell who is asking |
| Lookups from connected users | This part works. Close the app on the phone and open it again |

If lookups arrive but some phones get around it, their DNS may be a public one, which
newer Android phones also ask over HTTPS. Add rules under rule 1 that deny everything to
`8.8.8.8`, `8.8.4.4`, `1.1.1.1` and `1.0.0.1`.

- While the server is off, this Wi-Fi cannot open sites. To get it back, delete rule 1 in Aruba.
  A second DNS server would not help: Aruba sends every lookup to the address in the rule.
- A VPN, mobile data, or an app that knows its servers' addresses can get around it.
- `install.sh` finds this server's address and DNS. To choose others:
  `sudo WM_IP=ADDRESS WM_DNS=ADDRESS /opt/wifi-manager/deploy/install.sh main`

## 3. Second RADIUS server (optional)

The owner decided on 2026-12-30 not to set one up. While the only server is off, nobody
can log in to the Wi-Fi. If a second one is wanted later:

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
  and restart `wifi-manager`.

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
  it, and without them saved Wi-Fi passwords cannot be read.
- **Upgrade:** `sudo /opt/wifi-manager/deploy/update.sh`. If the
  database has to change, a checked backup is made first. A read-only
  deploy key (GitHub: repository Settings, Deploy keys) lets the server pull while
  the repository stays private.
- **Backups:** none is made automatically (the owner's choice, 2026-12-30), and the
  panel does not show them. Only an upgrade that changes the database keeps an
  encrypted, checked copy first, in `/var/lib/wifi-manager/backups` (the last 14).
  It opens only with this server's own settings file. To go back to one, stop
  `wifi-manager`, run `app.cli restore FILE --into wifi`
  like `create-admin` above, and start it again. If that way of making a copy fails,
  the upgrade makes a plain one, `before-upgrade-*.dump`, which only root can read
  and PostgreSQL's own `pg_restore` opens.
- **Admin lost the phone and recovery codes:** `app.cli reset-2fa USERNAME`, run
  like `create-admin` above.
- **Renew the Wi-Fi certificate:** it lasts a little over two years, and the panel
  warns 60 days before. Phones that have the installed certificate need no change.
  ```bash
  sudo /opt/wifi-manager/deploy/make-certs.sh /opt/wifi-manager/config/radius wifi.office.local renew && sudo systemctl restart wifi-manager
  ```
- **One service:** everything runs as `wifi-manager`. Use `systemctl status`, `restart` or
  `stop` with that name. Inside it are four parts: panel, worker, RADIUS login and DNS
  for site blocking. If one fails, only that one is started again. Apache2 and PostgreSQL
  are Ubuntu's own services.
- **Logs:** `journalctl -u wifi-manager`

## New server after a crash

The owner had the recovery file removed on 2026-12-30. The repository holds only the
program, so a new server starts empty: install it as in "Main server" above, make the
Admin again, add the access point and import the users again. It makes new keys and
certificates, so the shared secret in Aruba and the certificate on phones change too.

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
