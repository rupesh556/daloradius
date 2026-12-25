# Wi-Fi Access Management System
## Product Requirements, Technical Specification & Claude Code Build Instructions

**Project type:** Web-based Wi-Fi access, device, captive portal and usage management platform  
**Target network:** Aruba AP-225 access points, ArubaOS 6.5.4.10 (controller model still to be confirmed)  
**Expected scale:** Approximately 200–1,000 registered users; initial planning assumption of 200–500 concurrent users  
**Preferred deployment:** Ubuntu Server 24.04 host with application services in containers; network integration must be validated against the actual Aruba controller  
**Document status:** Initial requirements specification — implementation must not assume unverified controller capabilities.

---

# 1. Project objective

Build a ready-to-operate, web-based Wi-Fi Access Management System that allows administrators to manage users, passwords, registered devices/MAC addresses, guest access, sessions, internet usage, quotas, speed limits, access policies, reports, alerts and system health.

The platform must provide:

1. A secure administrator dashboard.
2. A captive portal for Wi-Fi users.
3. A separate user dashboard where each user can see only their own information.
4. Username + password + registered MAC verification.
5. MAC allowlist/blocklist and user-to-device binding.
6. Optional account expiry, data quota and bandwidth limits.
7. Guest/voucher access.
8. Reporting, notifications, audit logs, backups and system monitoring.
9. Integration with the Aruba wireless network using supported standard interfaces, subject to controller-model and firmware validation.

**Important:** Do not assume that the access point itself is the controller. The AP-225 is an access point. The Aruba controller model and its exact captive-portal/RADIUS/CoA capabilities must be identified and tested before finalizing the network integration.

---

# 2. Recommended technology stack

Use the following stack unless a documented technical blocker is found.

| Layer | Technology | Purpose |
|---|---|---|
| Backend API | Python 3.12+ / FastAPI | Business logic, REST API, authentication, administration |
| Frontend | React + TypeScript | Admin and user dashboards |
| UI styling | Tailwind CSS | Responsive user interface |
| UI components | A maintained React component library | Consistent tables, dialogs, forms and navigation |
| Charts | Recharts or equivalent | Usage graphs and reports |
| Database | PostgreSQL | Persistent application data |
| Cache / job queue | Redis | Caching, background jobs, temporary state and rate limiting |
| Background workers | Celery or equivalent | Notifications, reports, imports, scheduled expiry and backups |
| Reverse proxy | Nginx | HTTPS termination and routing |
| Deployment | Docker Compose | Repeatable deployment and service management |
| API documentation | OpenAPI / Swagger | API documentation |
| Testing | Pytest + frontend test framework | Automated tests |
| Monitoring | Prometheus-compatible metrics and structured logs | Service health and observability |

### Why this stack?

Python/FastAPI is suitable for API development, authentication workflows, scheduled jobs, reporting and integrations. React/TypeScript is suitable for a rich dashboard with charts and data tables. PostgreSQL provides reliable relational storage for users, devices, sessions, usage records and audit history.

Keep network integration behind a separate adapter/service so that the application business logic is not tightly coupled to one controller model.

---

# 3. Core authentication requirements

## 3.1 Mandatory login factors

Every normal Wi-Fi user login must validate all three:

- Username
- Password
- Registered MAC address

A valid username and password alone must not grant access if the connecting MAC is not registered and approved for that user.

A registered MAC alone must never grant access without the required username/password authentication, unless a separate administrator-created policy explicitly defines a different account type. Do not enable MAC-only authentication by default.

## 3.2 User-to-device binding

- Default maximum registered devices per user: **1**.
- Administrator can change the limit per user or through a policy.
- A MAC address must be associated with a specific user.
- A MAC address must not be simultaneously assigned to multiple ordinary user accounts.
- Administrator can add, approve, block, remove or reassign a device.
- A user can request registration of an additional device if self-service device requests are enabled.
- Additional devices require administrator approval by default.
- Keep a history of device additions, removals, approvals, blocks and reassignment.
- Normalize MAC addresses before storage and comparison.
- Warn users that phones may use a private/randomized MAC per Wi-Fi network. The user must use a consistent MAC for the managed SSID or complete the device re-registration process.

