# daloradius

Wi-Fi access management for an Aruba Instant (AP-225) office network: users,
allowed devices, internet limits, site control and reports, run from one admin
panel.

This is our own software. It is not the open-source daloRADIUS project.

## Status

All parts are written and tested on a development machine. **Nothing has been
tested on the office's real Aruba access points yet**, so do not move the office
Wi-Fi to it before the lab checklist in `deploy/README.md` passes.

| Folder | What it holds |
|---|---|
| `backend/` | Python: panel API, our own RADIUS server, limits, alerts, reports, backups, site control |
| `frontend/` | Admin panel and the user's own page |
| `deploy/` | Install script, Apache2 and service files. **Setup guide: `deploy/README.md`** |
| `docs/decisions.md` | What has been decided, what is tested and what is open |
| `docs/original-spec.md` | The first written requirements. Where it differs, `decisions.md` wins |
| `ui-preview/` | The first design, with sample data |

## If the server is lost

The code is here, but users, passwords and settings are not, and must not be.
Keep a **recovery file** outside the server: with this repository and that one
file, a new server comes back as it was. See "New server after a crash" in
`deploy/README.md`.

## Never commit

Real passwords, RADIUS shared secrets, encryption keys, user lists, MAC address
lists, Aruba config backups or database dumps. These stay on the office server.
