# daloradius

Wi-Fi access management for an Aruba Instant (AP-225) office network: users,
allowed devices, internet limits, site control and reports, run from one admin
panel.

This is our own software. It is not the open-source daloRADIUS project.

## Status

Only the design preview exists. There is no backend yet, and nothing has been
tested against a real Aruba network or RADIUS server.

| Folder | What it holds |
|---|---|
| `ui-preview/` | Clickable admin panel with sample data. Open `index.html` in a browser. |
| `docs/decisions.md` | What has been decided, what is open, and the phases. Start here. |
| `docs/original-spec.md` | The first written requirements. Where it differs, `decisions.md` wins. |

## Never commit

Real passwords, RADIUS shared secrets, encryption keys, user lists, MAC address
lists, Aruba config backups or database dumps. These stay on the office server.