**Security note:** A MAC address can be spoofed. MAC binding is an additional network control, not cryptographic proof of device identity. Do not describe MAC authentication as an unbreakable device identity mechanism.

## 3.3 Login/session policy

Provide configurable options:

- Authenticate on every connection.
- Remember an authenticated session for a configured period.
- Suggested selectable periods: 1 day, 7 days, 30 days, or custom.
- Session expiry and idle timeout.
- Administrator can disconnect an active session.
- Administrator can force re-authentication.
- Blocked, expired or disabled accounts must not regain access by reusing an old session.
- A remembered session must never authorize a different/unregistered MAC address.
- Record session start, end, duration, assigned user, device MAC, access point/controller attributes when available, and termination reason.

Default policy should be configurable. Do not silently choose a long-lived remembered session.

---

# 4. User and account management

Administrator features:

- Create, view, edit, disable, enable and delete users.
- Prefer soft-delete/deactivation for accounts with historical records; permanent deletion must be restricted.
- Set or reset a user's password.
- Never display stored passwords.
- Store passwords using a modern password hashing algorithm such as Argon2id.
- Assign user role/group and access policy.
- Add notes and optional internal user reference fields.
- Set optional account start and expiry date.
- Renew or extend an account.
- Block/unblock an account manually.
- View account status: active, disabled, expired, suspended or pending approval.
- Search, filter, sort and paginate user lists.
- Bulk import users from CSV/XLSX with preview, validation, duplicate detection and error report.
- Provide a downloadable import template.
- Bulk enable/disable, expiry update and policy assignment with confirmation and audit entry.

### Account expiry

- Default: no expiry.
- Optional expiry can be enabled per user.
- Support start date/time and expiry date/time.
- Expired users must be denied new authentication.
- Existing sessions should be terminated when policy requires it.
- Notify administrators and optionally users before expiry.
- Support account renewal without losing usage and audit history.

---

# 5. MAC address management

Provide a dedicated device management section:

- Add MAC address manually.
- Approve/reject device registration requests.
- Allowlist and blocklist.
- Bind a MAC to one user.
- Change device owner with confirmation and audit log.
- Set per-user device limit.
- View device status and last-seen time.
- View last associated user and relevant session history.
- Block/unblock a device.
- Remove a device from a user's account.
- Detect duplicate MAC assignments.
- Import devices from CSV with validation.
- Search by MAC, username and device label.

Device status should distinguish:
- Currently connected (only when live controller/session data is available).
- Recently seen.
- Offline / not seen since a timestamp.
- Blocked.
- Pending approval.

Do not label a device as currently online based only on an old database record.

---

# 6. Captive portal

Build a responsive captive portal that works on mobile phones, tablets and laptops.

Required pages/states:

1. Login page.
2. Invalid username/password message.
3. Unknown or unapproved MAC message.
4. Account disabled/blocked message.
5. Account expired message.
6. Device limit reached message.
7. Quota exhausted message.
8. Scheduled access not currently available message.
9. Successful authentication / continue page.
10. Temporary service unavailable page.

Requirements:

- Branding configuration: organization name, logo, support contact and terms.
- HTTPS only.
- Validate all redirect and callback parameters.
- Do not trust client-supplied MAC addresses without verifying the network-provided attributes and controller flow.
- Do not expose internal API secrets or database details in browser code.
- Provide a clear logout option where supported by the network integration.
- Record portal login attempts and outcomes.
- Support a configurable privacy notice and acceptable-use policy.

**Integration prerequisite:** Implement the portal using the exact external captive portal flow supported by the actual Aruba controller and firmware. Before coding the final redirect/callback flow, document and test the controller's required parameters, authentication sequence, return URL, session handling and disconnect behavior. Do not invent Aruba-specific parameters.

---

# 7. Guest and voucher management

Administrator must be able to:

