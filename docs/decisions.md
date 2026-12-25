# Decisions

These replace the matching parts of `original-spec.md`.

## Login

- Users type their username and password in the phone's own Wi-Fi settings
  (WPA2-Enterprise, 802.1X). There is no captive portal page.
- Access needs all of: correct username and password, a registered MAC address,
  and an active account. A correct password alone is not enough.
- The admin adds each user's MAC address beforehand. There is no
  approve/disapprove step.
- Two RADIUS servers, primary and backup.

## Roles

Admin, Operator, Read-only and User. There is no Super Admin; Admin holds all
permissions.

## Users

- Each user has a team, department and description.
- Admin and Operator can view a user's current Wi-Fi password. It is hidden
  until the eye button is pressed, and each view is written to the audit log.
- So Wi-Fi passwords must be stored encrypted but recoverable. Admin panel
  passwords are separate, hashed with Argon2id, and never shown.

## Site control

- Per user: sites and apps used, active time, and internet used.
- A site can be blocked for one user without affecting others. No categories.
- Nothing is installed on users' phones.
- Active time counts only minutes with real traffic. It is an estimate, less
  exact for chat apps, and cannot see mobile data or traffic inside a VPN.
- No collection of search terms, messages or page contents, and no TLS
  interception.

## Stack and hosting

Python (FastAPI), PostgreSQL, FreeRADIUS, React with TypeScript, and Apache2 for
the panel, on the office's own servers.

## Network facts

- Access points: AP-225, version 6.5.4.10 (from the spec).
- Aruba Instant with a Virtual Controller, no separate controller box (seen on
  the login page).
- AppRF visibility is off (reported by the owner). Leave it off until a test
  after office hours, with a config backup taken first.

## Still open

- Number of access points.
- Security type and RADIUS settings of the current office network.
- Whether AppRF's per-app data can reach this software. If not, a Linux machine
  in the traffic path may be needed.
- Per-user speed limits and disconnect on this Aruba version need a lab test.

## Phases

Each phase starts only after the owner approves it.

| Phase | Work | Status |
|---|---|---|
| 0 | Lab test on Aruba: login, MAC check, disconnect, speed | Not started |
| 1 | Database, admin login with 2FA, roles, audit log | Not approved yet |
| 2 | Users, MAC addresses, Excel import | |
| 3 | Real Wi-Fi login, two RADIUS servers, live sessions | |
| 4 | Expiry, data and speed limits | |
| 5 | Guest vouchers and the user's own page | |
| 6 | Reports and alerts | |
| 7 | Site control | |
| 8 | Backup, security and load testing | |
