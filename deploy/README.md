# Setting up

Ubuntu Server 24.04 on the office's own machines.

| Machine | Command | Holds |
|---|---|---|
| Main server | `deploy/install.sh main` | Panel, database, worker, RADIUS server 1 |
| Second server | `deploy/install.sh radius2` | RADIUS server 2 and a live copy of the database |
| Main (optional) | `deploy/install.sh sites` | Site control by name. No Wi-Fi traffic passes through it |
| Gateway (optional) | `deploy/install.sh gateway` | Site control with data. Wi-Fi internet traffic must pass through it |

Start with the main server and one test access point or SSID. Do not change the
office's working Wi-Fi until the lab checklist below has passed.

## 1. Main server

```bash
sudo WM_NAME=wifi.office.local deploy/install.sh main
```

Then make the first Admin account. It asks for a password, and the first sign-in
sets up 2FA:

```bash
sudo bash -c 'set -a; . /etc/wifi-manager/env; cd /opt/wifi-manager/backend && ../venv/bin/python -m app.cli create-admin rupesh --name "Office Admin"'
```

- Point the name to the server in the office DNS, and edit the allowed networks
  in `/etc/apache2/sites-available/wifi-manager.conf`. Leave guest Wi-Fi out.
- The panel certificate is self-signed. Replace `/etc/wifi-manager/tls/panel.*`
  with one that office computers trust.
- **Make a recovery file** (see "New server after a crash" below), then delete
  `/etc/wifi-manager/radius/wifi-ca.key` from the server. Phones need only
  `/etc/wifi-manager/radius/wifi-ca.pem`.
- Close everything else with the firewall. Replace the network with the office's:
  ```bash
  sudo ufw allow OpenSSH && sudo ufw allow from 192.168.1.0/24 to any port 80,443 proto tcp && sudo ufw allow from 192.168.1.0/24 to any port 1812,1813 proto udp && sudo ufw enable
  ```
- Never forward the panel's ports from the internet router. Use a VPN from outside.

## 2. Aruba Instant

**Not tested on the real AP-225 yet.** The names below may differ in 6.5.4.10.
Take a config backup first and work after office hours.

1. In the panel, open System health and add the virtual controller's IP address
   with a long shared secret. The RADIUS servers use it within a few seconds.
2. In Aruba Instant, add both servers as external RADIUS servers: authentication
   port 1812, accounting port 1813, the same shared secret, and RFC 3576
   (disconnect) enabled.
3. Turn on Dynamic RADIUS Proxy, so requests come from the one address added in
   step 1. Otherwise add every access point's address.
4. Make a **test** SSID: WPA2-Enterprise, both RADIUS servers, accounting on with
   the shortest interval offered.
5. For each speed plan, make a role with the exact name shown in the panel
   (`wifi-10m`, `wifi-20m`, `wifi-50m`) and its per-user bandwidth limit. Aruba's
   own documentation gives this form, in Kbps:
   ```
   wlan access-rule wifi-10m
     bandwidth-limit peruser downstream 10240
     bandwidth-limit peruser upstream 10240
   ```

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
- [ ] Each speed plan gives the right speed in a speed test
- [ ] The phone's IP address appears in Live sessions (site control needs it)
- [ ] With RADIUS server 1 off, a phone still connects through server 2
- [ ] Android, iPhone and Windows all connect

## 3. Second RADIUS server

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
- In `/etc/wifi-manager/env`, set
  `RADIUS_SERVERS="RADIUS server 1=127.0.0.1:1812,RADIUS server 2=192.168.1.22:1812"`
  and restart `wifi-worker`.

On the second server, install PostgreSQL 16, stop it, empty its data folder and
copy the database:

```bash
sudo -u postgres pg_basebackup -h 192.168.1.21 -U wifi_replica -D /var/lib/postgresql/16/main -R -X stream -W
```

Copy over `/etc/wifi-manager/env` and the files `wifi-server.key`,
`wifi-server.pem` and `wifi-ca.pem` in `/etc/wifi-manager/radius`, to the same
places. In its `env`:

