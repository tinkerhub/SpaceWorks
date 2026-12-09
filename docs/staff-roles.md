# Staff roles, accounts and passwords

How staff accounts work in the console, for the person setting a makerspace up. Authority comes from
**actions**, not role names: a role is a list of actions, and every permission check asks whether the
person holds the action. Renaming a role changes nothing downstream.

## Where staff are managed

| Tab | Shown when | Holds |
|---|---|---|
| **Users** | You hold `manage_makerspace` (Space Manager, superadmin). Never hidden by a module | Staff accounts (**People**), **Roles**, password resets. **Invitations** appears only when `membership` is off and `member_accounts` is on |
| **Members** | The `membership` module is on **and** you hold `manage_makerspace` | Community members: join requests, presence, waivers. Not staff |

**Add staff** (Users → People) asks for a username, password and role; email and name are optional.
The role list only offers roles that grant at least one action (the action-less **Member** role is a
community membership, not a staff role). A Space Manager sees only roles inside their own authority,
so never **Space Manager** itself; a superadmin sees every staff role.

Row actions: **Change role**, **Reset password**, **Revoke**, and (superadmin only) **Restrict** /
**Restore**. A restricted **member** can still sign in, but only to return what they hold (their items
out and the self-checkout Return flow); a restricted **staff** account cannot sign in at all, and a
suspended account of either kind is refused everywhere. Restriction applies to a signed-in session at
once, including at the member's next self-checkout.

## Making staff from /control/

A superadmin can do the same thing in the Django control plane, which is how the first Space Manager
of a makerspace is usually created; that Space Manager then adds everyone else from the console.

1. **People & access → Users → Add user**: username and password, then **Save and continue editing**.
2. Under **Makerspace memberships**, **Add another**, pick the makerspace and its role
   (for example *Tinker Space · Space Manager*), then **Save**.

The **Role** field on the user page is a legacy label and grants nothing: sign-in is decided only by
memberships, so a user labelled Space Manager with no membership gets "Staff access is required."
(`/control/` warns when you save one). A membership can also be added from the makerspace's own page
or **People & access → Staff memberships → Add**. Role changes there are audited; to remove someone, select the
membership and run **Revoke selected memberships** (memberships are not deleted). A saved membership
cannot be moved to another user or makerspace; revoke it and add a new one. Granting checks the same
archive and staff-quota rules as **Add staff**. Hidden makerspaces are not listed and refuse this
path; use break-glass.

## The default roles

Every makerspace starts with four protected roles. They can be renamed and narrowed but not deleted.

| Role | Actions | Console sections |
|---|---|---|
| **Space Manager** | Everything grantable: requests, handouts, returns, evidence, inventory, QR, machines, printing, events, bookings, audit, `manage_makerspace` | Everything for the makerspace, including Users and Settings. Not Platform settings, Modules or Tenant migration (superadmin only) |
| **Inventory Manager** | Full hardware lifecycle (`accept_request`, `reject_request`, `assign_box`, `issue_request`, `issue_direct_loan`, `return_request`, `upload_evidence`), `edit_inventory`, `view_inventory`, `manage_qr`, `view_audit` | Dashboard, Notifications, Requests, Direct handout, Ledger, Transfers, Stocktake, To Buy, Inventory, Categories, Fix shelf, Containers, Bulk import, QR tools, Scanner, Reports, Overdue & problems, Warranties, Audit log, Email templates. **No** Machines, Users, Settings, Members |
| **Machine Manager** | Manage machines (`manage_machines`), including scoped printing and job handover | Dashboard, Job handover, To Buy, Machines (including pricing and the free threshold for the machine types it manages; online payment stays with the Space Manager), Warranties, Email templates |
| **Member** | None | None. A role with no actions is a community membership |

### Actions that include others

Some actions bring another with them, so a role never gets a console section it cannot open:

| Ticking | Also gives | Why |
|---|---|---|
| `edit_inventory` | `view_inventory` | Fix shelf, Categories, Stocktake and Transfers all list the inventory first |
| `manage_qr` | `view_inventory` | QR tools, Scanner and Containers pick items from the inventory |
| `issue_direct_loan` | `view_inventory` | Direct handout picks the item from the inventory |
| `manage_machines` | job handover (`collect_service_request`) | Machine managers hand over their own finished jobs |

The role editor shows the included action ticked and locked, with "Included with ...". It is not
saved into the role: untick the action that includes it and it goes away again. A front-desk role
holding only `issue_direct_loan` still gets the narrow handover console.

On top of the role, **a section whose module is off is not shown at all** (for example no Machines
without `machines`, no Stocktake without `stocktake`, no Members without `membership`). Turning the
module back on brings the section and its data back.

**Email templates** lists only the messages a role may edit: hardware messages for `edit_inventory`,
printing and maintenance messages for `manage_machines` (limited to the machine types in its scope),
event messages for `manage_events` and booking messages for `manage_bookings`.
A machine role whose scope reaches none of them sees "No templates to edit".

**Reports** needs `view_audit`, `edit_inventory` or `manage_makerspace`; `view_inventory` alone does not
open it. **Overdue & problems** needs `view_audit`, and triaging a problem report there also needs
`edit_inventory`. **Direct handout** shows for `issue_direct_loan` or `return_request`: the new-handout
form needs `issue_direct_loan`, the Return button needs `return_request`, so a return-only role sees just
the handout list with Return. Someone who reaches a
makerspace only through an **organization** (no membership of their own there) gets no Dashboard,
Notifications or Machines in it; those pages follow makerspace membership.

**Settings** opens for `manage_makerspace` alone; it no longer also needs `view_inventory`. **Machines**
is hidden from a machine role whose machine scope reaches nothing (no type, machine or personal type
selected), because the server refuses its machine list; select a scope and the tab returns. **View
issue photo** / **View return photo** buttons, and the issue photo shown for comparison during a return,
appear only for roles holding `upload_evidence` — opening a stored photo needs it.

## Invitations, revoked members and verifiers

**An invitation must be accepted before you can approve it** — staff roles included. An address
that happened to match an existing account at invite time is not acceptance, so the request queue
(**Members → Requests**, or **Users → Invitations** with `membership` off) shows **Waiting for the
invitee to accept** and no Approve button until the invitee signs in and claims it. One exception
keeps no-SMTP self-hosts working: an invitee whose account email is unverified cannot claim at all,
so you can still approve them directly. Join requests are unaffected.

**A member you revoked cannot rejoin on their own.** On an *open* makerspace their Join becomes a
join request in your queue (marked as a rejoin in the audit log); approve or revoke it as usual. A
peer's referral cannot bring them back either. Re-admitting a revoked member raises a **fresh
membership dues charge** at the current price; earlier charges stay as history.

**Delegated verifiers.** Turning on *can verify* for a member gives them a **Verify members** section
in their member area: the space's unverified active members (name and username only, never their
own row) with a Verify button. Each verification is audited as `membership.verified`.

## Organization admins and organized events

People who hold an organization role see an **Organization** button in the console header (and on
the makerspace picker, even with no makerspace role at all). It opens a page outside any makerspace:

- **Profile** — editable with *manage organization profile*.
- **Invitations** and **Members** — with *manage organization members*: create a single-use invitation
  link (shown once; copy it then), revoke unused ones, and see who holds a role.
- **Organized events** — for an organization granted event management: every event your
  organizations organize, at every host makerspace.

It never appears for staff without an organization role, for superadmins (they use `/control/`), or on
a site pinned to one makerspace, whose staff session cannot reach organization data.

## Cancelling an accepted hardware request

Staff with `reject_request` in the request's makerspace can cancel an accepted request before any handover,
with a required reason of up to 500 characters. Cancellation permanently closes the request, releases its
accepted reservation and clears its optional container assignment. It keeps approval quantities, scans and
history. There is no public cancellation action, and handover actions alone do not grant it. The
`/control/` per-request review page requires explicit confirmation; there is no bulk cancellation.

