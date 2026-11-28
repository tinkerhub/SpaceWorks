# Decisions: 1.0.0 audit and design-system batch

Every product decision made while building 1.0.0 (November 2026).

The **Source** column says who decided each one:

- **Owner**: chosen by the owner, sometimes against the recommendation.
- **Recommended**: the default Claude recommended. On 2026-11-27 the owner said "use all the claude recommended solutions, no more questions", so these apply.

To change one, edit the code named in the row. The tests listed in each area pin the current behaviour, so update them in the same change.

## Owner decisions

| # | Area | Decision | Source |
|---|---|---|---|
| 1 | Fonts | Open-licence fonts only (Outfit, Unbounded). Gilroy is never shipped: `frontend/postcss.config.js` strips its faces from the design-system tokens. | Owner |
| 2 | Brand | Follow the Space Works design system (submodule `frontend/vendor/spaceworks-design-system`, v2.6.0) everywhere. **The favicon and Apple touch icon are the only exception**: they stay the Tinker Space Inventory tile. | Owner |
| 3 | Footer | GitHub links to `tinkerhub/SpaceWorks` (this edition). "Host your own Space Works" links to `SpaceWorks-Labs/SpaceWorks`. | Owner |
| 4 | Live server | Read its state at most once per task. Never test or change anything there unless explicitly asked. The test makerspace created there was archived and its logins disabled. | Owner |
| 5 | Delight motion | Design-system delight effects are always on, with no per-makerspace switch (overrides DS CR-MOTION-01). `prefers-reduced-motion` is still honoured. | Owner |
| 6 | Dependencies | No package upgrades in 1.0.0; they are deferred to a later release. | Owner |
| 7 | Release | Push `dev` and open a PR to `main`. The owner merges, and the merge deploys to the live server automatically. | Owner |
| 8 | Restricted members | Restricted members may sign in to a **return-only** session: they see what they hold and can self-return it, and nothing else. Suspended accounts stay fully blocked. | Owner |
| 9 | Email templates | Inventory Managers keep editing the hardware email templates, including the staff-audience ones. | Owner |
| 10 | Direct-loan accountability | Units that staff marked lost or damaged during a direct loan are recorded on the return, but don't restrict the borrower. | Owner |
| 11 | Request wording | "Accepted" everywhere, for staff and members alike ("Approved" is gone). | Owner |
| 12 | Archived items | A pending request line for an archived item can't be accepted. Staff decline the line or unarchive the item first. Lines already accepted still issue and return. | Owner |
| 13 | `/control/` theme | Light / Dark / System choice; no forced theme. | Owner |
| 14 | Email header | A "Space Works" text wordmark, not an image. Email images need a reliable public URL. | Owner |
| 15 | Registration cancel email | The member is emailed when **staff** cancel their registration. Self-cancels send no email. | Owner |
| 16 | Stocktake | A Space Manager may approve a stocktake they ran themselves. | Owner |
| 17 | Cross-makerspace transfers | Super Admin only. | Owner |
| 18 | Pool controls | Type-wide consumable pool controls are hidden from roles scoped to single machines. | Owner |
| 19 | Busy machine | A public service request for one specific machine is queued even when the machine is busy. | Owner |
| 20 | Containers | One open request per container. New assignments refuse a container already held by another open request; existing shared ones keep working. | Owner |
| 21 | Self-checkout | Checkout re-checks the member's access status when it happens; returns stay allowed. | Owner |
| 22 | Membership | A member staff revoked rejoins through an approved request. Staff approve an invitation only after the invitee accepts it. | Owner |
| 23 | Sidebar | Keep the desk-task groups: Operate, Inventory, Inventory setup, and so on. Not the design system's section names. | Owner |
| 24 | Phones | Phone layouts must be complete. Test on the laptop, never on the server. | Owner |
| 25 | Per-machine staff | Staff scoped to a specific machine can manage every setting of that machine: details, public settings, documents, maintenance, operators, machine consumables, usage and queue. Type-wide settings (shared pools, type pricing and presets, new machines of the type) stay with type-scoped staff and Space Managers. | Owner |

## Recommended defaults applied

### Requests and handover
- **Return-only roles:** a role holding only `return_request` sees Active loans and the direct-handout list (with Return), but not the handover queue or history.
- **Request lists:** they show requested, accepted, or outstanding quantities by status. The issue dialog runs in desk order with a "Before issuing" checklist and "Issue N units".
- **Triage:** starts with no outcome chosen. It settles only what is still on the fix shelf, never healthy available stock or units already repaired.
- **Unverified contact:** account-less requests show an "Unverified contact" chip. Check-in requests show "Checked in".
- **Evidence buttons:** "View photo" buttons are hidden from roles without `upload_evidence`. The backend rule is unchanged.
- **Role editor:** warns when issue or return actions are granted without `upload_evidence`. It warns only; nothing is implied automatically.

