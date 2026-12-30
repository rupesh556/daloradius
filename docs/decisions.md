# Decisions

These replace the matching parts of `original-spec.md`.

## Login

- Users type their username and password in the phone's own Wi-Fi settings
  (WPA2-Enterprise, 802.1X). There is no captive portal page.
- Access needs all of: correct username and password, a registered MAC address,
  and an active account. A correct password alone is not enough.
- The admin adds each user's MAC address beforehand. There is no
  approve/disapprove step.
- One RADIUS server. The owner decided on 2026-12-30 not to set up a second one. 
- One application (the owner, 2026-12-30): the panel, Wi-Fi login, site blocking and
  background work run in one process (`backend/app/run.py`), and System health shows
  them as one line, "Wi-Fi Manager". New features go inside it. The price: a crash of
  the whole process stops all of them until systemd starts it again, seconds later.
  The software still supports it (`deploy/README.md`, section 3).

## Roles

Admin, Operator, Read-only and User. There is no Super Admin; Admin holds all
permissions.

## Users

- Each user has a team, department and description.
- Admin and Operator can view a user's current Wi-Fi password. It is hidden
  until the eye button is pressed, and each view is written to the audit log.
- Users can be exported to Excel. Only Admin can include the Wi-Fi passwords, and
  that download is written to the audit log.
- So Wi-Fi passwords must be stored encrypted but recoverable. Admin panel
  passwords are separate, hashed with Argon2id, and never shown.

## Removed on 2026-12-28

The owner removed site control (blocking and listing sites) and speed plans with
data limits. Data used is still counted and shown. Blocking an app by its Aruba
(AppRF) name had failed on the real access points, and no Wi-Fi traffic may pass
through a machine of ours. `original-spec.md` and `ui-preview/` still show both
features, as the first design.

## Site blocking, brought back on 2026-12-30

- The owner asked for sites to be blocked per user from the panel again. In the user's
  details, Blocked sites holds a list of known apps and any other site by name.
- Aruba sends only DNS (the question "what is the address of this site?") of the Wi-Fi role
  to our server, which refuses names blocked for that user (`backend/app/sites.py`). Other
  traffic does not pass through our server.
- The owner wants to see what each user opens and for how long, and to block it from there
  (2026-12-30). So the Site block page shows only what the user really opened, with a Block
  button beside each line. There is no ready list of apps and no box to type a site.
  Saved are the app or main site and the 5 minutes it was asked for in, for 30 days, never the
  full name, page or search. Nothing is saved about guests. Admin and Operator can see it.
  The time is an estimate from DNS questions, and data per site cannot be known this way.
- Data analytics shows the data used by everyone or one user in any time. For that, data used
  is also kept in parts of 10 minutes (`usage_parts`), from the version that brought this page.
- The same idea was tried on the real access points on 2026-12-28. The owner reported that it
  did not block, and the cause was never found. So System health now shows whether lookups
  arrive, and from whom. **It has not worked on the real network yet.**
- Sending all traffic of the test Wi-Fi through the server was raised by the owner the same
  day as a question. It is not built.

## Stack and hosting

Python (FastAPI), PostgreSQL, React with TypeScript, and Apache2 for the panel, on
the office's own servers. The RADIUS server is our own, not FreeRADIUS (the owner's
choice, 2026-12-25).