In the API, reject-only staff can read pending and accepted requests and rejected/cancelled history.
Active loans require `issue_request` or `return_request`, so a return-only role can find what to take
back; it does not see the handover queue or history. Issue holders retain the full terminal history. A cancellation
refuses inconsistent or ambiguous pooled stock without making repairs. The reason is protected staff data;
audit history records who cancelled, when, and that a reason was recorded, without copying the reason.

## Which machines a person manages

**Manage machines** is the single role permission for machines and printing. Under **Users → Roles**,
save a new role (or save an existing role after enabling this permission), then reopen it and use
**Machine scope**. Select types such as **3D Printer** or individual machines. Role selections apply
to everyone holding that role; a type selection also covers machines of that type added later.

To give one person extra types, use **Users → People → Machine types** on their row. Their reach is
the role's types/machines **plus** their personal types. Personal types require a role that already
includes **Manage machines**; they never grant the permission themselves. With neither role nor
personal scope selected, a scoped manager manages nothing. The built-in Machine Manager starts
linked to every built-in type. A Space Manager always covers every machine, including future types.

Selecting an **individual machine** gives that role every setting of that machine: its details and
status, public listing, usage and error logs, linked consumables, operators, documents, maintenance,
warranty, retiring it, manual usage, stock reserved for it, and the service requests queued for it.
It does not reach other machines of the same type, and it does not reach what the whole type shares:
adding machines of that type, the type's pricing and settings, and **type-wide** consumable stock. That
shared stock is listed so the role's machines can draw from it, without Adjust stock or visibility
controls; **Add consumable pool** adds stock for one of the role's own machines instead. Select the
type when someone should manage all of it.

For **one Inventory Manager who also handles printing**, create a custom role starting from the
Inventory Manager preset and enable **Manage machines**. Save and reopen it, then select **3D Printer**
in Machine scope if everyone holding this custom role should manage printers. Alternatively leave its
shared scope empty, assign it to that person, and select **3D Printer** under their **People → Machine
types** action. The default Inventory Manager and everyone still assigned to it stay unchanged.

New or updated local `granted_actions` must not contain `manage_printing`: the API returns a field
validation error directing callers to `manage_machines` plus machine scope. The internal alias remains
implied for existing consumers. Migration `machines/0026` converts stored local printing grants and
binds null-role legacy print memberships to a bounded role; existing role, individual-machine and
personal selections are retained. Organization legacy grants stay unchanged and confer no machine
or machine-type manager authority; they are not translated into local roles.

Converted printing roles now follow the selected-type boundary for procurement and dashboard access.
A printing-only scoped manager no longer receives the broad notification inbox; a mixed inventory role
keeps its independent inventory access. Unassigned legacy printing procurement stays with scope-exempt
Space Managers (and other exempt administrators), rather than being assigned to a guessed type.

The Machines sidebar lists each reachable type and, for machine managers with `machine_service`
enabled, a **Type requests** link. Built-in printer requests also require `printing`. Requests
opens the job queue first, with Refresh, project details and attached files; manual usage and printer
reports remain on that page. Use **Machines & stock** for equipment and consumables. Both views link
to each other, and unfinished service drafts survive switching views. Collapsed navigation keeps
a requests icon for each eligible type. Operators and collection-only staff gain no management access.
When `printing` is disabled but machine services remain enabled, printer manual usage and its history
remain under **Machines & stock**; the requests queue stays unavailable.

## Front-desk (handover) roles

There is no built-in Guest Admin. Create a custom role under **Users → Roles** and give it only the
handout actions you want:

| Action | Lets them |
|---|---|
| `view_inventory` | See the inventory |
| `assign_box` | Open the accepted queue and assign a container to a request in scope |
| `issue_request` | Issue an accepted request with photo evidence and any required QR confirmations |
| `upload_evidence` | Upload issue and return photos for the makerspace |
| `issue_direct_loan` | Make a direct handout without a request |
| `return_request` | Take returns with a photo and remark |
| `collect_service_request` | Hand finished machine jobs to their owners |

Issuing and returning always need a photo. Give operators `upload_evidence` if they are expected
to complete handovers on their own. The role editor warns when an issue or return role lacks
this separate grant.

An issuer can confirm an existing container assignment without the assignment grant.
If the assignment changes after confirmation, the issuer must reload and confirm the new
revision. The container is optional, but once assigned it is held for that accepted request
and excluded from public checkout and direct handout until released.

For an assigned container, operators can confirm by camera, manual QR entry or list selection.
The audit distinguishes how confirmation was captured. On return, selecting a container or unit
from the list records the outcome without a physical scan.

At handover, enter the quantity actually issued for each item. For a voluntary reduction,
record a reason. The system releases the unissued sound units and keeps the approval for
history. Record broken units separately and choose the fix shelf or removal. Scan each
individually tracked unit issued or marked broken. If no units are being issued, a staffer
with `reject_request` can [cancel the accepted request](#cancelling-an-accepted-hardware-request).

A role holding only these actions gets a narrow console at `/guest-admin` with just **Requests**,
**Direct handout** and **Job handover**. Add any other action (for example `accept_request`) and the
person gets the full console instead.

## Limits that protect the defaults

- You can only grant actions you hold yourself.
- Only a superadmin can grant or assign a role carrying `manage_makerspace`, or change someone who
  already holds it. The Space Manager role must always keep `manage_makerspace`.
- `transfer_stock` and `manage_staff` are superadmin-only and cannot be given to any role.

## Stocktake approval

Counting and completing a stocktake needs `edit_inventory`. **Approving or applying** it needs
`manage_makerspace` (a Space Manager, or a superadmin outside a makerspace hidden from them). The
person who completed the count **may approve and apply it themselves**: a space with one Space
Manager does not need a second person. The record still shows who counted and who approved, and the
approval audit entry names both. Anyone else, an Inventory Manager included, is refused with:

> Approving or applying this stocktake needs manage_makerspace.

A completed count notifies with **Stocktake awaiting approval**. If a location, status or
stock balance changes after counting, the affected line is skipped on apply and needs a
recount. Legacy lines without sufficient location or status evidence also need a recount.

## Problem-report triage

Active staff with `edit_inventory` can open **Overdue & problems** for the selected makerspace
and settle problem reports from public returns. Open reports and stock settlement are available
with Reports disabled. Analytics and audit-log access still use their usual grants.

## Passwords

| Situation | What to do |
|---|---|
| Change your own password | Click your name in the sidebar → **Your account** → **Change password**. It signs you out everywhere else |
| Reset a staff member's password | **Users → People → Reset password**. Leave the field blank to generate one; it is shown once. They must change it at next sign-in |
| Forgot password | **Forgot password?** on the sign-in page emails a 6-digit code (valid 10 minutes, 5 attempts). Only shown when email is set up, and the Celery worker and beat must be running |
| Superadmin forgot their password | Use **Forgot password?** if email works; otherwise run Django's `changepassword` on the server (below) |

Who may reset whom: a superadmin, or someone holding `manage_makerspace` over **every** makerspace the
person belongs to. Nobody can reset a superadmin's password from the console, and a Space Manager
cannot reset another Space Manager's.

The first superadmin is created by setup. `setup_instance` has **no default password**: it needs
`--password` or `SETUP_SUPERADMIN_PASSWORD` and refuses otherwise. Rerunning it for an existing user
does **not** change that user's password.

```bash
cd /opt/spaceworks
scripts/spaceworks-compose.sh bundled run --rm --no-deps backend --role management \
  python manage.py changepassword admin
```

Add `-T` after `run` only if you are not at an interactive terminal (it prompts for the password).