### Inventory
- **Add units:** adds real stock to unit-tracked items. Unlabelled units are labelled at the same time and don't use up the count.
- **Stocktake apply:** skips lines whose item was converted after it was counted.
- **Conversion:** converting tracking mode is refused while a problem report awaits triage, in both directions.
- **Set available:** sends `expected_*` counts. A stale or repeated change is refused with 409 `stale_count`.
- **Limits:** adjustments, receipts and stocktake counts are bounded at ±1,000,000.
- **Quotas:** checked at every creation point: transfers, rebinds and unarchive. They do nothing on self-hosted installs.
- **Low stock:** the staff "Low stock" filter uses the public "Limited" threshold. The dashboard's out-of-stock count ignores archived items.
- **Reports:** history reports keep archived items. Shelf figures and summary counts drop retired units.
- **Archive:** archiving stays allowed while stock is reserved or on loan, and the confirmation explains the consequences.
- **Fix shelf:** shows archived items, marked "Archived". Container contents hide retired units.
- **Unit tags:** keep the `<product id>-NNNN` format. It is collision-safe under the product lock.
- **Stock screens:** every stock change refreshes every stock screen. `inventoryViewKeys()` is the single list, and `stockMutationGuard.test.ts` enforces it.

### Public request modes and check-in
- **Check-in errors:**
  - "Not set up for this makerspace" is shown as such, not as "try again".
  - Rate limiting has its own message.
  - A stale form from another request mode gets 409 `request_mode_changed`.
- **Throttle:** the per-person check-in limit is charged only after the name matches the roster.
- **Restricted check-in people:** can return what they hold but can't borrow.
- **Lookup:** returns the module error when every check-in-backed surface is off.

### Events, bookings, payments
- **Cancelling registrations:** members can cancel their own registration before the event starts. Staff can cancel at any time.
- **Re-registering:** creates a new registration row with its own charge, so it is never a free seat.
- **Refunds:** cancelling something already paid marks the charge "refund owed". Staff use "Mark refunded"; nothing is refunded automatically. Mark refunded needs the payments module.
- **Draft events:** can be cancelled, or deleted if unused.
- **Booking spaces:** deactivated booking spaces can be reactivated.
- **Member bookings:** members can cancel their own bookings until the start time. The confirmation pairs "Cancel booking" with "Keep booking" (and "Keep registration" for events), not a bare "Cancel".
- **Members-only and partner events:** the member list covers the member's own makerspace and its partners, and shows the member's registration status instead of Register once they have registered.
- **Payments list:** paginated at 24 per page, with a "Refund owed" filter.

### Membership and organisations
- **Dues:** each activation raises its own dues charge. Old charges stay as history.
- **Invitations:** a member invited but not yet accepted sees "Accept invitation" instead of Join. Approval follows decision 22.
- **Verifiers:** members trusted to verify others get a screen to do it.
- **Module switches:** presence and waivers close only when both membership and self-checkout are off.
- **Organisation console:** organisation admins get profile, invitations and members pages. Organisation-only event managers get an "Organized events" page.

### Permissions and placement
- **Settings:** readable with `view_inventory` OR `manage_makerspace`. Writes still need `manage_makerspace`.
- **Machines tab:** `can_see_machines` is sent by the server and hides the tab only for empty machine scopes.
- **Organisation-derived staff:** don't see Dashboard, Notifications or Machines, which need a local membership.
- **Tab gates:**
  - Reports needs `view_audit`, `edit_inventory` or `manage_makerspace`.
  - Email templates follows each template stream's action.
  - Pending review needs accept or reject.

### Design system adoption
- **Headings:** Outfit Bold 700, because Gilroy isn't shipped. IDs and codes use Outfit with tabular figures, as the DS has no mono family.
- **Animated logo:** the box-open logo is the loader and spinner, and plays on logo hover.
- **Motion:** theme reveal, search motion, route transitions, exit animations for overlays and toasts, and kiosk display styling.
- **Route fallback:** fades only, so fixed dialogs never jump.
- **Logo during the hover cycle:** the `<img>` artwork is clipped rather than hidden.
- **Layout:**
  - Bottom tabs on phones for the front-desk console and the member area.
  - Header actions fold into "⋯": one primary, one secondary.
  - CSV/XLSX export merged into one Export menu.
- **Mascot:** Patch appears only on the 404 and error pages.
- **Toasts on phones:** sit above a bottom tab bar, and move to the top edge while a dialog is open so they never cover its main button.
- **Phone tables:** wide tables (events, ledger) scroll sideways inside their own region instead of squeezing a column to one letter per line.
- **Voice:** British English and the DS voice rules. Lingui i18n is not added (it is infrastructure, not a wording change).
- **`/control/`:** Maker Teal accent, DS neutrals and the Space Works lockup. The favicon stays the Tinker Space tile.
- **Link preview:** the DS 1200×630 card.

### Upgrade safety
- **Migrations:** `events/0023`, `machines/0027` (renames "Cnc Router" to "CNC Router"), `payments/0015` and `0016`. Each applies cleanly to data shaped like the live server, verified by `scripts/check-upgrade-from-main.sh`.
- **Live-profile tests:** `backend/tests/deployment_profiles` pins the live profiles: Kochi in check-in mode with 22 modules, and Calicut account-required with payments.
