# Groundskeeper™, Administrator Manual

> Operations guide for organization administrators and platform operators.
> Applies to Groundskeeper™ v2 (Django 5 + DRF + Channels). All admin surfaces
> are reached through the local application on port **8080**.

---

## 1. Overview

Groundskeeper™ is a real-time, **multi-tenant** property-management and
maintenance-operations platform. Every record, work order, photo, time entry,
invoice, is filed against the correct property and **scoped to your
organization (tenant)**. Administrators manage the people, roles, reference
data, billing, and health of a single organization; platform operators manage
the deployment as a whole.

| Role | Typical responsibilities |
|------|--------------------------|
| **Org Admin** | Users, roles, properties, reference data, billing |
| **Operator / Superuser** | Deployment, migrations, monitoring, tenant creation |

---

## 2. Signing in

1. Browse to `http://127.0.0.1:8080/`.
2. Sign in with your email and password. Admins see the **Dashboard** link and
   the **Today** dashboard tailored to the admin role.
3. The Django admin site (`/admin/`) is available to staff/superusers for
   low-level data edits.

---

## 3. Users & roles

### Inviting / creating users
- Open **Dashboard → Users** (or `/admin/accounts/user/`).
- Create the user, set their **organization**, and assign one or more **roles**.
- New users are active org members immediately; deactivate instead of deleting
  to preserve history (records use soft-delete).

### Role-based access control (RBAC)
Permissions are **slug-based** and checked per request. Common slugs:

| Area | Read slug | Manage / action slug |
|------|-----------|----------------------|
| Work orders | `view-work-orders` | `manage-work-orders`, `approve-work-orders` |
| Properties | `view-properties` | `manage-properties` |
| Accounting | `view-accounting` | `manage-accounting` |
| Reimbursements | `view-reimbursements` | `manage-reimbursements`, `approve-reimbursements` |
| Time | `view-time` | `log-time`, `approve-time`, `log-mileage` |
| Media |, | `upload-media` |
| Billing |, | `manage-billing` |

- Assign roles, not individual permissions, to keep things consistent.
- The **Today** dashboard automatically shows each user only the cards their
  permissions allow (e.g. approvers see the **Approvals** card).
- Superusers bypass all permission checks.

---

## 4. Properties & reference data

- **Properties / Units / Tenancies** live under **Properties** and are fully
  tenant-scoped.
- **Reference / lookup data** (work-order statuses, approval statuses, mileage
  rate, categories) is shared and edited from the Django admin. These are **not**
  org-scoped, change them with care, as they affect every tenant.
- The current **MileageRate** drives reimbursement math; add a new dated rate
  rather than editing history.

---

## 5. Trash & restore (soft delete)

- Deleting a record (work order, property, media, etc.) performs a **soft
  delete**, it is hidden, not destroyed.
- List endpoints support `?include_deleted=true` to reveal removed rows.
- Each tenant-scoped resource exposes a **`restore`** action to bring a record
  back. Use this instead of recreating data.

---

## 6. Billing (Stripe)

The Billing page shows local subscriptions and plan prices. Checkout and the
customer portal display their offline status. The payment waitlist records interest
locally. File email for activation and password reset is in `data/email/`.

---

## 7. Monitoring dashboard

**Dashboard → Monitoring** (org admins) provides:

- **KPIs**, active users, open work orders, pending approvals.
- **Health checks**, database and local file storage with latency.
- **Charts**, activity and usage trends.
- **Feedback**, in-app user feedback with star ratings.
- **Reference links**, quick jumps to common admin areas.

Health states are colour-coded: **ok** (green), **warn** (amber), **down**
(red). Investigate any non-green service immediately.

---

## 8. Progressive Web App (PWA)

- The app is **installable**, users get an **Install app** button (and the
  browser's native prompt) backed by `manifest.webmanifest` and the groundhog
  icon.
- A **service worker** (`/sw.js`) caches the app shell and serves an **offline
  page** when the network is unavailable; an **offline banner** appears at the
  bottom of the screen.
- After deploying new front-end assets, the service worker version
  (`gk-native-*` in `templates/pwa/sw.js`) should be bumped so clients refresh.

---

## 9. Support

The support button opens a message in the operator's mail client.

## 10. Deployment and operations

Follow the native quick start in [the README](../README.md). Run
`python native.py setup` after updating the checkout and restart with
`python native.py start`. Administration commands use the same local configuration.

## 11. Accessibility & theming

- The UI targets **WCAG 2.1 AA**: keyboard-navigable nav, a "skip to content"
  link, visible focus rings, `aria-*` state on interactive controls, and
  reduced-motion support.
- **Dark/light themes** persist per user (localStorage `gk-theme`) and respect
  the OS preference on first visit.

---

## 12. Troubleshooting

| Symptom | Check |
|---------|-------|
| User can't see a section | Confirm their **role** grants the matching read slug |
| Approvals not appearing | User needs an `approve-*` permission |
| Stale UI after deploy | Bump SW version + run `collectstatic`; ask user to reload |
| Service shows **down** | Check the terminal, PostgreSQL connection, and media directory permissions |
| Reimbursement totals wrong | Verify the active **MileageRate** |
| Offline banner stuck | Network actually down, or SW failed to register, check console |