- `DATABASE_URL`: the main server's address in place of `127.0.0.1`
- `RADIUS_READ_DATABASE_URL`: the same as the main server's `DATABASE_URL`, so it
  reads its own copy
- `RADIUS_STATUS_FROM`: the main server's address

Then run `deploy/install.sh radius2`. If the main server stops, logins continue
from the copy and records wait on disk until it is back. The panel does not work
during that time.

## 4. Site control

There are two ways. Way A is the one chosen for this office.

### Way A: by name, on the main server

No Wi-Fi traffic passes through the server. Aruba sends it only the question
"what is the address of this site?" (DNS), and it gives no answer for a site that
is blocked for that user. It shows which sites were opened and a rough time, but
not the data used on each site.

1. On the main server run `sudo deploy/install.sh sites`. It finds the DNS server
   to ask; to choose another, `sudo WM_DNS=ADDRESS deploy/install.sh sites`.
   Any firewall must allow UDP and TCP 53 from the Wi-Fi network to the server.
2. Test it before touching Aruba: `nslookup google.com SERVER-ADDRESS`.
3. On Aruba, in the role of **the test Wi-Fi only**, add at the top: Access control,
   Network, dns, Destination-NAT, IP `SERVER-ADDRESS`, port `53`, to all
   destinations. Keep "Allow any" last. Add Deny for custom TCP 853, which is the
   phone's own private DNS.
4. The panel must know the phone's address: Live sessions must show it.

If a blocked site still opens, `sudo deploy/check-sites.sh` finds where it goes wrong.

If the server stops, this Wi-Fi cannot open sites until the Aruba rule is
removed. **Always remove the Aruba rule first**, then
`sudo systemctl disable --now wifi-gateway` to turn it off. A VPN or an app that
uses its own hidden DNS can get around it.
After a rebuild on a new server, run `install.sh sites` again.

### Way B: all traffic through a Linux gateway

The gateway needs two network ports: one to the Wi-Fi network, one to the
internet router. It must see each phone's own IP address, so Aruba must bridge
the Wi-Fi to a VLAN and not use its own address translation, and phones must use
the gateway as their router.

1. Copy `/etc/wifi-manager/env` from the main server and change `DATABASE_URL` to
   its address. Allow the gateway in the main server's `pg_hba.conf`.
2. Run `deploy/install.sh gateway`.
3. Set the port names in `deploy/nftables-gateway.conf`, load it, test, then save
   it as `/etc/nftables.conf`.
4. Turn IPv6 off on this Wi-Fi network. IPv6 traffic is not counted.

If this machine stops, Wi-Fi internet stops. Keep a plan to route around it.
It works by site name: it cannot see inside a VPN, and shared services (for
example one company's many apps) can look alike. Tell users in writing that site
names, time and data are recorded.

## Daily work

- **Upgrade:** `git pull`, then the same `install.sh` command again. A read-only
  deploy key (GitHub: repository Settings, Deploy keys) lets the server pull while
  the repository stays private.
- **Backups:** made every night, encrypted, and proven by restoring into a test
  database. Copy `/var/lib/wifi-manager/backups` to another machine.
- **Go back to an earlier backup on this server:**
  ```bash
  sudo deploy/recover.sh data /var/lib/wifi-manager/backups/FILE
  ```
- **Admin lost the phone and recovery codes:** `app.cli reset-2fa USERNAME`, run
  like `create-admin` above.
- **Logs:** `journalctl -u wifi-panel -u wifi-worker -u wifi-radius`

## New server after a crash

The repository holds the program, not the office's data. The recovery file holds
the rest: settings and keys, certificates and the whole database, locked with a
password you choose. Make a new one after every settings change, and copy it to
another computer or a pen drive:

```bash
sudo deploy/recover.sh save ~/wifi-recovery.gpg
```

Without this file **and** its password, users and Wi-Fi passwords cannot be
brought back. Never put the file in the repository.

On the new Ubuntu 24.04 server, get the repository, copy the file to it, then:

```bash
sudo deploy/recover.sh server ~/wifi-recovery.gpg
```

If you also saved a newer nightly backup, bring it in afterwards with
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