- Create one voucher or bulk vouchers.
- Configure voucher validity: 2 hours, 1 day or custom duration.
- Set start time and expiry.
- Set optional data quota and speed limit.
- Set optional device limit.
- Enable/disable or revoke a voucher.
- View voucher status: unused, active, expired, revoked.
- View usage and session history.
- Export vouchers to CSV/PDF for authorized staff.
- Print vouchers in a simple printable layout.
- Assign a guest name/reference and optional sponsor.
- Apply a separate guest policy from normal users.

Guest access must not expose the administrator dashboard or internal network.

---

# 8. Data usage and bandwidth controls

## 8.1 Data quota

Data quota is the amount of data a user/device can consume during a defined period.

Examples:
- Daily quota: 2 GB per day.
- Weekly quota.
- Monthly quota: 50 GB per month.
- Total account quota: 100 GB.

Requirements:
- Default: unlimited / disabled.
- Enable quota per user or group.
- Support daily, weekly, monthly and total quota.
- Define whether upload + download are combined or counted separately.
- Display used, remaining and limit values.
- Configure reset time and timezone.
- At configurable thresholds (e.g. 80% and 100%), create notifications.
- On quota exhaustion, configurable action: block access, apply restricted speed, or notify only.
- Administrator can add quota, reset quota or override a restriction.
- Record all quota changes in audit history.

Usage figures must come from a trustworthy network accounting/telemetry source. Do not invent usage values or estimate them from login duration.

## 8.2 Bandwidth limit

Bandwidth is the speed limit, not the total data allowance.

Requirements:
- Default: unlimited / disabled.
- Configure upload and download limits separately where supported.
- Apply limits per user, group, guest policy or SSID policy where supported.
- Display configured speed and actual usage/throughput separately.
- Validate whether the Aruba controller can enforce the required per-user policy. If not, identify the network component that must enforce it.
- Do not show a setting as operational until enforcement has been verified.

## 8.3 Usage dashboard

Show:
- Total upload.
- Total download.
- Combined usage.
- Usage by day/week/month.
- Usage by user.
- Usage by device.
- Usage by SSID/AP/controller where available.
- Quota used and remaining.
- Top users by consumption.
- Data source and last update time.

---

# 9. Domain/category usage and content controls

The administrator wants to manage access to domains/categories such as video streaming and social media.

Build a **domain/category-level usage and filtering module**, subject to the visibility and enforcement available in the network.

Required capabilities:
- Maintain domain/category policies.
- Allow/block a domain or category.
- Examples of configurable categories: social media, video streaming, gaming, education and adult content.
- Assign policies to a user, group or guest profile where network enforcement supports it.
- Record domain/category usage only when a legitimate network telemetry or filtering source provides it.
- Show bytes/traffic and observed events by domain/category when available.
- Show data-source timestamp and coverage limitations.
- Provide policy change history.
- Provide a clear blocked-access page where technically supported.

Important privacy and technical limits:
- Modern HTTPS means the system generally cannot see exact search terms, private messages or page contents.
- Do not promise exact Google search history, exact video watched, or precise time spent actively reading a page.
- Domain visibility may be limited by VPNs, encrypted DNS, encrypted traffic and privacy features.
- “Time on website” should be labelled as an estimate based on observed traffic/session events, not exact human attention time.
- Do not implement TLS interception, certificate installation on user devices, or collection of private message/page contents as a default feature.
- Provide an organization privacy notice and role-restricted access to usage reports.
- Filtering must be enforced by a network component that can actually block the traffic. A dashboard-only blocklist is not sufficient.

---

# 10. Administrator dashboard

Create a responsive dashboard with cards, charts, filters and tables.

Suggested overview cards:
- Total users.
- Active accounts.
- Disabled/expired accounts.
- Currently online users.
- Connected devices.
- Pending device approvals.
- Active guest vouchers.
- Total data used today.
- Quota warnings.
- Failed login attempts.
- Network service health.

