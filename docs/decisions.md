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
- No Wi-Fi traffic may pass through a machine of ours. Apps such as WhatsApp,
  Instagram, Facebook and YouTube are to be blocked per user on Aruba itself: a
  role there denies the app, and our RADIUS server puts the user in that role.
  Aruba's Instant 6.4 guide describes these rules, leaves only IAP-104/105, 134/135,
  175 and RAP-3WN out, and allows 32 roles. Not yet tried on our access points.
  The Linux gateway code stays unused until that test.
- Number of access points.
- Security type and RADIUS settings of the current office network.
- Every item in the lab checklist in `deploy/README.md`.
- Which machine becomes the site control gateway, and the second server.
- Written notice to users that site names, time and data are recorded.
