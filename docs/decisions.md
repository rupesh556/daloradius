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
- Users can be exported to Excel. Only Admin can include the Wi-Fi passwords, and
  that download is written to the audit log.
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

Python (FastAPI), PostgreSQL, React with TypeScript, and Apache2 for the panel, on
the office's own servers. The RADIUS server is our own, not FreeRADIUS (the owner's
choice, 2026-12-25).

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

- Our RADIUS server (`backend/app/radius/`) checks the password, MAC, status,
  expiry and limits. It does not depend on the panel or Apache2. It accepts one
  method only, PEAP with MSCHAPv2, over TLS 1.2. OpenSSL does the encryption.
- Being our own, it has not had years of public testing as FreeRADIUS has. So
  only the access points may reach its ports (firewall), and the lab checklist
  with real Android, iPhone and Windows devices matters more.
- A lost server is rebuilt from this repository and one locked recovery file
  (`deploy/recover.sh`). Office data is never kept in the repository.
- The second RADIUS server reads its own copy of the database. If the main one is
  down, logins go on and records are kept on disk until it returns.
- Speed: this software sends an Aruba role name. Aruba applies the speed.
- Data limits depend on Aruba's usage reports, so a user can go a little over.
- Disconnect counts as done only when Aruba confirms it.
- No Wi-Fi traffic may pass through a machine of ours.
- Blocking an app by its Aruba (AppRF) name failed on the real access points on
  2026-12-26: YouTube kept working while most traffic was shown as "incomplete".
- So site control works by name: Aruba redirects only DNS of the Wi-Fi role to the
  main server, which refuses names blocked for that user. Data per site is unknown.
  Not yet tried on the real access points. The Linux gateway stays as an option.

## Built and tested

The owner asked on 2026-12-25 for all phases to be built without separate
approvals. "Tested" means on a development machine, not on the office network.

| Phase | Work | Tested with |
|---|---|---|
| 0 | Lab test on Aruba | Started: the owner reports that a real Android phone connected. The rest of the checklist is open |
| 1 | Admin login with 2FA, roles, audit log | Automatic tests and a real browser |
| 2 | Users, MAC addresses, Excel import | Automatic tests; adding users in a browser |
| 3 | Wi-Fi login, two RADIUS servers, live sessions | Our own RADIUS server with a separate phone login program (eapol_test), and forged packets; main database stopped |
| 4 | Expiry, data and speed limits | Automatic tests with a simulated access point. **Actual speed not tested** |
| 5 | Guest vouchers and the user's own page | Simulated phone, real browser |
| 6 | Reports and alerts | Automatic tests. Alert email not tested with a real mail server |
| 7 | Site control | By name: real DNS lookups on a development machine. Gateway: Linux traffic between virtual machines. Neither with real apps or phones |
| 8 | Backup, security and load | Backup restored and checked; server rebuilt from a recovery file; 300 logins, 25 at once, in about 6 seconds |

## Still open

- Security type and RADIUS settings of the current office network.
- Every item in the lab checklist in `deploy/README.md`.
- Which machine becomes the second server.
- Written notice to users that site names, time and data are recorded.
