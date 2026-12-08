<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/banner-dark.svg" />
  <img src="docs/readme/banner.svg" width="100%" alt="Space Works. Run the space, not spreadsheets. Free, open-source makerspace software: inventory, machines, events, members. Self-hosted, open source, made in a makerspace." />
</picture>

<div align="center">

<p><b>Run the space, not spreadsheets.</b> Inventory, machines, events, bookings and members in one self-hosted place, with a trail behind every handover.</p>

<p>
  <a href="docs/self-hosting.md#upgrade-notes-manual-steps-per-release"><img src="https://img.shields.io/badge/version-1.0.0-006E63?style=flat-square&labelColor=142C2A" alt="Version 1.0.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-AGPL--3.0--or--later-006E63?style=flat-square&labelColor=142C2A" alt="Licence: AGPL-3.0-or-later" /></a>
</p>

<p>
  <a href="#documentation"><b>Documentation</b></a> ·
  <a href="https://spaceworks-labs.github.io/SpaceWorks-Design-System/"><b>Design system</b></a> ·
  <a href="#quick-start"><b>Get started</b></a> ·
  <a href="docs/screenshots/README.md"><b>Screenshots</b></a>
</p>

</div>

> **Hosting Space Works at your own makerspace?** Follow the
> **[official installer on `main`](https://github.com/SpaceWorks-Labs/SpaceWorks/blob/main/README.md#install-in-one-line)**
> to deploy a [published Space Works release](https://github.com/SpaceWorks-Labs/SpaceWorks/releases/latest).
> This repository is **TinkerHub's fork for TinkerSpace**, with extensive changes for its check-in roster,
> staff workflows, and production hosting. Releases for this edition are published by
> **[tinkerhub/SpaceWorks](https://github.com/tinkerhub/SpaceWorks/releases)**.

**Space Works is free, open-source software for running a makerspace.** It manages the space's
inventory, machines, events, bookings and members: what you own, where it is, how much is left, who
is using it, and how every request, machine job, event and booking moves from start to finish. Every
physical handover leaves evidence (a photo, a remark, QR scans where the item or container is tracked,
and an audit entry), so equipment stays traceable to people. One self-hosted deployment can run
**many makerspaces**, each with its own inventory, public URL, staff, chat alerts, QR namespace and
audit scope. Each space turns on only the modules it uses. Space Works started in the
**TinkerSpace Kochi** community, and this edition is the one TinkerSpace runs.

## A look around

Captured from 1.0.0 with synthetic demonstration data in November 2026, in the Space Works design system.
GitHub shows the dark captures when your theme is dark. The [screenshot gallery](docs/screenshots/README.md)
lists every capture, including the October 2026 set from before the design system.

<table>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/2026-11/public-catalogue-dark.png"><img src="docs/screenshots/2026-11/public-catalogue-light.png" alt="A makerspace's public inventory: search, category chips, item cards with availability, and the member borrowing panel." width="480"></picture><br><b>Browse a space's tools and request them online</b></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/2026-11/staff-dashboard-dark.png"><img src="docs/screenshots/2026-11/staff-dashboard-light.png" alt="The staff dashboard: tiles for requests awaiting issue, pending payments, overdue loans, problem reports, prints and maintenance." width="480"></picture><br><b>See what needs attention right now</b></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/2026-11/requests-queue-dark.png"><img src="docs/screenshots/2026-11/requests-queue-light.png" alt="The staff Requests page: pending review, an accepted request ready for handover with Issue, and active loans." width="480"></picture><br><b>Review, issue and take back borrow requests</b></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/2026-11/item-editor-dark.png"><img src="docs/screenshots/2026-11/item-editor-light.png" alt="The item editor: name, tracking mode, category, description, staff-only storage location and public page settings." width="480"></picture><br><b>Keep every item's details and live counts</b></td>
</tr>
<tr>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/2026-11/machines-dark.png"><img src="docs/screenshots/2026-11/machines-light.png" alt="The Machines page: machine types with their machine counts, and the setup section for types and pricing." width="480"></picture><br><b>Run shared machines, operators and service requests</b></td>
<td width="50%" valign="top"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/2026-11/settings-dark.png"><img src="docs/screenshots/2026-11/settings-light.png" alt="Makerspace settings: a settings search, grouped tabs and the branding section." width="480"></picture><br><b>Set up the space in one searchable place</b></td>
</tr>
</table>

## Quick start

**Running Space Works at your own space?** Follow the [official quick start on `main`](https://github.com/SpaceWorks-Labs/SpaceWorks/blob/main/README.md#quick-start)
to install the latest published Space Works release.

**Working on this edition?** You need Git, Docker and a recent Docker Compose plugin; Docker supplies the
application toolchains. Clone with submodules, because the design system at
`frontend/vendor/spaceworks-design-system` is a git submodule the frontend cannot build without:

```bash
git clone --recurse-submodules https://github.com/tinkerhub/SpaceWorks.git
cd SpaceWorks
cp .env.example .env
# Configure .env as described in .github/DEVELOPMENT.md; do not commit credentials.
./scripts/dev-docker.sh up -d --build
```

Default development addresses are the public frontend at `http://localhost:5000`, the API at
`http://localhost:8000/api`, Swagger at `http://localhost:8000/docs/` and the superadmin control plane at
`http://localhost:8000/control/`. Local overrides may change these ports. Staff use the frontend's `/admin`
routes; `/control/` is a separate superadmin surface.

**Operating this edition?** Read [Hosting](#hosting) before changing a live installation.

## Who it is for

- **Makerspaces, hackerspaces, fab labs and community workshops** that lend equipment and run shared
  machines, and want to stop tracking them in spreadsheets and chat threads.
- **Spaces with walk-in communities**, like TinkerSpace, that need attributable handovers without asking
  every visitor to keep an account: borrowing can be gated on a verified upstream check-in instead.
- **University labs and institutional workshops** that need named accountability for every item
  that leaves the shelf, and may already have their own identity provider.
- **Networks of spaces** (a city network, a university, a chain) that want one deployment, separate
  spaces, and organization-level staff who can act across them.

## What you can do

Grouped the way a space actually works. What each part adds, and what happens without it, is in
[Modules](docs/MODULES.md).

### Manage your inventory

- A **catalogue of everything the space owns**: items, categories, images, item codes and storage
  locations, with counts kept by one availability service (available, reserved, issued, damaged, lost)
  that never lets stock go below zero.
- **Track each item the way it needs:** by quantity, or as **individually tracked units** with their own
  QR code and history. Adding units to a unit-tracked item adds real stock.
- **Containers** for boxes, shelves and rooms, with moves between locations.
- **QR codes** for containers, items and units: generate, print, revoke and rebind them, and print
  labels in batches.
- **Spreadsheet import** with column mapping, preview and commit; **stocktakes** with variance review;
  and **stock transfers** within a space or between spaces.
- A **"to buy" list** with receipts, a **fix shelf** for items waiting on repair, warranty records and an
  inventory ledger.
- A **public catalogue** per space, with per-item control over what visitors see: an exact count, a
  status label, no availability, or no listing at all.

### Lend and hand over

- **Borrow requests** that staff review, issue, partially return, return or close with an issue.
  Staff can cancel an accepted request before anything is handed over.
- **Three ways to let people request**, chosen per space: signed-in members, an opted-in account-less
  flow, or a **verified upstream check-in** that matches a typed name against the space's check-in roster
  (a presence filter, not authentication). See [check-in mode](docs/checkin-mode.md).
- **Direct handouts** at the desk to a member or a named **walk-in**, and optional **QR self-checkout and
  self-return** of eligible tools.
- **Evidence on every handover.** Reviewed requests need an issue photo; an assigned container needs its
  scan, and individually tracked units always need theirs. Returns need a photo and a remark. Photo bytes
  can expire under a retention policy while the immutable metadata, remarks, scans and audit trail remain.
- **Overdue and problem tracking**, with problem reports that can close a request with an issue and
  connect it to the borrower's access status.

### Run your machines

- A **machine registry** with operators, images, documents, usage, consumables and warranty records.
  3D printers, laser cutters, CNC mills and routers, vinyl cutters, PCB mills and resin printers come
  built in, and a space can add **its own machine types**.
- One **service queue**: members choose a machine type and describe the job, staff assign a machine, run
  it, record consumption and usage, and hand the finished job back.
- **3D printing** intake on top of the service queue, with spools, filament use and slicer estimates.
- **Preventive maintenance** schedules, reactive work orders, logs and documents.
- **Machine scope per staff role**, plus extra machine types for one person, so each Machine Manager sees
  only their machines.

### Events and bookings

- **Events:** one-off and recurring series, registration with waitlists, staff registration, QR door
  check-in with an offline roster and PIN stations, feedback, attendance certificates, badges,
  `.ics` downloads and a member calendar feed, and **collaborative events** shared with other spaces.
- **Bookings:** bookable resources with rules, staff bookings and public self-booking.

### Members, money and messages

- **Membership:** join requests, waivers, referrals, member activity, opt-in maker profiles and a
  consent-based member directory, plus **presence** check-in with an advisory geofence.
- **Sign-in** with a password, Google, Apple, your own OpenID Connect provider or a phone code, each
  switchable; or run without member accounts using staff-created walk-in records.
- **Payments** through Stripe or Razorpay for machine jobs, bookings, events and membership dues, each
  behind its own switch, with counter settlement and reconciliation.
- **Notifications** in an in-app inbox and by email, Telegram, Slack, Mattermost and Discord, routed to
  the rooms and recipients you choose. See [notification setup](docs/notifications-setup.md).
- **Reports:** dashboards, a report registry and CSV/XLSX exports.

### Run it with confidence

- **Append-only audit logs** and immutable evidence and QR scan records.
- **Per-makerspace, per-action access**, custom roles and organization accounts, plus a separate
  superadmin control plane at `/control/`.
- **Encrypted per-space integration secrets**, write-only in the console.
- **Backups and restore**, data exports, and an encrypted tenant migration to move one space onto its own
  server.

## Modules

A makerspace only carries the parts it uses. This edition ships **31 modules**: **6 core** modules that
are always on (the public inventory, request workflow, staff admin, evidence uploads, QR management and
the scanner), because the handover rules depend on them; **payments**, which is on by default; and
**24 opt-in** modules. The console groups them into areas:

| Area | Modules |
| --- | --- |
| **Inventory** *(always on)* | [`public_inventory`](docs/MODULES.md#public_inventory), [`request_workflow`](docs/MODULES.md#request_workflow), [`staff_admin`](docs/MODULES.md#staff_admin), [`evidence_uploads`](docs/MODULES.md#evidence_uploads), [`qr_management`](docs/MODULES.md#qr_management), [`scanner`](docs/MODULES.md#scanner), [`asset_units`](docs/MODULES.md#asset_units), [`containers`](docs/MODULES.md#containers), [`bulk_import`](docs/MODULES.md#bulk_import), [`stock_transfers`](docs/MODULES.md#stock_transfers), [`qr_print_batches`](docs/MODULES.md#qr_print_batches), [`guest_handover`](docs/MODULES.md#guest_handover), [`procurement`](docs/MODULES.md#procurement) |
| **Stocktake** | [`stocktake`](docs/MODULES.md#stocktake) |
| **Machines** | [`machines`](docs/MODULES.md#machines), [`machine_service`](docs/MODULES.md#machine_service), [`printing`](docs/MODULES.md#printing), [`maintenance`](docs/MODULES.md#maintenance) |
| **Events** | [`events`](docs/MODULES.md#events) |
| **Bookings** | [`bookings`](docs/MODULES.md#bookings) |
| **Membership** | [`membership`](docs/MODULES.md#membership), [`member_accounts`](docs/MODULES.md#member_accounts) |
| **Notifications** | [`notifications`](docs/MODULES.md#notifications), [`email`](docs/MODULES.md#email), [`telegram`](docs/MODULES.md#telegram), [`slack`](docs/MODULES.md#slack), [`mattermost`](docs/MODULES.md#mattermost), [`discord`](docs/MODULES.md#discord) |
| **Reports** | [`reports`](docs/MODULES.md#reports) |
| **Payments** | [`payments`](docs/MODULES.md#payments) *(on by default)* |
| **Mobile apps** | [`mobile`](docs/MODULES.md#mobile) |

Uninstalling a module hides its surfaces and **keeps its data**; deleting a module's rows is a separate,
superadmin-only step (see [deleting a module's data](docs/MODULES.md#deleting-a-modules-data)). Narrower
switches inside a module, such as self-checkout or each payment area, are
[features](docs/MODULES.md#features-the-level-below-a-module) a Space Manager controls.

### How modules connect

```mermaid
flowchart LR
    accounts["member_accounts"]
    mobile["mobile"]
    membership["membership"]
    events["events"]
    bookings["bookings"]
    service["machine_service"]
    printing["printing"]
    pay["payments<br/>Stripe or Razorpay"]

    mobile ==>|requires| accounts
    events ==>|requires| membership
    bookings ==>|requires| membership
    printing ==>|requires| service

    service -.->|payments.machines| pay
    bookings -.->|payments.bookings| pay
    events -.->|payments.events| pay
    membership -.->|payments.membership| pay
```

Solid thick arrows are hard requirements: a space cannot install the first module without the second,
and cannot remove the second while the first is installed. Dashed arrows are payment areas: each one
charges only while `payments` is installed, the payments master switch and that area's switch are on,
and provider credentials are configured. The rules come from
`backend/apps/makerspaces/module_registry.py` and `backend/apps/makerspaces/capabilities.py`.

## Limits

Lists use 24 results per page. Inventory imports accept at most 5,000 rows and 5 MiB. Evidence photo
retention can be set from 30 to 3,650 days (365 by default). Resource quotas for managed hosting are
dormant on a self-hosted deployment.

## Hosting

Space Works is built to be **self-hosted on your own server**. The
[official hosting guide on `main`](https://github.com/SpaceWorks-Labs/SpaceWorks/blob/main/docs/README-HOSTING.md#hosting)
covers independent makerspaces. Keep the release archive, container images, and host scripts from the same
published edition and release.

TinkerSpace runs this edition on one server: a push to `main` passes CI, publishes release images, and a
self-hosted runner on the server backs up the database, pulls the new images, migrates, restarts and
rolls back if the readiness check fails. The runbook is [Deploy on AWS EC2](docs/deploy-ec2.md).

| Read this | When you want to |
| --- | --- |
| [Self-hosting guide](docs/self-hosting.md) | The production reference: Compose, HTTPS, environment, backups and per-release upgrade notes |
| [Deploy on AWS EC2](docs/deploy-ec2.md) | Install this edition on one Ubuntu server with automatic redeploys from `main` |
| [Setting up Space Works](docs/setup-for-makerspaces.md) | A plain-language walkthrough, no technical background needed |
| [Production deployment](docs/deploy-production.md) | Managed Postgres, a hosted API and static frontend hosting |
| [Netlify and API split deployment](docs/deploy-netlify.md) | Serve the website separately, with origin, CORS and browser-facing storage settings |
| [SaaS deployment](docs/deploy-saas.md) | Many spaces behind Caddy, with platform subdomains and verified custom domains |

Keep the database, private storage, encryption keys and backup verification material together in your
recovery plan. A successful local test run does not replace a deployment-specific restore drill.

After install, open `/` to find or open your makerspace. The staff console is at `/admin`, the API at
`/api`, and the superadmin-only Django control plane at `/control/`.

## Architecture

```mermaid
flowchart LR
  browser([Browser]) --> web["Website<br/>React 19 · Vite"]
  web --> api["API<br/>Django 6 · DRF"]
  api --> db[("PostgreSQL 16")]
  api --> redis[("Redis")]
  api --> s3[("Silo / S3<br/>private evidence")]
  worker["Celery worker + beat"] --> db
  worker --> out["Email · chat · push"]
  redis --> worker

  classDef core fill:#006E63,stroke:#142C2A,color:#FFF4E8
  classDef service fill:#FFF4E8,stroke:#006E63,color:#142C2A
  class api,web core
  class db,redis,s3,worker,out service
```

The website is a thin client over an API built from deep modules. Two rules hold the system together:
**one workflow module owns every request state transition**, and **one availability module owns all
quantity math**, so stock can never go below zero and every handover is audited the same way. Every
query for staff is scoped to a makerspace through the access-control module. Telegram is an outbound
alert channel only; decisions are made in the staff console or `/control/`.

**Stack:** Django 6 + DRF · React 19 + Vite 8 + Tailwind CSS 4 + TypeScript (TanStack Query v5, Radix UI) ·
PostgreSQL 16 · Celery + Redis · Silo (S3-compatible MinIO fork) · django-unfold admin ·
drf-spectacular / OpenAPI. Delivered as two Docker images (`spaceworks-backend`, `spaceworks-frontend`).
Read [ARCHITECTURE.md](ARCHITECTURE.md) for request flows, tenancy and the module map.

## API

Every endpoint is documented in OpenAPI. The API server serves Swagger UI at `/docs/`, ReDoc at `/redoc/`
and the schema at `/schema/`; the versioned API lives under `/api/v1/`. To connect another system with
scoped, signed clients, read the [API client protocol](docs/api-client-protocol.md).

## Roles and access

Access is per makerspace and per action: a role is a list of actions, and every check asks whether the
person holds the action. The platform **Super Admin** is global; each makerspace starts with four
protected default roles:

| Role | Scope |
| --- | --- |
| **Space Manager** | Makerspace administration, settings, staff and domain workflows |
| **Inventory Manager** | The full hardware lifecycle; no printing, staff or makerspace settings |
| **Machine Manager** | Machines, including printing, for all or selected machine types |
| **Member** | Community membership without staff actions |

A Space Manager can rename or narrow these and create **custom roles** from actions they hold. Front-desk
**handover** staff get a custom role holding the handout actions: they issue accepted requests, create
direct handouts, process returns and upload evidence through the same workflow. Organizations can grant
selected actions across linked spaces. See [staff roles](docs/staff-roles.md).

## Design system

The frontend follows the **[Space Works Design System](https://github.com/SpaceWorks-Labs/SpaceWorks-Design-System)
v2.6.0**, vendored as the git submodule `frontend/vendor/spaceworks-design-system`. Its rules: neutral first,
accent second, and one bold moment per layout.

| | Colour | Hex | Used for |
| --- | --- | --- | --- |
| <img src="docs/readme/swatch-deep-ink.svg" width="48" height="24" alt="" /> | Deep Ink | `#142C2A` | Text, structure and depth |
| <img src="docs/readme/swatch-warm-cream.svg" width="48" height="24" alt="" /> | Warm Cream | `#FFF4E8` | The light page, and text in dark mode |
| <img src="docs/readme/swatch-maker-teal.svg" width="48" height="24" alt="" /> | Maker Teal | `#006E63` | Primary actions, links and focus |
| <img src="docs/readme/swatch-workshop-orange.svg" width="48" height="24" alt="" /> | Workshop Orange | `#FF7447` | Emphasis, with an ink label; never text |
| <img src="docs/readme/swatch-citron.svg" width="48" height="24" alt="" /> | Citron | `#DFFF8F` | Success, the staff sidebar and dark-mode focus |
| <img src="docs/readme/swatch-sky-blue.svg" width="48" height="24" alt="" /> | Sky Blue | `#B5CDFF` | Supporting information |
| <img src="docs/readme/swatch-warm-yellow.svg" width="48" height="24" alt="" /> | Warm Yellow | `#FFD447` | Warnings and small highlights |

- **Type.** Open-licence fonts only: Outfit for headings and text, Unbounded for one short accent per
  layout. The design system's display face, Gilroy, is not shipped, because its licence forbids
  redistributing the font. GitHub controls Markdown body fonts here; the app loads the approved fonts.
- **Logo and banners.** The light and dark README banners and the app's horizontal wordmarks match
  the official `dev` assets. See the upstream
  [brand guide and logo masters](https://github.com/SpaceWorks-Labs/SpaceWorks/tree/dev/docs/brand).
  The browser tab uses the Tinker Space mark.
- **Voice.** Clear, warm and specific.

Read [DESIGN.md](DESIGN.md) for how the app uses the system and [design provenance](docs/design-provenance.md)
for versions and licences.

## Documentation

| Read this | When you want to |
| --- | --- |
| [Modules](docs/MODULES.md) | Decide what to turn on, and what happens without each module |
| [Staff roles](docs/staff-roles.md) and [item codes](docs/item-codes.md) | Set up staff and label stock |
| [Check-in mode](docs/checkin-mode.md) and [notification setup](docs/notifications-setup.md) | Configure borrowing by check-in and alerts |
| [Self-hosting](docs/self-hosting.md) and [advanced configuration](.github/ADVANCED.md) | Run it in production |
| [Development](.github/DEVELOPMENT.md) and [repository workflow](docs/DEV-WORKFLOW.md) | Run from source and run the tests |
| [Source map](docs/SOURCE-MAP.md), [invariants](docs/INVARIANTS.md) and [project status](docs/PROJECT-STATUS.md) | Find the code and the rules you must not break |
| [Project history](docs/PROJECT-HISTORY.md) and [changelog](CHANGELOG.md) | See when and why things changed |
| [Screenshot gallery](docs/screenshots/README.md) and [production-readiness audit](docs/audits/2026-10-29/CHANGE-REPORT.md) | See captures and the latest verification record |

## Contribute to this edition

Space Works is a collaborative project for the makerspace community, and **contributors are very
welcome**. Start with a focused change: reproduce a bug, improve a confusing screen, add a missing
behavioural test, or clarify documentation. You do not need to understand every module first.

1. Read the [contribution guide](.github/CONTRIBUTING.md) and [code of conduct](.github/CODE_OF_CONDUCT.md).
2. Fork this repository and branch from the latest `dev`.
3. Follow the [development setup](.github/DEVELOPMENT.md) to run the application locally.
4. Read the architecture rules in [AGENTS.md](AGENTS.md) and the [source map](docs/SOURCE-MAP.md). Open the
   relevant invariant section before changing a workflow.
5. Reproduce the behaviour, make the smallest useful fix, and run the relevant checks. Include the commands
   and results in your pull request; report environmental failures explicitly.
6. Open a focused pull request against `dev`, explaining the problem, resulting behaviour and validation.
   Use the [pull request template](.github/PULL_REQUEST_TEMPLATE.md).

For improvements that apply to other makerspaces, forward the focused change and its tests in a
pull request to [the official `dev` branch](https://github.com/SpaceWorks-Labs/SpaceWorks/tree/dev)
and link the related TinkerHub issue or pull request. This repository handles TinkerSpace-specific work.
Report security concerns through the
[security policy](.github/SECURITY.md), not in a public issue. **No CLA is required**: by opening a pull
request you agree your contribution is offered under the project's AGPL-3.0-or-later licence
(inbound = outbound).

### Testing

The [development guide](.github/DEVELOPMENT.md) covers the database-owner and encryption-key requirements
for backend tests. Use **Node 20** for the frontend tests and plain `tsc -b` for type checking. Run only one
pytest process per test database. GitHub CI runs only `pip-audit`, so run the relevant suites locally
before you push.

### Find the code

| Path | Responsibility |
| --- | --- |
| `backend/apps/` | Django models, API boundaries, permissions and workflow services. |
| `frontend/src/features/` | Public and staff screens, mutations and server-state handling. |
| `frontend/src/components/` | Shared UI primitives and application chrome. |
| `frontend/vendor/spaceworks-design-system/` | The design-system submodule: tokens, fonts, motion and logos. |
| `backend/tests/` and frontend `*.test.*` files | Behavioural and regression coverage. |
| `docs/` | Operator guides, architecture, invariants and audit records. |
| `scripts/` and `deploy/` | Host operations, deployment and recovery entry points. |

## Licence

Space Works is **free and open source software**, licensed under the
[GNU Affero General Public License v3.0 or later](LICENSE) (`AGPL-3.0-or-later`). In plain language:

- You can use, study, change and share it, for **any** purpose, commercial or noncommercial.
- If you share it, or a modified version, you share the source under the same licence.
- **If you run a modified version and let users interact with it over a network**, you must offer
  those users the corresponding source code of your modified version too.
- It comes with no warranty.

Read the licence text for its exact terms. See [NOTICE](NOTICE) for attribution and third-party licences.
The fonts the app ships keep their own licence (SIL Open Font License; see
`frontend/vendor/spaceworks-design-system/fonts/LICENSES/`) and are not covered by the AGPL.

Thank you to the people contributing code, documentation, bug reports and operational experience.
See the [contributor credits](.github/CONTRIBUTORS.md) and the
[TinkerHub repository contributor graph](https://github.com/tinkerhub/SpaceWorks/graphs/contributors).