All code runs from one folder, `/opt/wifi-manager`, with the settings and keys in its
`config` folder, which git ignores (the owner's choice, 2026-12-30).

The software is one Ubuntu service, `wifi-manager` (the owner's choice, 2026-12-30). Its parts
stay separate processes inside it (`backend/app/run.py`), so a fault in the panel does not stop
Wi-Fi login. Apache2 and PostgreSQL stay Ubuntu's own services.

## Network facts

- Access points: AP-225, version 6.5.4.10 (from the spec).
- Aruba Instant with a Virtual Controller, no separate controller box (seen on
  the login page).
- AppRF visibility is off (reported by the owner). Leave it off until a test
  after office hours, with a config backup taken first.

## Guests

- A voucher is a username and password typed in the phone's Wi-Fi settings, like
  any other login. The guest's MAC is not known beforehand, so the first phone
  that logs in is tied to the voucher and others are refused. Its time starts at
  that first login. This is the one exception to adding the MAC beforehand.

## How it is built

- Our RADIUS server (`backend/app/radius/`) checks the password, MAC, status
  and expiry. It does not depend on the panel or Apache2. It accepts one
  method only, PEAP with MSCHAPv2, over TLS 1.2. OpenSSL does the encryption.
- Being our own, it has not had years of public testing as FreeRADIUS has. So
  only the access points may reach its ports (firewall), and the lab checklist
  with real Android, iPhone and Windows devices matters more.
- A lost server is installed again from this repository and starts empty. Office data
  is never kept in the repository.
- A second RADIUS server, if ever set up, reads its own copy of the database. If the main one is
  down, logins go on and records are kept on disk until it returns.
- Disconnect counts as done only when Aruba confirms it.

## Built and tested

The owner asked on 2026-12-25 for all phases to be built without separate
approvals. "Tested" means on a development machine, not on the office network.

| Phase | Work | Tested with |
|---|---|---|
| 0 | Lab test on Aruba | Started: the owner reports that a real Android phone connected. The rest of the checklist is open |
| 1 | Admin login with 2FA, roles, audit log | Automatic tests and a real browser |
| 2 | Users, MAC addresses, Excel import | Automatic tests; adding users in a browser |
| 3 | Wi-Fi login, two RADIUS servers, live sessions | Our own RADIUS server with a separate phone login program (eapol_test), and forged packets; main database stopped |
| 4 | Expiry | Automatic tests with a simulated access point |
| 5 | Guest vouchers and the user's own page | Simulated phone, real browser |
| 6 | Reports and alerts | Automatic tests. Alerts show in the panel only; alert emails were removed at the owner's request on 2026-12-30 |
| 8 | Backup, security and load | Backup restored and checked; server rebuilt from a recovery file; 300 logins, 25 at once, in about 6 seconds |

On 2026-12-30 the owner turned off the automatic nightly backup, and had backups taken
out of the panel. The same day the owner had the recovery file (`deploy/recover.sh`)
removed, and then the copy that an upgrade made first. The software makes no backups.

Panel design (the owner, 2026-12-30): dark menu in three groups with orange as the only
accent. The Users page is a list with the details beside it. The owner tried
a table with filters as well and dropped it the same day.
The Settings page holds the Admin accounts (called Panel accounts at first) and System
health. An account's full name and username can be corrected there. The Activity page joins
Alerts, Wi-Fi logins and the Audit log. Live
sessions is gone too: the Overview lists everyone on the Wi-Fi. Day and night
mode: a button in the header, and on the sign-in page a lamp whose cord is pulled down. The
choice stays in that browser; until one is made, the computer's own setting is used.

The Admin role can remove alerts and Wi-Fi logins from the Activity page, one or all. The
owner wants them deleted from the database as well (2026-12-30), and had the
Login history and Admin activity reports removed (also from the Master report). The audit log keeps who removed how many and cannot be removed itself. What is
not removed goes after 180 days, except the audit log.

No command to reset a forgotten Admin password (the owner, 2026-12-30): another Admin
changes it in Settings, or `create-admin` on the server makes a new Admin.

## Still open

- Security type and RADIUS settings of the current office network.
- Every item in the lab checklist in `deploy/README.md`.
- Written notice to users that connections, data used, and the sites and apps opened with
  their times are recorded.

## Future tasks

Put off by the owner. Do not build them until asked.

- **PostgreSQL on a separate server** (added 2026-12-30). If the Wi-Fi Manager server
  crashes, a new one with the old `config` folder would join the same database, with
  nothing lost. Needed: let `install.sh` use a database on another machine instead of
  installing its own; a way to bring the old `config` folder to the new server; an
  encrypted connection; and a backup of the database server itself.