Required pages:
1. Overview.
2. Users.
3. User detail.
4. Devices / MAC management.
5. Live sessions.
6. Captive portal settings.
7. Guest users / vouchers.
8. Data usage.
9. Bandwidth policies.
10. Quota policies.
11. Domain/category policies.
12. Reports.
13. Notifications / alerts.
14. Audit logs.
15. Roles and permissions.
16. System health.
17. Backup and restore.
18. General settings.

### User detail page

Show:
- Account status and expiry.
- Assigned role/group/policy.
- Registered devices and MAC addresses.
- Device limit.
- Active sessions.
- Last login and last seen.
- Usage summary and graphs.
- Quota and bandwidth policy.
- Login history.
- Admin actions and audit events.
- Guest/voucher relationship if applicable.

### Live sessions

Show:
- Username.
- MAC address.
- Session start.
- Session duration.
- Current usage if supplied by the network.
- AP/controller/SSID details when available.
- Session status.
- Disconnect action.

Disconnect must call the verified network integration and report success/failure. Do not merely mark a session disconnected in the application database.

---

# 11. User self-service dashboard

Each normal user must only see their own account and data.

User dashboard sections:
- Account status.
- Account expiry (if enabled).
- Registered devices and device limit.
- Device registration request (if enabled).
- Current/previous sessions.
- Total upload/download.
- Daily/weekly/monthly usage graphs.
- Quota used and remaining.
- Configured speed limit.
- Domain/category usage only where supported and permitted.
- Login history.
- Notifications.
- Change password.
- Logout.

Security:
- Enforce ownership checks on the backend for every API request.
- Never rely only on hiding another user's records in the frontend.
- A user must not be able to change their role, quota, expiry, MAC approval status or another user's data.
- Password change must require current password or another secure verification process.
- Apply rate limiting to password and login endpoints.

---

# 12. Role-based access control (RBAC)

Create the following initial roles. Permissions must be configurable and enforced by the backend.

| Role | Suggested access |
|---|---|
| Super Admin | Full system configuration, roles, integrations, backup/restore and all records |
| Admin | User/device/session/voucher/policy/report management; no critical system ownership changes unless granted |
| Operator | Day-to-day user, device and session operations; restricted configuration |
| Read-only | View permitted dashboards and reports; no modifications |
| User | Own account and own usage only |

Requirements:
- Permission-based authorization, not only role-name checks.
- Support granular permissions such as `users.create`, `users.block`, `devices.approve`, `sessions.disconnect`, `reports.export`, `settings.manage`.
- Restrict sensitive actions.
- Require confirmation for destructive or bulk actions.
- Record privileged actions in audit logs.

---

# 13. Audit logs

Record:
- Actor/admin ID and role.
- Action name.
- Target record type and ID.
- Timestamp.
- Source IP/device metadata where available.
- Success/failure.
- Before/after values for relevant changes, excluding secrets.
- Reason/comment for sensitive actions where appropriate.

Audit:
- User creation/deletion/disable/block.
- Password reset/change event (never log the password).
- MAC add/remove/approve/block/reassign.
- Quota and bandwidth changes.
- Expiry changes.
- Session disconnect.
- Voucher creation/revoke.
- Role and permission changes.
- Policy changes.
- Backup/restore operations.
- Login and failed login events.

Audit logs should be append-only from the application perspective. Restrict viewing/exporting them to authorized roles.

---

# 14. Notifications and alerts

Support in-dashboard notifications first. Email integration can be added through configurable SMTP settings.

Events:
- Quota 80% and 100%.
- Account expiry approaching and account expired.
- Repeated failed logins.
- Unknown/unapproved MAC login attempts.
- Unusual usage threshold.
- Device limit reached.
- Voucher expiry.
- Critical service down.
- Backup failure.
- Controller/RADIUS connectivity failure.

Requirements:
- Configurable thresholds.
- Severity: info, warning, critical.
- Read/unread state.
- Alert history.
- Avoid alert floods using deduplication and cooldown periods.
- Never include passwords, tokens or other secrets in notifications.

---

# 15. Reports and export

Provide daily, weekly and monthly reports.

Reports:
- User list and account status.
- Active/expired/disabled users.
- Online/offline device summary.
- User-wise data usage.
- Device-wise data usage.
- Quota consumption and exhaustion.
- Bandwidth policy assignment.
- Login history and failed login attempts.
- Guest/voucher usage.
- Domain/category usage when supported.
- Admin audit report.
- Service availability/health history.

Export formats:
- CSV.
- XLSX.
- PDF.

Apply permissions and filters before export. Record sensitive report exports in the audit log. Large exports should run in the background and notify the requester when ready.

---

# 16. System health and monitoring

Show service status for:
- Backend API.
- Frontend/web server.
- PostgreSQL.
- Redis.
- Background worker/scheduler.
- Captive portal endpoint.
- Network authentication integration.
- Aruba controller connectivity (only after integration is configured).
- Backup scheduler and last backup.

Display:
- Healthy / degraded / down.
- Last successful check.
- Error summary.
- Recent service events.

Implement health-check endpoints:
- `/health/live`
- `/health/ready`

Do not expose sensitive diagnostic information publicly.

---

# 17. Backup and restore

Requirements:
- Scheduled database backups.
- Configuration backup.
- Backup retention policy.
- Backup status and history.
- Manual backup trigger for authorized administrators.
- Restore workflow restricted to Super Admin.
- Confirmation before restore.
- Validate backup integrity.
- Document recovery procedure.
- Do not store backup credentials in source code.
- Support an off-server backup destination as a configurable future integration.

A backup is not considered successful merely because a file exists; validate that it can be read and restored in a test environment.

---

# 18. Security requirements

Security is mandatory, not a later enhancement.

- HTTPS for all web interfaces.
- Secure password hashing (Argon2id recommended).
- Strong session management and secure cookies.
- CSRF protection where applicable.
- Strict CORS allowlist.
- API rate limiting.
- Login throttling and temporary lockout policy.
- Input validation and output encoding.
- SQL injection protection using parameterized queries/ORM.
- RBAC and backend ownership checks.
- Secrets only in environment/secret management, never committed to Git.
- Encrypt sensitive configuration values at rest where appropriate.
- Audit privileged actions.
- Secure backup files.
- Least-privilege database and service accounts.
- Firewall rules: expose only required ports to intended networks.
- Admin dashboard must not be reachable from the guest Wi-Fi unless explicitly permitted.
- Do not log passwords, authentication secrets, session tokens or private browsing content.
- Dependency and container image updates.
- Security headers.
- Session revocation after password reset, account block or role change as appropriate.

---

# 19. Network integration architecture

Create a separate integration layer, for example:

`backend/app/integrations/aruba/`

It should contain:
- Controller configuration model.
- Connectivity/health checks.
- Authentication integration adapter.
- Accounting/usage ingestion adapter.
- Session lookup adapter.
- Session disconnect/CoA adapter where supported.
- Captive portal redirect/callback adapter.
- Capability detection and version-specific configuration.
- Integration logs with secrets redacted.

Do not mix controller-specific code into user-management business logic.

### Required integration verification before production

Using the actual controller model and ArubaOS version, prove each item in a lab:

1. External captive portal redirect works.
2. Portal receives the correct and trustworthy client/session attributes.
3. Username/password authentication succeeds and fails correctly.
4. MAC-to-user binding is enforced.
5. Unknown MAC is rejected or sent to device approval.
6. A user cannot authenticate from an unregistered MAC.
7. Device limit is enforced.
8. Session/accounting information is received accurately.
9. Online/offline state is reliable enough for the dashboard.
10. Session disconnect works at the controller.
11. Expired/blocked users lose access as expected.
12. Quota and bandwidth enforcement are actually applied by the network.
13. Controller restart and application restart recover cleanly.
14. Failure of the management server does not accidentally grant unrestricted access.

Some capabilities may require controller-side configuration or another network enforcement component. The application must show “unsupported/not configured” rather than pretending a feature is working.

---

# 20. Suggested database entities

Design normalized PostgreSQL tables with migrations. At minimum consider:

- `users`
- `user_profiles`
- `roles`
- `permissions`
- `role_permissions`
- `user_roles`
- `devices`
- `device_events`
- `user_device_bindings`
- `account_policies`
- `sessions`
- `session_events`
- `usage_records`
- `quota_policies`
- `quota_periods`
- `bandwidth_policies`
- `user_policy_assignments`
- `guest_vouchers`
- `voucher_sessions`
- `domain_categories`
- `domain_rules`
- `notifications`
- `audit_logs`
- `login_attempts`
- `network_controllers`
- `network_integration_events`
- `system_settings`
- `backup_jobs`
- `report_jobs`

Use UUID primary keys where appropriate, timestamps in UTC, and store the configured organization timezone for display and quota resets. Add indexes for username, normalized MAC, session status, event timestamps and common report filters.

Never store plaintext passwords. Do not store browsing content or exact search terms.

---

# 21. API design expectations

Use versioned REST endpoints, for example `/api/v1/`.

Possible route groups:
- `/auth`
- `/users`
- `/devices`
- `/sessions`
- `/usage`
- `/quotas`
- `/bandwidth-policies`
- `/vouchers`
- `/portal`
- `/reports`
- `/notifications`
- `/audit-logs`
- `/roles`
- `/permissions`
- `/network-integrations`
- `/system-health`
- `/backups`

Requirements:
- Consistent response schema.
- Proper HTTP status codes.
- Pagination, sorting and filtering.
- Input schemas and validation.
- OpenAPI documentation.
- Authentication and permission checks.
- Idempotency for sensitive network actions where practical.
- Do not expose internal exception traces to users.

---

# 22. UI/UX requirements

- Professional, clean, responsive dashboard.
- Desktop-first admin interface but usable on mobile.
- Separate admin and user layouts.
- Sidebar navigation for admin.
- Search, filters, sorting and pagination for tables.
- Confirmation dialogs for block/delete/disconnect/restore actions.
- Clear success/error/loading states.
- Empty states and helpful validation messages.
- Graphs with selectable date ranges.
- Accessible labels, keyboard navigation and readable contrast.
- Show units clearly: MB/GB, Mbps, dates and timezone.
- Show data freshness/last updated time on live metrics.

Do not use fake demo data in production screens. Clearly label seeded sample data in development.

---

# 23. Deployment and operations

Target host: Ubuntu Server 24.04.

Use Docker Compose for:
- API service.
- Frontend/web service.
- PostgreSQL.
- Redis.
- Background worker.
- Scheduler.
- Reverse proxy.

Provide:
- `.env.example` with placeholders only.
- Dockerfiles.
- `docker-compose.yml`.
- Database migrations.
- Initial Super Admin bootstrap command.
- Health checks.
- Persistent volumes.
- Backup/restore scripts.
- Upgrade instructions.
- Firewall and HTTPS setup documentation.
- Installation and troubleshooting guide.

Do not assume a specific CPU/storage configuration. Capacity planning must be based on concurrent users, accounting update frequency, retention period, reports and observed load. Load-test before production.

---

# 24. Testing and acceptance criteria

Do not mark the project complete until the following are tested.

## Authentication
- Correct username + password + registered MAC succeeds.
- Wrong password fails.
- Correct credentials with unknown MAC fail.
- Correct credentials with another user's MAC fail.
- Blocked MAC fails.
- Disabled/expired user fails.
- User cannot exceed configured device limit.
- MAC-only access is not enabled by default.

## User and device administration
- Admin can create, edit, disable and renew users.
- Admin can add/approve/block/remove devices.
- Device binding and reassignment rules work.
- CSV/XLSX import validates duplicates and malformed records.
- All sensitive changes appear in audit logs.

## Sessions and network integration
- Online sessions match actual controller/network state.
- Disconnect action actually disconnects the client.
- Session expiry and forced re-authentication work.
- Reconnect behavior matches configured remember-session policy.
- Network integration failures are visible and do not grant access by default.

## Quota and bandwidth
- Quota calculations use actual accounting data.
- Threshold notifications fire once per configured threshold/cooldown.
- Quota exhaustion applies the configured network action.
- Bandwidth limits are verified with network-side tests.
- Unsupported enforcement is clearly reported.

## Portal and dashboards
- Captive portal works on common mobile and desktop browsers.
- User dashboard exposes only that user's records.
- Admin roles enforce permissions server-side.
- Graph totals match report totals within documented accounting timing.
- Exported reports obey role permissions.

## Reliability and security
- Backup can be restored in a test environment.
- Service restart does not corrupt sessions or records.
- Rate limiting and failed-login protections work.
- No secrets appear in logs or frontend bundles.
- API authorization tests prevent cross-user access.
- Load tests cover the agreed concurrent-user target.

---

# 25. Development phases

Build in small, testable phases. Do not generate the entire system in one giant code-generation step.

### Phase 1 — Project foundation
- Repository structure.
- FastAPI backend.
- React/TypeScript frontend.
- PostgreSQL and migrations.
- Docker Compose.
- Login and initial Super Admin.
- RBAC foundation.
- Audit logging foundation.

### Phase 2 — User and device management
- User CRUD.
- Password reset/change.
- MAC allowlist/blocklist.
- User-device binding.
- Device limits.
- CSV/XLSX import.

### Phase 3 — Captive portal and network integration proof of concept
- Confirm exact Aruba controller model and supported integration flow.
- Build a lab integration.
- Test portal redirect and callback.
- Test authentication with username/password/MAC.
- Test accounting, online status and disconnect.
- Document unsupported capabilities before proceeding.

### Phase 4 — Sessions and policies
- Session management.
- Remember-session policy.
- Account expiry.
- Quotas.
- Bandwidth policies.
- Enforcement verification.

### Phase 5 — Guest and user portal
- Voucher management.
- Guest expiry.
- User self-service dashboard.
- Self-service password change.
- User-specific usage charts.

### Phase 6 — Reports and notifications
- Usage reports.
- Login reports.
- Audit reports.
- CSV/XLSX/PDF exports.
- Alerts and notification center.

### Phase 7 — Domain/category controls
- Domain/category policy management.
- Connect to a verified network filtering/telemetry source.
- Validate domain visibility and blocking.
- Add clear privacy and coverage limitations.

### Phase 8 — Operations and production hardening
- Backups and restore.
- System health.
- Security review.
- Load testing.
- Recovery testing.
- Production deployment guide.

---

# 26. Instructions for Claude Code

You are acting as a senior software architect and full-stack engineer.

Follow these rules:

1. Read this entire README before writing code.
2. Do not try to build every module in one response or one unreviewed change.
3. First create a technical implementation plan and repository structure.
4. Identify unknowns and risks, especially Aruba controller model, captive portal flow, RADIUS attributes, accounting and disconnect support.
5. Do not invent controller API endpoints, portal parameters or capabilities.
6. Keep network integration behind interfaces/adapters so the controller-specific implementation can be tested independently.
7. Implement real database-backed functionality. Do not substitute fake data for working features.
8. Use database migrations and automated tests from the beginning.
9. Enforce authorization in backend endpoints, not only in the frontend.
10. Never store plaintext passwords or secrets.
11. Do not claim a network feature works until it has passed an integration test.
12. If a requirement cannot be supported by the available Aruba/network capabilities, explain the limitation and propose a technically valid alternative before implementing it.
13. Keep the code modular, typed where possible, documented and maintainable.
14. Add tests for every security-sensitive workflow.
15. Update this README or add separate documentation when implementation decisions change.
16. Do not implement collection of exact search terms, private messages, page contents or TLS interception. Domain/category-level visibility and filtering are the intended scope, subject to technical availability and organizational privacy policy.

## First task for Claude Code

Do not start implementing all features immediately.

First produce:

1. Architecture proposal.
2. Repository/folder structure.
3. Database ER diagram or entity relationship description.
4. API endpoint plan.
5. RBAC permission matrix.
6. Aruba integration questions and a lab validation plan.
7. Security threat checklist.
8. Phase 1 implementation plan with tasks and tests.

Wait for approval before making large architectural choices. Then implement Phase 1 only.
