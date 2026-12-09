# SpaceWorks Invariants (do not regress)

> **This is the reference half of `CLAUDE.md` / `AGENTS.md`.** Those two files carry orientation,
> the Hard Rules and the engineering conventions and are loaded into every agent session; this file
> carries the long-form load-bearing rules and is read **per area, on demand** — open the subsection
> covering what you are touching, not the whole document. It was split out when `CLAUDE.md` crossed
> the harness's memory-file size warning; nothing was dropped in the move.
>
> **`CLAUDE.md` and `AGENTS.md` must stay byte-identical to each other.** This file has no twin —
> both of them point at it by path, so edit it in place.

The load-bearing rules, grouped by area. These were established across many shipped batches and matter
beyond any single module. Read the subsection covering what you are touching.

## Cross-cutting invariants (from shipped batches)

**Item codes (`apps/inventory/item_codes.py`).** Only the parts are stored —
`Makerspace.item_code_prefix` (unique platform-wide, `uniq_makerspace_item_code_prefix`; derived from
the name when blank, a clash keeps the first letter and moves the second), `Category.code` (unique per
makerspace when set) and `InventoryProduct.code_letter` — and the full code is assembled on read. Never
store or cache the assembled code. Letters come from `Category.code_sequence` under a row lock in
`issue_letter` and are **never reused**; `InventoryProduct.save()` is the one writer (a partial save that
does not name `category` keeps its letter; a new row arriving with a letter — an import — keeps it).
Tenant import re-derives a prefix that collides on the target. The standard category list lives in
`apps/inventory/categories.py`, migration `inventory 0010` (frozen copy) and the frontend
`categoryStandard.ts`; keep them in step.

**Self-host vs managed SaaS (all managed features dormant by default).** `PLATFORM_DOMAIN_SUFFIX`
blank/whitespace ⇒ `domain_verification.is_self_host()` is True ⇒ **every managed feature is inert**
and single-domain behavior is byte-for-byte unchanged (self-hosters unaffected). Self-host trusts a
superadmin-set custom `frontend_domain` immediately (no DNS TXT challenge — the challenge only ever
defended the shared managed box). The self-host branch is strictly superadmin-only (the staff-origin/
CORS allowlist is process-global; letting any tenant set a trusted origin is a cross-tenant token-theft
vector). Managed mode adds `<slug>.space-works.tech` provisioning + tenant self-serve custom domains on one
shared instance (no per-tenant DB). **VERIFIED is the trust gate** — a `frontend_domain` grants CORS/
staff-origin/bootstrap/Host/TLS trust only when `frontend_domain_status=VERIFIED` and non-archived.

**Managed fair-use limits (dormant on self-host).** `apps/makerspaces/limits.py` `resource_limit(ms, key)`
(self-host → None = unlimited; per-space `resource_limit_overrides` JSON, else `MANAGED_RESOURCE_LIMITS`)
+ `check_quota(ms, key, *, adding)` called **inside each creation service's `transaction.atomic()`**
(self-locks the makerspace row; raises DRF 400 `{"limit": …}` / typed `limit_reached` at cap). Storage
counter (`add_storage`/`free_storage`) charged at finalize; `recompute_storage` management command is the
authoritative reconciler. Email daily cap via `integrations.DailyEmailCounter`.

**Warranty/receipt quota provenance (unreleased).** Only an actual finite managed storage debit
creates local proof in the immutable document-added audit event. Explicit or cascading document
deletion may release that debit once, after successful deletion of a nonempty accepted data-version
snapshot and an unreferenced-key check under retained source/storage exclusion. Legacy, foreign,
source-prefixed or unproven events, failed/empty/marker-only snapshots grant no invented credit.
Procurement module purge freezes only proven receipt obligations while managed accounting is active and revalidates the original event
after byte-first strict cleanup, settling release, graph and checkpoint in the same durable transaction;
later receipt cleanup does not refund again. A pending payable receipt refuses graph settlement after
accounting mode or provenance changes; a new self-host purge keeps the legacy zero-credit shape.
Whole-tenant purge deletes the Maker and needs no extra
refund. `recompute_storage` preserves each valid live unreleased proof's amount even when HEAD sees
missing or changed bytes; legacy/unproven documents retain HEAD-only reconciliation. There is no
automatic callback retry queue: ordinary deletion failures stay conservative and operators can use
the existing `recompute_storage` command for reconciliation. Unfinished module purges retain their
explicit receipt retry and block reconciliation until resolved. Self-host/unlimited behavior and billing are unchanged.

**One domain per makerspace.** `Makerspace.frontend_domain` (case-insensitively unique) is the single
frontend-registry field (the old per-type `TenantFrontend` model is deleted). Two origin helpers in
`platform.py`: `makerspace_staff_origins` (ONLY the exact `https://<frontend_domain>`, feeds refresh/
logout CSRF + the origin→tenant guard) vs `makerspace_public_origins` (that ∪ `cors_allowed_origins`,
feeds general CORS + publishable-key validation) — so an API-client/public origin can make
publishable-key calls but **can never mint a staff session**. `origin_scope.py` hard-scopes a browser
staff request to its domain's makerspace; origin-less (server) requests fall back to `MakerspaceMembership`.
**Every `api/v1/admin/` route is classified exactly once** — kwarg-scoped, query-scoped, body-scoped,
global or blocked — by `tests/makerspaces/test_origin_scope_d3.py`, so a new admin route fails the build
until someone decides; blocked routes (platform surfaces, organizations, deployment aggregate reports) are
proven refused on a tenant origin. A row whose tenant field is NULL (a global API client, a deployment
backup archive) resolves to no tenant and is refused. `ORIGIN_FILTERED_ROUTES` (the fixed-role staff
manager lists) are admitted without a target **only** because their view narrows the queryset to the
origin's makerspace whenever one is active (proven per list for a Space Manager in two tenants by
`test_origin_scope_d4.py`). **Body-scoped QR routes** carry no tenant in the path: `BODY_TARGET_ROUTES`
(`qr-boxes`, `qr-containers`, `qr-tools`) take their target from the serializer-required body
`makerspace_id`, and a hintless request is refused rather than guessed; `QR_PAYLOAD_ROUTES` (`qr-resolve`,
`qr-scan`) take it from the scanned payload's own `QrCode` row (payloads are globally unique), so tenant
A's site can never resolve or scan tenant B's label. A foreign, missing or unknown payload is the **same
plain 403** — no "not found" that would differ by tenant — and nothing (no scan event) is written. Both
sets are recognized **only** in `request_route_targets` (origin/native checks), never in
`_authoritative_route_targets`, so the tenant-migration gate's locking for these routes is unchanged.
`admin-asset-warranty` is an ordinary `MODEL_LOOKUPS` entry on `InventoryAsset`. All of these were
blocked until D4, which made every QR handover flow a 403 on a tenant-origin production site.

**Shared portal discovery never grants origin trust.** Browser staff auth payloads may include a
server-derived `staff_context` only after validated staff-session issuance, or on `/auth/me` for a
staff token. Global Platform controls require an active global identity and explicit
`PLATFORM_STAFF_ORIGINS` trust; an unregistered origin that happens to resolve to no tenant is not
platform authority. Missing context fails closed. `/admin/platform` is independent of a selected
makerspace, while its makerspace list still uses the existing RBAC, origin and servability filters.
Identity refresh fences stale controls separately from makerspace-list loading or failure. Stripe
Connect additionally requires managed hosting and an active payments runtime. Member, native,
claim and member-only OIDC callback responses do not gain staff context.
Platform is a global destination, never a remembered makerspace tab: visiting it preserves the
last valid workspace tab, and legacy stored `platform` values cannot redirect a makerspace entry away.

A blank `frontend_domain` uses the shared frontend's `/m/<slug>` and `/m/<slug>/admin` routes; a
dedicated domain remains optional and exclusive. Dedicated frontend bindings do not offer those
paths as a way to escape their makerspace. `hidden_from_central_directory` controls public directory
listing, not privacy or global staff authority. Register shared-host operator trust before clearing
an old tenant binding, and start a fresh staff session after changing that trust.

**Superadmin access is a HARD block, not a soft hide.** `Makerspace.superadmin_access_enabled=False`
excludes the space for a GLOBAL superadmin across `rbac.can`/`scope_by_action`/`makerspaces_for_action(s)`
etc. (a superadmin with an explicit membership keeps only that role's actions). Status contract: hidden
→ **403** on action/permission-gated endpoints, **404** on object-lookup detail + re-enable PATCH,
**empty 200** on scope-filtered lists. Existence stays visible as a slim row (governance). True→False is
rejected unless Platform Email is configured (forgot-password recovery). Re-enable is space-manager-only.
Break-glass: superadmin may create a fresh SPACE_MANAGER / reset a hidden-only SM. Application-layer only
(DB/`manage.py` access always overrides).

**Makerspace archive → purge (superadmin, `/control/` only).** `Makerspace.archived_at` is the
single soft-delete flag; archive scoping is threaded through central rbac + all aggregates + public +
token-status surfaces (archived is invisible everywhere but `/control/`). `lifecycle.py` is the single
lifecycle source. **Purge** is break-glass and byte-first. A dedicated confirmed POST owns the host
operation lock and verified exclusive source boundary. It commits irreversible `purge_started_at`
and an immutable global intent audit, then waits for the frozen presign drain deadline through an
explicit later retry. No unarchive or ordinary writes are allowed after intent. Storage origin,
namespace/typed-reference closure and every version are checked before deleting bytes, outside
application transactions. Any storage failure retains the graph and intent for retry. A final short
`transaction.atomic()` rechecks authority, suspends immutability triggers **transaction-scoped**, and
deletes the full `PROTECT` object graph in verified dependency order together with the receipt and
final global audit.

`PurgeReceipt` preserves immutable identifier-only origins/keys/namespaces after graph removal. It
has no Maker/User FK, never schedules work, and is never an automatic restore-time deletion job.
Only an active-superuser CSRF-protected POST may retry cleanup, after proving raw tenant absence,
current recovery generation, unchanged physical origins and no current/global/coordination references.
That rare retry holds unscoped and all-current-tenant exclusive source locks to exclude publication.
A storage check records its time; presign expiry alone does not prove an already-admitted upload
cannot finish later. Retain receipts indefinitely. Tenant exports omit them, compound backups omit
their authority, and recovery irreversibly invalidates any surviving raw/legacy receipt before readiness.
- Self-host: `SET LOCAL session_replication_role='replica'` (all triggers off; FK off — ORM does
  CASCADE/SET_NULL in Python).
- Managed Postgres (`MANAGED_POSTGRES=True`, e.g. Supabase forbids `session_replication_role`):
  `SET LOCAL app.allow_immutable_delete='on'` (only OUR immutability triggers bypass; FK stays on).
- **Every append-only/immutability trigger is purge-aware**: DELETE allowed only under GUC
  `current_setting('app.allow_immutable_delete', true)='on'`; UPDATE always blocked (audit/0003 style).
  A new PROTECT-FK + immutable model must add itself to the purge graph **and** the drift-guard.

**Archiving a makerspace must never strand its members' money (phase 1 of the five open items).**
`Payment.makerspace` outlives archival and `member_payment_queryset` deliberately never filtered
`archived_at`, but four separate gates defeated that intent. Fixing only the obvious one would have
been **worse than doing nothing**, which is the lesson worth keeping here.
- **THE PER-MAKERSPACE WEBHOOKS MUST SETTLE AFTER ARCHIVAL, and this was a live money-loss bug.**
  `StripeWebhookView`/`RazorpayWebhookView` looked the tenant up with `archived_at__isnull=True` and
  404'd. Since `MemberPaymentCheckoutView` has **no membership gate at all**, a member could already
  reach checkout for an archived space, have Stripe take the money, and have the callback refused —
  the charge stayed PENDING forever and the member was out of pocket. The 404 never prevented the
  charge, only the **recording** of it, so it directly contradicted the documented "webhook always
  settles / a real charge is never stranded" invariant. Archived is no longer refused: the public
  code is **addressing**, the unchanged per-space signature secret is **authorization**, and a purged
  row still 404s naturally because it is gone. Its origin is worth knowing before anyone
  "restores" it: both the filter and the test asserting it landed in `92eda37`, whose webhook was
  **verify-only** — it settled nothing, so refusing cost nothing. Settlement arrived in C.3 and
  nobody revisited the filter.
- **`member_activity_service.active_member_memberships(user)` is the ONE identity predicate**, and it
  deliberately does not filter archival — each caller applies its own rule (`active_membership` adds
  the archived filter, `payments.member_access` does not). It lives in `makerspaces`, not `payments`,
  because `apps.payments` is separable and a tombstoned deployment must still resolve member identity.
  An `include_archived=` flag was rejected: it would put a security-relevant relaxation in reach of
  every caller. So was restating the predicate in `payments` — that shipped briefly and produced two
  copies of the same five-part check in two apps, which is drift nobody notices until an audit.
- **`member_payment_actor` is payments-only and must NEVER grow a waiver gate.** `active_membership`
  never checked the waiver (that is `presence.guard.require_active_member`); adding one would let a
  newly revised waiver block someone from **discharging an existing debt**, recreating the stranding.
- **An API fix alone does not reach anybody.** `platform.resolve_frontend` and
  `views_memberships.MyMembershipsView` both exclude archived, and `MemberArea`'s payments query is
  gated on both, so the fixed endpoint had no route to it. The answer is the narrow
  `GET /member/archived-payments` discovery endpoint plus a `/member/archived` page that depends on
  **authentication only** — never on `bootstrapTenant` or `/memberships/me`. **Do NOT widen those two
  instead**: they would resurrect the archived space across every unrelated feature.
- **The discovery LINK must survive a failed bootstrap, and that is pinned by a test rather than by
  reading.** `MemberArea` does not early-return when `bootstrapTenant` rejects — it renders an error
  panel *inside* the shell — and the archived banner sits above every bootstrap-dependent section, so
  central `/member` still offers the link to a member holding nothing but an archived space.
  `MemberAreaArchivedLink.test.tsx` asserts exactly that (bootstrap rejects, `/memberships/me` returns
  empty, link present), because the people this route exists for are precisely the people who would
  otherwise have to guess its URL. **Residual limit, deliberate:** on the space's own archived custom
  domain the API calls fail (an archived domain loses origin trust), so the banner does not render
  there and the member must reach the central app. Closing that would mean re-granting origin trust to
  archived domains, which is the isolation archival exists to create.
- **A checkout must return the payer to the space that ROUTED the charge, not the one that owns it.**
  `create_checkout` reads `payment.via_makerspace or payment.makerspace`: for a collaborative-event
  charge, host A owns the row but member space B is the only member area the visitor can sign into,
  so deriving the URL from A lands them where they hold no membership. `platform.member_payment_
  return_url` then sends an ARCHIVED space to the central `/member/archived` instead of
  `member_area_url`'s dead `/member` or `/m/<slug>/member`. Both the Stripe branch and the provider
  seam read that one value, so every rail is fixed at once, and the two arms compose: host archived +
  home live correctly returns to the live home rather than the recovery page, which deliberately
  lists only archived spaces. The seam is monkeypatched **by name** in `test_connect.py` and
  `test_machine_payments.py`. **Known limit:** a session created *before* archival keeps its original
  return URL — the provider stores it and `MemberPaymentCheckoutView` hands back the saved
  `stripe_checkout_url` when present.
- **The bootstrap bypass must read the ROUTER's location, never `window.location`.** `App` short
  circuits to `/member/archived` before the tenant "Loading site" / "Site unavailable" screens,
  which is what an archived member has to get past. Reading `window.location.pathname` made that
  branch non-reactive: a client-side `Link` updates router context without touching
  `window.location`, so every **click** on the recovery CTA fell through to the central table and
  rendered not-found, while a direct page load worked perfectly — which is exactly what made it easy
  to miss. `useLocation()` fixes it. Pinning this needs a REAL `Link` under `MemoryRouter`; a stub
  using `history.pushState` does change `window.location` and would pass against the broken code.
- **`/member` must exist in BOTH route tables, and a component test cannot tell you it does.**
  The central table defined only `/m/:slug/member`, so `/member` fell through to not-found — and the
  member this recovery route exists for cannot supply a slug they can no longer discover. Rendering
  `MemberArea` directly proves the link renders, never that anyone can reach it;
  `App.centralMemberRoute.test.tsx` drives the real router instead. Same shape as the tombstone-suite
  lesson: the test that passes is not always the test that matters.
- **A 404 from the discovery endpoint means TOMBSTONED, and must be told apart from every other
  error.** `payments` is separable, so on such a deployment the endpoint is spliced out; treating
  that like a network failure renders a call-to-action whose destination immediately 404s. The
  recovery page reads the same signal and renders as not-found. It cannot ask tenant bootstrap which
  modules exist — not depending on bootstrap is the whole reason the route exists.
- **`lifecycle.archive_impact()` reports, never blocks.** It counts pending charges the space
  **owns** and pending collaborative-event charges merely **routed** through it (`via_makerspace`,
  de-duplicated) — the second arm is easy to miss and is exactly the visiting-member money at risk.
  `archive()` recomputes it under the row lock into the audit meta and still returns the makerspace
  (seven call sites depend on that return). The count is **advisory**: payment creation does not
  universally take that lock, so it cannot be frozen against concurrent inserts. "Never blocks" means
  a non-zero count is not an error — not that database failures are swallowed. The admin action grew
  a per-makerspace confirmation screen because it previously archived **immediately**, so there was
  nowhere to show a count.

**Archiving is TWO-KEY: a Space Manager requests, a superadmin confirms (phase 3).**
`makerspaces.MakerspaceArchiveRequest` + `archive_requests.py` (the one workflow service; never
mutate status outside it). Direct SM archive was rejected as a **self-lockout** — archiving
removes the space from RBAC scope and `unarchive` is `/control/`-only, so the person who pressed
the button loses the space and any way to undo it.
- **THE HIDDEN-SPACE HOLE, and it is why this feature is safe.** A manager can set
  `superadmin_access_enabled=False` themselves; a hidden space is excluded from `/control/`
  querysets **and** `lifecycle.archive()` refuses it. So `file request → hide space` made the
  request vanish from the superadmin's queue while rendering it unapprovable — a manager
  escaping the exact oversight the design exists to impose. **Both directions are closed:**
  creation refuses a hidden space, and disabling superadmin access refuses while a request is
  pending. Do not remove either half.
- **Authority is the `MANAGE_MAKERSPACE` ACTION, never `rbac.is_space_manager_identity`.** That
  helper documents itself as deliberately not inferring identity from actions, so it refuses a
  custom role granted the action — and editable custom roles are the Part L architecture this
  project runs on. It was wrong in **two** places (view and service); fixing only the view left
  the test still 403-ing, which is how the second one was found. Both gates must agree or one is
  decorative.
- **The requester must be emailed the outcome**, including auto-approval from a direct archive.
  Once archived they lose RBAC scope, the console, the request history and their tenant domain,
  so no in-app surface can ever tell them. Sends go through `transaction.on_commit`, catch and
  log, and do **no SMTP work under the makerspace lock** — an SMTP failure must never roll back
  an archive. Platform mail (`makerspace=None`), so no module toggle can mute it.
- **A direct `/control/` archive AUTO-APPROVES any pending request atomically.** Leaving it
  pending is false state that is invisible once archived and blocks a fresh request after an
  unarchive.
- **A COLLEAGUE's withdrawal notifies the requester; your own does not.** Because authority is
  the action rather than "the person who filed it", any `MANAGE_MAKERSPACE` holder can withdraw
  someone else's request — and without the mail that request simply vanishes with no trace the
  requester can see. Withdrawing your own needs no mail: you just did it. This is the one
  transition the design review got wrong ("withdrawal needs no email"), because it assumed the
  actor and the requester are the same person.
- **Approving from the request queue must show the same impact screen as the direct route.**
  Approving *is* archiving; without it a superadmin could archive without ever seeing the
  owned/routed pending charges — two ways to do one thing, one of them uninformed.
- **Never copy `reason`/`resolution_note` into audit metadata** (append-only ⇒ undeletable), do
  not put `reason` in the broad superadmin mail, and send `resolution_note` with
  `persist_body=False`. The text is makerspace-scoped operational text like
  `ApiKeyRequest.reason` — length-bounded, **not** `ScopedPiiModelMixin`.
- Lock order is **`Makerspace` → `MakerspaceArchiveRequest`** on every transition. The partial
  unique index (one PENDING per space) is the backstop, and its `IntegrityError` becomes a typed
  409, not a 500. A **per-space one-hour cooldown** stops `request → withdraw → request` fanning
  mail at every superadmin; it deliberately does **not** consume the OTP/SMS quotas, because a
  governance-mail flood must never be able to suppress password-reset mail.
- `makerspace` is **CASCADE** (the `SubdomainRequest` precedent); both user FKs are **SET_NULL**,
  because durable attribution lives in the append-only audit log and PROTECT here would only
  widen the user-deletion graph. No module key, purge plan, tombstone entry or PII registration:
  `makerspaces` is core and archival is governance, not an optional feature.
- **DRF field errors are not the `detail`/`code` shape.** A blank/overlong `reason` returns
  `{"reason": [...]}`, so the 400 is documented with its own serializer (the
  `ProvisionSubdomainValidationErrorSerializer` precedent) rather than the typed error schema a
  generated client would destructure and find empty.

**Publishing a borrower's NAME is opt-in, and the guard must short-circuit (phase 2).**
`inventory.public_stats_hardware.current_loans` served `holder_name` on the **unauthenticated**
stats endpoint, resolving the free-text `requester_name`, then `requester_username`, then
`get_full_name()` — a real person's name bound to a specific tool and a due date, readable by
anyone. `Makerspace.public_stats_show_holder_names` now gates it, **default off**, and migration
`makerspaces/0060` backfills **True unconditionally** for existing rows (the `0050`/`0056`
precedent: an opt-in default silently removes behaviour a space relies on). Accepted consequence,
written in the migration: a currently stats-disabled space will publish names if it enables stats
later, unless its manager turns this off first.
- **The OFF branch must not CALL `public_display_name` at all** — not call it and discard the
  result. `HardwareRequest` is a `ScopedPiiModelMixin` and `requester_name` is encrypted **and
  Bloom-indexed**, so reading it transparently decrypts; a names-disabled public request must not
  depend on PII decryption or key availability for a value it throws away. A test spies on the
  helper and asserts **zero calls**, because every output-only assertion passes against a
  compute-then-replace implementation — verified by writing that regression and watching the four
  output tests stay green while only the spy failed.
- **`'Member'` is not anonymisation.** The row still carries exact `due` and `since` timestamps
  with the item, so an observer who was in the space can still correlate. The toggle removes the
  directly searchable identifier; coarsening dates or suppressing `current_loans` outright is a
  broader policy decision that was **not** taken.
- The view is mounted at **two** URL aliases (`/api/public/<slug>/stats/` and
  `/api/v1/public/<slug>/stats/`) fed by one builder, so guarding the builder covers both. Neither
  the machines nor printing stats builders carry requester identity — `current_loans` is the only
  identity-bearing section. `/control/` gained `public_stats_enabled` too, which it had never
  exposed: a privacy switch the superadmin cannot see is not a control plane.

**A new public image field must register in FOUR places, and three of them fail silently.**
`Event.image_key` (phase 22) is the worked example. Adding the column and an upload view is the
visible half; the half nothing will remind you about is that
`inventory/public_image_storage.build_object_key` validates the **kind** against an allowlist (a
missing kind is the only one that fails loudly — `ValueError: Invalid public image kind`), while
`makerspaces/lifecycle._collect_public_image_keys` (makerspace purge),
`module_purge_collectors` + `module_purge_plans.public_image_keys` (per-module purge) and
`recompute_storage._public_image_keys` (the authoritative storage reconciler) each fail **open**:
skip one and the objects simply outlive every row that could name them, or the reconciler silently
writes a total that omits them. `public_image_key_in_use` also has to learn the new model, or two
entities can claim one key and clearing either blanks the other. The `BookableSpace` gap this
paragraph used to name is **FIXED** — `recompute_storage._public_image_keys` now includes it, with
a comment recording why. `MaintenanceLogDocument` is also included by the reconciler, alongside
its upload accounting and both purge collectors. Keep all of these registrations aligned; adding
a document model only to upload accounting silently lowers recorded usage on the next reconciliation. Storage accounting itself is a **no-op on self-host** (`limits.add_storage`/`free_storage`
return early), so a test asserting `storage_bytes_used` must force managed mode with
`monkeypatch.setattr(limits, 'is_self_host', lambda: False)` and wrap `on_commit` object deletes in
`django_capture_on_commit_callbacks(execute=True)`.
- **A purge that deletes image-holding rows must free the quota, and the accounting belongs
  POST-COMMIT with the object deletion — never inside the purge transaction.**
  `module_purge._delete_public_images_and_free_storage` is generic over the plan's `public_keys` and
  handles each key in one loop: HEAD the size, delete the object, then free the quota **only when
  deletion reports success**. `public_image_storage.delete_object` returns `True`/`False`; swallowing
  its own `BotoCoreError`/`ClientError` without reporting failure once let the counter fall while the
  object survived, permanently granting free storage. The HEAD still has to precede deletion or the
  size is lost, but accounting must follow confirmed deletion. The whole loop runs after commit and
  best-effort: inside `purge_module`'s `atomic()` those network calls would hold the makerspace
  `select_for_update` lock and could roll back rows that were correctly deleted. An absent size or a
  failed deletion frees nothing.
- **External I/O must never run inside a transaction that holds a row lock.** HTTP and object-storage
  calls have network-bounded latency and failure modes; putting them under `select_for_update()` turns
  a slow dependency into lock contention and lets an unrelated transport failure roll back valid
  database work. Scheduled work follows `run_scheduled_tasks`' **claim-then-work** shape: a short
  transaction locks the `PeriodicTaskRun`, checks due-ness and stamps `last_run_at`, then the runner
  executes after commit. The same rule was violated twice in one review session, so it is recorded
  here as a general transaction boundary rather than left as two per-site fixes.
- **A TEST THAT ASSERTS ON SOURCE TEXT PROVES NOTHING ABOUT BEHAVIOUR.** Prefer an observable: the
  scheduler lock-boundary test records `transaction.get_connection().in_atomic_block` while the task
  runs. When a test exists to prevent a specific regression, reintroduce that regression and verify
  the test fails before trusting it.
- **Unattached staged uploads are outside row-based quota reconciliation.** Both POST and PUT
  presigns target `staging/<final-key>`; only validated attachment publishes the final object. Public
  image bucket policy must deny anonymous staging reads (including versions) while preserving signed
  backend reads. `MemberImagePresignThrottle` caps the member-reachable presign per account, POST-only,
  so exhausting uploads never blocks clearing an image. Namespace-aware purge and storage lifecycle
  cleanup must include staged and rowless keys; counting only attached rows is insufficient.

**Rate limits are global only when their cache is global.** `CACHES` must stay configured to use
Django's `RedisCache` when `CACHE_URL` or an explicitly set `CELERY_BROKER_URL` supplies Redis; a
per-process cache silently multiplies every DRF throttle by the Gunicorn worker count and loses its
counters when a worker recycles. The fallback must be Django's shared `DatabaseCache`, never
`LocMemCache`: the brokerless cloud profile sets `CELERY_BROKER_URL` empty but runs three Gunicorn
workers by default with `--max-requests 1000`, so a per-process cache multiplies every rate limit and
then resets its counters as workers recycle. The operations migration creates the cache table; no
separate operator step is required.

**Object storage.** Two buckets per env: a private evidence/docs bucket and a separate **public-read**
image bucket (`PUBLIC_IMAGE_BUCKET`, served via `PUBLIC_IMAGE_BASE_URL`, kept distinct from the signing
host). New file types use the **prefix model** (single shared bucket, isolated by
`<module>/<makerspace_id>/<machine_or_resource_id>/<category>/<uuid>` — NOT bucket-per-makerspace, which
would hit S3's ~100-bucket limit) — applied to NEW files only, no re-keying. Presign follows
`STORAGE_PRESIGN_METHOD` (POST for MinIO, PUT for Supabase; PUT-mode re-validates size server-side at
attach). Object keys are identifiers, not secrets — privacy is the private bucket + short-lived signed
URLs. Upload validation: strict magic-sniff for PDF/image; the private maker/CAD allowlist
(`apps/maker_file_formats.py`) accepts STL/OBJ/3MF/STEP/etc. on ext+MIME (+signature for 3MF/STEP);
public-image + evidence buckets stay strictly image-only.

**Evidence object retention bounds live bytes without weakening evidence-row immutability.** Evidence is
protected separately by its finalization journal: both POST and PUT presigns target
`staging/<final-key>`, and an attaching workflow promotes to the never-client-writable final key. The
deployment default is 365 days; a makerspace override must be between 30 and 3650 days. The global
`EVIDENCE_OBJECT_EXPIRY_ENABLED` switch ships false, and policy GET/PATCH plus preview remain available
while it is false. The six-hour sweep is bounded per tenant, enters one source-gate fan-out boundary per
makerspace, and refuses to run outside deployment recovery state `NORMAL`.

Expiry locks only long enough to claim in the order `EvidencePhoto`, `EvidenceUploadFinalization`, then
`EvidenceObjectRetentionState`; all object-store HEAD/delete work happens outside that transaction. A
claim makes the photo unavailable to finalization and every issue/return attachment path. Success means
that **all versions and delete markers** of both the final key and its staging key are confirmed deleted;
an unsupported version-listing API or any transport/auth failure is retryable failure, not best-effort
success. Only a confirmed two-key deletion may write terminal `expired`, release managed quota once and
append `evidence.object_expired`. `recompute_storage` excludes only terminal expired rows. The immutable
`EvidencePhoto` row, its inbound request/return/accountability relationships and the PostgreSQL
immutability triggers remain unchanged; object expiry does not authorize row pruning.

An expired evidence read returns 410 from the terminal state without contacting object storage. Backup,
restore and tenant migration treat `expiring` as a refusal and `expired` as a signed, state-backed
intentional-absence tombstone: both final and staging keys must be absent, while the row and retention
state remain in the database image. Live missing evidence is still an error. An archive captured before
expiry can contain and later resurrect the old photo bytes, so this mechanism bounds the live store; it
is not legal erasure from historical archives.

**Reports/analytics extend one registry** (never a parallel system). `apps/operations/report_registry.py`
holds canonical `ReportDefinition`s (module-gated, `report_scope.eligible_makerspaces` excludes archived
+ reports-disabled + superadmin-hidden). FabLab domain builders (`reports_events`/`_bookings`/
`_maintenance`/`_machine_usage`/`_inventory` + fail-safe `reports_health`) mirror printing's date-range
contract; **aggregate output groups by `makerspace_id` and never flattens cross-tenant data**. Per-makerspace
report rows are gated by query-level scope (no per-row Python check → no N+1).

**One narrow, deliberate exception to the no-flattening rule, added 2026-08-20 by owner decision** after a
Stage-4 review correctly flagged the organization dashboard as a regression of it: **a single
organization's server-resolved OWNER set may carry a combined total, and that total may only ACCOMPANY —
never replace — the per-makerspace breakdown.** The rule exists to stop unrelated tenants being mixed and
provenance being lost; a total over one organization's own OWNER-linked makerspaces, resolved server-side
and always shown beside the per-space rows, does neither. The exception is bounded by four conditions, all
of which must hold: (1) the id set comes from `operations/org_report_scope.py`'s resolver, never from
client-supplied ids; (2) `relationship = OWNER` only — MANAGER and AFFILIATE links are excluded; (3) the
per-makerspace breakdown is always present in the same response; (4) `ReportScopeMode.COMBINED` is the only
mode permitted to flatten, and only for that resolved set. Anything wider is still a regression. Deployment
-wide aggregates are unchanged: they stay grouped by `makerspace_id`.

**Scoped PII encryption (Part H, `apps/encryption/`; dormant unless enabled).** Per-makerspace DEK via a
key broker (local/AWS-KMS), AAD-authenticated envelope crypto, `ScopedPiiModelMixin` on the 6 PII-holding
models with a save-boundary that single-INSERTs envelopes + dual-read cache. Blind-index search
(domain-separated HMAC bloom + exact + event-email hashes) for enabled deployments; disabled deployments
search plaintext via ORM. Write-fence (`PiiGlobalWriteFence`/`PiiMakerspaceWriteFence` + PG
`pii_assert_mapped_write_allowed()` triggers with global-then-tenant advisory locks) blocks mapped writes
during maintenance; mapped services acquire the fence **before** their domain row lock. Enabling is a
staged dual-read rollout; `decrypt_scoped_pii` is the fenced rollback. **Encryption is never enabled
before H3 (search) ships.**

**Custom editable per-makerspace roles (Part L).** The 5 legacy roles are now editable protected default
`Role` rows; authority is **action-based** via the assigned role (dual-read with legacy fallback:
`rbac.actions_for_membership` resolves assigned-role-first, tenant-match-else-fail-closed, strips
unknown/forbidden actions, null-FK → frozen legacy). `can()`/`makerspaces_for_action()`/hidden-block all
route through it. `/auth/me` + `/auth/login` carry typed effective `actions` per membership; the frontend
`staffAccess.ts` derives every capability from action strings, not role names. Role CRUD +
membership/role-assignment APIs enforce non-escalation (can't grant a role you don't hold; can't touch a
MANAGE_MAKERSPACE target/role) with makerspace-first lock ordering. **The protected Member role
(`slug="member"`, `is_protected`) is fixed**: `role_services.update_role` refuses (409 `role_conflict`)
a rename or any change to its `granted_actions`, while a no-op PATCH echoing the current values passes.
Its slug is how invitations, referrals, open joins and tenant migration find the community role, and
"grants no actions" is what makes an invitation a community one — editing either would silently turn
every member into staff.
**Implied actions are resolved, never stored** (`rbac_actions.IMPLIED_ACTIONS`, expanded by
`expand_implied_actions` and reversed for JSON-containment queries by `actions_satisfying`).
`MANAGE_MACHINES` implies `MANAGE_PRINTING` + `COLLECT_SERVICE_REQUEST`; `EDIT_INVENTORY`, `MANAGE_QR`
and `ISSUE_DIRECT_LOAN` each imply `VIEW_INVENTORY`, because every surface they unlock (needs-fix,
categories, stocktake, transfers, QR tools, scanner, containers, the direct-handout picker) loads a
`VIEW_INVENTORY` endpoint first — held alone they produced tabs that 403 on open. Consequences to keep:
the role-grant ceiling compares STORED grants against the granter's EXPANDED actions, so an implied
action never makes a grant exceed the ceiling; `VIEW_INVENTORY` is itself in `HANDOUT_ACTIONS`, so
`is_handout_only` is unchanged for a direct-loan desk; and the frontend mirror
(`features/staff/impliedActions.ts`, used by `staffAccess.ts` and the role editor, which shows an
implied action ticked-and-locked without saving it) must change in the same commit as the backend table.

**`apps/makerspaces/module_registry.py` is the single source of truth for module keys.** All 31
`ModuleDefinition`s live there (`key`, `label`, `description`, `app_label`, `enforcement`, `group`,
`requires_modules`, `default_enabled`, `is_core`, `frontend_exposed`, `frontend_workflows`), and the
lists that used to be hand-kept in parallel now **derive** from it: `models.DEFAULT_ENABLED_MODULES`,
`platform.MODULE_WORKFLOWS`, `capabilities.FEATURE_MODULES`, and the former hardcoded
`printing → machine_service` branch (now `requires_modules` data). Add a module **only** in the registry.
Two rules the registry must not break: it **never imports `makerspaces.models`** (models imports it, so
the reverse edge is a cycle), and `default_enabled_module_keys()` returns a **fresh list** because it
backs a JSONField default. `frontend_exposed=False` marks an internal master switch and drops the key
from both the bootstrap `modules` array and `MODULE_WORKFLOWS`, preserving the byte-for-byte payload
invariant; unknown legacy keys stay exposed (`_canonical_modules` deliberately preserves them).
`is_core` marks the six un-toggleable modules — `public_inventory`, `request_workflow`, `staff_admin`,
`evidence_uploads`, `qr_management`, `scanner` — because issue photos are always required, and QR
support is needed for individually tracked units and container-based handovers. Containers are optional
on reviewed requests; an assigned container still requires its scan, and individually tracked units
always require their own asset QR scans. Returns always require a photo, remark and item outcomes;
an assigned container requires its matching scan. A return without an assigned container accepts only
an omitted or blank `box_code`, records `ReturnEvent.box=None` and no `BoxScan` or `box.scanned` audit
entry, and retains the request/evidence audit entries with `box_id: null` in request metadata.
`tests/makerspaces/test_module_registry.py` is the drift guard: it
AST-parses `apps/` and fails if a registered module has no real guard call site, if a guarded key is
unregistered, if the derived lists change, or if a migration-referenced callable stops resolving.

**Modules are OPT-IN.** `DEFAULT_ENABLED_MODULES` resolves to **7 keys** — the 6 core ones plus
`payments`, the only optional module carrying `default_enabled=True`. Member accounts and mobile
are opt-in; the `updates` key is retired. A new makerspace installs core plus whatever profile the
operator chose (`minimal` 6 / `workshop` 13 / `checkin` 20 / `lending` 16 /
`recommended` 19 / `cloud` 24 / `everything` = `full` 31).
`ModuleDefinition.default_enabled` defaults to **False** and core must not set it (core is on by
definition; two sources for one fact is the drift the registry exists to remove).
`default_enabled_module_keys()` is the one place to ask rather than counting by hand. **Existing makerspaces
are untouched** — a default change never rewrites stored JSON rows, and `_canonical_modules` preserves
unknown keys. Because almost every backend test exercises a module's behaviour rather than the install
default, `tests/conftest.py` has an autouse fixture that patches **only the `enabled_modules` field
default** to the `everything` profile; anything reading `default_enabled_modules()` /
`DEFAULT_ENABLED_MODULES` directly still sees the real opt-in value, which is how
`tests/makerspaces/test_module_registry.py` and `test_module_install.py` still assert production
defaults. A test asserting a module's *disabled* path must now disable it explicitly.

**Module install path (opt-in modularity).** `/control/` is deliberately not proxied on the public
frontend port, so it can never be the only way to enable a module — a non-technical operator cannot
reach it. `apps/makerspaces/module_install.py` is the single service behind
`python manage.py list_modules | install_module <key> | uninstall_module <key>` (`--makerspace <slug>`,
defaulting to the only makerspace). Installing resolves `requires_modules` transitively; uninstalling
**refuses core modules and modules another installed module requires**, and only clears the capability
key — **data is always retained** and reinstalling restores the surfaces. Every mutation locks the
makerspace row, validates through `validate_capabilities`, and audits `makerspace.capabilities_changed`.
`apps/makerspaces/module_profiles.py` defines **minimal / lending / workshop / recommended / everything**
(`lending` = a tool library with no machines; `workshop` = machines + service queue + maintenance, no
lending extras). **No profile can go below core**, so `workshop` still ships the request/evidence/QR
spine — the Hard Rules make the loan flow the system rather than a feature of it. Going leaner than
that is the *other* axis: `python manage.py suggest_tombstones` reads what every makerspace actually
has installed and prints the `TOMBSTONED_APPS=` line to paste into `.env`. It is conservative by
construction — an app is suggested only when **no** makerspace uses any of its modules, because a
tombstone is process-global and would break the one tenant still using it. Apps owning no module key
(`warranty`, `presence`, `tenant_migration`) are listed separately for a by-hand decision. `setup.sh`
and `setup_instance --profile` (env `SETUP_MODULE_PROFILE`, default `recommended`) apply one,
**only when the makerspace is first created** so a re-run never rewrites an operator's choices.
Core modules are **added back by `_canonical_modules`, not rejected** — no caller has to carry the core
set and no otherwise-valid save fails on a row that lost one. Because `public_inventory` is core, the
module can no longer express "private makerspace"; the existing `Makerspace.public_inventory_enabled`
switch does, and the **minimal profile turns it off** so a minimal install publishes nothing until the
operator opts in.

**Disabling a module is race-safe under the row lock, never at the form.** `require_module` at a view
boundary reads an **unlocked** row, so a concurrent uninstall can commit in the window between that check
and the create. `guards.require_module_locked(makerspace, key)` re-checks under `select_for_update` and
must be called **inside the creation service's `transaction.atomic()`, next to `check_quota`** — every
`module_install` mutation takes the same makerspace lock, so one lock and one ordering serializes creators
against disablers exactly the way `check_quota` serializes creators against each other. Validating on the
disable side instead does not help: it loses the same race from the other end. Guarded creation paths:
event create + publish, booking create, machine create + unretire, machine-service submit
(`service_workflow._require_module(..., locked=True)`, whose error shape stays identical to the unlocked
call). Calling it outside `atomic()` raises `TransactionManagementError` rather than silently not locking.
D3 added: container create and PATCH, asset edit and fix-shelf (`asset_units`), Stripe Connect onboarding
(re-checked under the lock `create_onboarding` already takes), every **new** `Payment` row
(`payments.availability.new_charges_allowed_locked`, called by `services.create_payment` and
`offline_payments.create_offline_payment`), and community membership activation/claim/request/revoke
(`membership_activation.require_membership_module` on the locked makerspace row). A mutation spanning two
makerspaces — a cross-space stock transfer — uses `guards.require_module_locked_for_all`, which locks both
rows **in ascending pk order** and requires the module at both ends. D4 added container move, QR print
batch create and item add (`qr_print_batches`), asset generation (`services_qr_assets.generate_assets_with_qr`,
so `/control/`'s generate action is gated too) and single-unit QR create (`asset_units`), and stocktake
create/count/complete/approve/apply (`services_stocktake_workflow._locked_session`, also shared with
`/control/`). The lock order is **makerspace row first, then the object row** (session, product), the
order `module_install` and `check_quota` already take. Batch download is a read and stays view-gated.
`tests/modules/test_offstate_d4_locked_mutations.py` proves each by skipping the view check (the race
window) and asserting a 400 with nothing written. Reads are gated at the view
(`require_module`), including detail routes: containers, stock transfers (readable from either end that
has the module), stocktakes, QR print batches, assets. Payment settings are gated at the view only, on
purpose: credential validation reaches Stripe, and external I/O must never run under a row lock.

**Off means absent, in catalogs and counters too (D3).** The dashboard OMITS (does not zero) the counters
of an uninstalled module (`views_dashboard_counts.COUNTER_MODULES`); the role-capability catalog hides
the Machines/Events/Bookings groups for an off module but keeps any editable action the role being
edited (`?role_id=`) already holds, so its grant stays visible and removable (the seeded Space Manager
holds every action, so "any role in the space" would have hidden nothing); the notification-rules matrix omits features
and email streams of off modules and refuses a preference for one; `notify_lifecycle` sends nothing for a
feature whose module is off at that makerspace (so an event organizer's space without `events` gets no
fan-out), failing open on a lookup error like the rest of the fan-out; the organized-events list drops
venues without `events`; `payment-reconciliation` declares `required_modules=("payments",)`; the public
printer status page answers 404 with `printing` off; `printing` is in the email-template `STREAM_MODULES`;
the two direct Telegram senders (`apiclients/notifications.py`, `makerspaces/subdomain_notifications.py`)
check `channel_module_blocks` like every lifecycle alert.

**Off means absent for check-in-mode spaces too (audit 2026-10-22).** The report catalog OMITS reports
whose required modules are off (`operations/report_applicability.py`; preview/export answer 400), section
reports such as FabLab health drop the columns of off sections, and module health and community engagement
drop off-module rows. The staff Members tab requires `membership`; the Users tab owns staff roster, roles and
revocation and is never module-gated (its Invitations sub-tab exists only with membership off and
`member_accounts` on, the one configuration where the staff-invitation survivor can be claimed). The member
area (`/m/<slug>/member`) is a 404 when `member_accounts` is off, apart from archived-payment discovery. The
notification-rules matrix offers native push only while `mobile.push` is effective. Evidence-retention
settings live in Settings and are gated on `MANAGE_MAKERSPACE`, not on an events action. Further
(profile matrix, same day): with `membership` off the member area drops the Membership card, waiver and
presence (and their fetches); Accountability requires `reports`; the Settings Notifications tab exists only
with `email` or a chat module on, and its Rooms card only with a chat module; default roles that grant no
live action here (Machine Manager without `machines`, Member without `membership`) are hidden and not
assignable; direct handout shows no container controls without `containers`.

**The deliberate survivors — open with their module off, by decision.**
`tests/modules/test_offstate_d3_survivors.py::SURVIVORS` is the authoritative list, each entry mapped to
the test that proves it, and a meta-test fails if a listed test disappears:
- **payments** — the provider webhook settling a retained charge; staff marking a retained charge paid
  offline or waiving it (reconciliation console and the machine-service mark-offline/waive routes — only
  *creating* a charge is gated); the member's receipts/payment history; archived-payment discovery.
- **membership** — staff invitations end to end (invite, claim, queue listing, approve); only community
  rows are gated.
- **email** — platform account-recovery mail (`makerspace=None`), every `EMAIL_MODULE_EXEMPT` pair
  (return reminder, custody alarms, account recovery), and the email-log list.
- **the Modules admin** — lists uninstalled modules, or nothing could be reinstalled from the console.

**Per-module purge is NEW semantics, and is the irreversible second step after uninstall.**
`lifecycle.purge()` deletes an entire archived makerspace; `makerspaces/module_purge.py` deletes **one
module's rows while the makerspace stays live**. Contract: the module must **already be uninstalled**
(uninstall retains everything and is reversible — no single command may both hide and destroy),
**superadmin-only**, re-checked under the makerspace lock inside one `transaction.atomic()` that suspends
immutability triggers transaction-scoped the same two ways the makerspace purge does
(`session_replication_role='replica'` self-host, `app.allow_immutable_delete` GUC on
`MANAGED_POSTGRES`), with object-storage keys collected **before** the delete and removed **after** the
commit, best-effort. `module_purge_plans.py` is the per-module declaration; a module absent from it either
owns no data or is listed in `NOT_SEPARABLE` with the reason (core modules, and `machines`, whose rows
host warranty, consumables and service history). **NO MODULE PURGE DELETES A `Payment` — reversed
deliberately on 2026-08-11, and `payment_subjects` is gone from `ModulePurgePlan` entirely.** Switching a
module off and purging its rows is not grounds to destroy the record of money that really changed hands: a
receipt must stay visible and a pending charge payable, which is the same reasoning that always retained
membership dues. A `Payment` is **payments**-module data; its subject vanishing is not its business. Three
things this required, and the first two are what made it safe rather than reckless:
- **`Payment.clean()` had to learn to tolerate a missing subject**, because `save()` calls `full_clean()`
  unconditionally. Without it, every WRITE path broke once the subject went: hosted checkout created the
  provider session then failed persisting its URL, mobile intent 503'd, offline reconcile/waive raised an
  untranslated `ValidationError`, and **webhook settlement 500'd and rolled back its idempotency row**, so
  a charge that really settled at Stripe could never be recorded. `_subject_identity_unchanged()` gates it
  and is deliberately narrow — a **saved** row still naming the same makerspace, subject and member.
  Skipping merely because `pk` exists would let an existing payment be repointed at a foreign subject, and
  a **new** payment still requires a real same-tenant subject.
- **`Payment.subject_label` is snapshotted at creation** and read **FIRST**, before any live lookup
  (`payments/subjects.py`). Snapshot-first is not an optimisation: event titles and space names stay
  editable after a charge exists, so live-first silently rewrites what a paid receipt appears to have been
  for. The live fallback exists only for legacy blanks and now carries the owning makerspace/member ids,
  because it was keyed on **global subject pk with no ownership check at all**. It must never return an
  empty string — Stripe rejects a blank `product_data.name`, and this value feeds the checkout line item.
  The column is financial metadata and **must never carry PII**: titles and space names, never a person's
  name, contact details or custom-form answers.
- **KEEPING A CHARGE PAYABLE MEANS KEEPING IT SETTLEABLE, and machine scoping broke the second
  half.** `reconciliation._require_machine_scope` compared the *scoped* service-request ids against
  every machine-service `subject_id`, so once the request was purged the sets could never be equal
  and **both mark-offline and waive 403'd for every actor** — the pending charge was stranded
  forever: unwaivable, and unrecordable if the member paid cash at the desk. Preserving a payment to
  keep it payable while making it impossible to settle is the same failure wearing the opposite mask.
  The comparison is now against the ids that still **exist**, and the orphans are gated separately.
  Failing **open** to every `MANAGE_MACHINES` holder was rejected: machine scoping is documented as
  failing closed and that would silently widen a role narrowed to one team. An orphan names no
  machine, type or team, so there is nothing left for scoping to answer — it is actionable only by
  the actors that mechanism **already exempts** (space manager, superadmin, null-`assigned_role`
  legacy fallback), all of whom are unscoped everywhere else. **Only machine-service was affected**:
  the booking/event/membership arm scopes `Payment` rows by makerspace and never dereferences the
  subject, which is why the bug hid — three of the four subject types were fine.
- **Manual machine usage logs a price; it is never a payment (2026-10-24).**
  `MachineUsageEntry.price` is what staff record for a typed manual run at the counter: blank =
  `service_pricing.manual_usage_price` (minutes for time-metered types, consumed quantity otherwise);
  an amount **under the type's `free_below_quantity`, in that type's own unit, is free** (weight-metered
  types such as printers start at 20 g via `default_free_below`, every other type at 0, and each type's
  threshold is editable on its pricing); a typed value overrides it; null
  means the type has no price set. It needs no payments module, creates no `Payment` row and is not
  a payment subject. A run linked to a service request gets no automatic price. Queue pricing
  (`compute_amount`) has **no** free threshold. **Who prices:** a space manager prices every type;
  any `MANAGE_MACHINES` holder (Machine Manager, or a role linked to the type) reads and sets rate,
  flat fee and threshold **only for the types their role scope covers**. A role linked only to single
  machines prices nothing: a price covers every machine of the type (`scope_covers_type`'s rule).
  Only a space manager may change `payment_enabled` (online charging); changing the rate while it is
  on is deliberately left to machine staff (owner decision 2026-10-26).
- **`lifecycle.purge` (whole makerspace) still deletes every payment** and is untouched, because
  `Payment.makerspace` is `PROTECT` — the rows cannot outlive their makerspace. Preservation is a
  module-purge property only. (The archive gap noted here is **fixed** — see the archive section below.)
Still declared per plan: **`PiiBlindIndex` rows** (keyed HMACs of PII with
**no FK** to the source row, so nothing cascades them — leaving them is a real leak). Encrypted envelopes
live on the source row itself, so they go with it. **A per-module purge must respect the modules that are
still installed**, which is why `_machine_service_delete` is not `service_lifecycle.delete_for_makerspace`:
consumable **pools stay** (they are gated by `require_module(..., "machines")` and are PROTECT-referenced
by surviving manual usage entries), while usage entries **derived from a purged service request go** —
they carry the requester's name/email/phone copied off the request, and their blind-index rows are cleared
**per object id, not per label**, or the surviving manual entries lose their search rows. Consumable ledger
rows are deleted, not reversed: the material really was consumed, so a pool keeps its `remaining_grams` and
loses only the trail. `MakerspaceMembership` survives a `membership` purge
(core RBAC state, plan A7); its waiver acceptance is under an all-or-none check constraint, so the three
acceptance fields are cleared **together** before the waivers go. Membership-dues Payments are deliberately
retained — their subject still exists. CLI: `python manage.py purge_module_data <key> [--makerspace slug]
[--actor username] [--yes|--list]`, slug-typed confirmation, and a platform-scoped
`makerspace.module_purge_started`/`module_purged` audit pair naming a real superuser actor.

**The `email` module gates tenant mail only.** `integrations.dispatch.email_module_blocks(makerspace,
stream, event)` is the single gate, and it is checked in **three** places, not one: `dispatch_email()`
(new mail), `_deliver()` (a row can sit in Celery across an uninstall, and retry re-enters here), and
transitively `retry_email_log()`, whose existing FAILED/SENDING whitelist already refuses the new status.
A blocked message becomes a **terminal `EmailLog.Status.SKIPPED`** row — recorded, not dropped, so the
operator can see what the toggle suppressed — and `SKIPPED` is neither a delivery nor a failure:
`notify._dispatch_email_delivery` counts it as neither, because `notify_return_due` returns
`bool(delivered_counts)` and a skip must not read as a reminder that went out. Three messages are
**exempt, matched on stream AND event** (an event name alone is not unique across streams):
`("account","password_reset")`, `("account","email_verification")` — missing the second leaves a new
account unable to verify and therefore unable to join — and `("hardware","return_reminder")`, a
duty-of-care message in the accountability flow. **Platform mail (`makerspace=None`) is never gated**:
no tenant owns it, and the platform-level `integrations.email.email_enabled()` behind `/api/v1/config`
is *deliverability*, not tenant enablement — conflating them hides forgot-password from the login screen.
Because modules are opt-in, a newly registered key is off by default, which is right for a new makerspace
and catastrophic for an existing one; migration `makerspaces/0050` is the one-time backfill (with a working
reverse) that keeps every pre-existing space sending mail across the upgrade. Any future default-on module
key needs the same treatment.

**A6 master switches are additive `AND`s, never replacements.** `payments.enabled`, `mobile.push` and
`presence.geofence` are standalone (`parent_module=None`) features that sit **in front of** the readiness
check each capability already had — `online_payments_enabled` still requires the per-domain
`payments.<domain>` feature *and* resolved credentials; `deliver_native_push` still requires platform
FCM/APNs; `evaluate_geofence` still requires `geofence_effective`. Turning a master switch **on** can
therefore never make an unconfigured capability start working, and turning `presence.geofence` **off**
returns `None` ("not checked") — the geofence stays **advisory** and gains no power to block. They must
stay **independently switchable**: do *not* express the coupling as `requires_features` on the domain
features, because that would make the kill switch un-flippable until every domain was unticked first.
All three **default enabled** so their introduction changed nothing, and migration `makerspaces/0051`
backfills them onto pre-existing rows (`enabled_features` is stored per row, so a `default_enabled` flip
alone would read as OFF for every existing space). Bootstrap omits `geofence_enabled` entirely when the
feature is off, preserving the byte-for-byte dormant-payload invariant. A test that enables
`payments.<domain>` by assigning `enabled_features` wholesale must now include `payments.enabled` too.

**Social sign-in is platform-scoped and must never become a tenant feature** — it resolves before a
makerspace is selected, so a `social.*` feature key would be unreachable at token-verification time and
read as disabled for everyone (`test_a6_toggle_scoping.py` pins this). Disabling a provider is the
dangerous direction: `accounts/social_lockout.py` refuses, at the `/control/` form, to clear the last
credential of accounts that have that provider, no other provider, and no usable password — those users
cannot be recovered by forgot-password because there is no password to reset. Inactive users don't block
the change. This is the platform-wide twin of the per-user `last_credential` guard in
`unlink_social_identity`.

**The staff console's feature list is a hand-kept mirror and is drift-guarded.**
`frontend/src/lib/features.ts` `FEATURE_DEFINITIONS` backs the Space-Manager feature checkboxes;
`tests/test_capabilities.py::test_frontend_feature_definitions_match_the_backend` parses that file and
fails if it diverges from `capabilities.FEATURE_DEFINITIONS` (keep the one-object-literal-per-line shape
the guard reads). A feature missing there is invisible to the Space Manager who owns it, and a stale
`parent_module` renders a wrongly-disabled checkbox — which is omitted from the PATCH and silently clears
the capability. **Regenerating the OpenAPI snapshot requires the pinned toolchain**: `requirements.txt`
pins `drf-spectacular>=0.30`, and regenerating with an older installed version rewrites ~240 unrelated
lines (`allow_blank` `oneOf` wrappers, `nullable` on file fields) — check `pip show drf-spectacular`
before `manage.py spectacular`, and expect the diff to contain only what you changed.

**Two-level capabilities (modules + features).** `Makerspace.enabled_modules` (whole modules) is
**superadmin-only** — edited only in the `/control/` capability matrix; a staff-API PATCH containing
`enabled_modules` is a hard **403**. `Makerspace.enabled_features` (namespaced sub-features via the
`apps/makerspaces/capabilities.py` registry — `payments.machines|bookings|events|membership`,
`inventory.self_checkout`) is **Space-Manager-writable** (`MANAGE_MAKERSPACE`), validated so a feature can
be enabled only when its parent module (and any `requires_*`) is on, and audited (`makerspace.features_changed`).
A `FeatureDefinition.parent_module` of **None** = a standalone feature with no module prerequisite (effective
purely when enabled) — `inventory.self_checkout` is standalone (self-checkout + staff direct handouts are
per-makerspace loan capabilities independent of the public catalogue; they must NOT be reparented under
`public_inventory`). `feature_enabled`/`require_feature` (typed key `feature`) mirror the module guards;
bootstrap exposes effective `features: string[]` + feature-workflows. `payments.*` keys are **dormant
substrate** in the capabilities layer — enforcement lands in the payment tracks (C.2/C.3), not here. The
`/control/` matrix widget must derive its disable rule from each feature's real `parent_module` (never
disable a parentless feature — a disabled checkbox is omitted from POST and would silently clear the
capability). Widget templates live in the **app** templates dir (`apps/<app>/templates/...`), not project
`templates/`, so the form renderer (app-dirs only) finds them. The matrix's **module** choices come from
`module_registry.MODULES`, never from "defaults + keys already on the row" — that older rule made any
non-default module unreachable for a makerspace that didn't already have it (`notifications` was enforced
but un-enableable), and under opt-in defaults it would have hidden nearly the whole registry. Core is
**labelled, not disabled**, and unrecognised stored keys stay selectable so an untouched save can't drop
them.

**The `membership` module gates the community feature, not RBAC (A7).** `MakerspaceMembership` is core
RBAC state, so gating it wholesale would lock a makerspace out of its own staff administration.
**Never gated:** membership list/create, role assignment, revoke, capabilities, staff roster,
`memberships/me`. **Gated by `membership`:** public join request, request queue/approve/revoke,
verify/unverify (and the member-area verify queue), member activity, referrals. **Member waiver
read/accept and presence start/current** are gated by `guards.require_member_self_service`:
`membership` **OR** the `inventory.self_checkout` feature, because self-checkout calls
`require_active_member_presence` (session + accepted waiver) even with the module off -- gating them on
`membership` alone would make every self-checkout refuse forever on the account-less profile. With
neither on, nothing consumes them and they 400. Presence **end** is never gated (it only removes
authority), and staff waiver publish/witness stay core liability controls (2026-11). The queue/approve/revoke gate applies
to **community rows only** (a join request, or an invitation whose role grants no actions —
`membership_activation.is_community_request`) and is re-checked under the makerspace lock inside the
service, at claim and activation too: a community invitation sent before the module went off can no
longer be claimed. With the module off the queue lists the staff invitations only — a claimed staff
invitation must stay findable to be approved. Invitations run staff and community
intent down **one** path in `membership_services.invite_membership`, discriminated by the assigned role's
`granted_actions` — a role granting no actions is a community invitation (gated) however it is named; a
role granting actions is a staff invitation and must keep working with the module off. Module gates are
**additive `AND`s** — `refer_membership` still checks `referrals_enabled` and `can_refer`.

**Membership consent and re-admission rules (2026-11, `membership_rejoin.py`).**
- **An invitation is approvable only once its invitee accepted it, staff roles included.**
  `approve_request` calls `require_invitation_claimed`: `requested_by == user` (the marker a claim
  writes) or, for invitations claimed before that marker existed, an append-only
  `membership.invitation_claimed` audit row. A `user` bound at invite time because the address matched
  an existing account is NOT acceptance. Sole exception, the pre-existing no-SMTP escape hatch: an
  invitee whose email is unverified cannot claim through any surface, so a manager may still approve
  them (pinned by `test_membership_m2`/`test_membership_j1`). The admin request row exposes
  server-derived `claimed`/`approvable`; the console never infers approvability from `user`.
- **A staff-revoked member never rejoins instantly.** `staff_revoked` = a revoked row whose revoker is
  not the member. On an OPEN space `request_membership` turns their Join into a `requested` row
  (audit meta `rejoin_after_revocation`); a referral claim for them waits for approval instead of
  auto-activating. A Join is refused outright while an unaccepted invitation waits for the person
  (`invitation_pending`) -- accept it instead.
- **Dues are per activation period.** `membership_payments._get_or_create` reuses an open (pending)
  dues charge and otherwise raises a new one at the CURRENT `membership_dues_amount`; older
  cancelled/paid charges stay as immutable history. The database allows several membership-dues rows per
  membership but at most one pending (`payment_one_open_membership_dues`); every other subject keeps
  `payment_one_per_subject`. `scoped_payment_context` orders oldest-first so the roster shows the newest.

**Payments (Stripe, C.2/C.3; dormant until configured).** `apps/payments.Payment` is the **single payment
authority** (one row per subject via unique `(makerspace, subject_type, subject_id)` -- except
membership dues, one row per activation period with at most one pending, see above; positive amount;
statuses pending/paid_online/paid_offline/waived/canceled; terminal rows immutable — **enforced by a Postgres
BEFORE UPDATE/DELETE trigger that blocks terminal-row mutation AND blocks DELETE unless the purge GUC
`app.allow_immutable_delete='on'` is set; `Payment`+`ProcessedStripeEvent` are in the lifecycle purge graph**).
Effective online payment = `feature_enabled(ms,"payments.<domain>")` AND `MakerspacePaymentSettings.is_configured`
— blank creds fail closed; no platform-wide Stripe fallback (a **Stripe-Connect creds track** for managed hosting
is planned, self-host stays per-makerspace raw keys). The webhook settles both synchronous
(`checkout.session.completed` payment_status=paid) and **asynchronous** (`checkout.session.async_payment_succeeded`,
matched by session id) charges. **Machine-service pricing lives in `apps/machines.MakerspaceMachineTypePricing`
(per makerspace × machine_type; built-in AND custom types; `rate_per_unit`/`flat_fee`/`payment_enabled`),
NOT in `MachineType.capability_config` (which is structural-only — no pricing/payment keys); currency = the
makerspace default currency snapshotted into `Payment`; the charge quantity is `service_payments.effective_quantity`
(minutes→`actual_minutes`, else `actual_consumed_quantity`, else grams). Configuring machine types AND their
pricing is gated by `rbac.is_space_manager_identity` (space-manager membership only — NOT `MANAGE_MACHINES`
breadth — honoring archived/hard-hidden scoping; surfaced to the console via the per-membership
`can_configure_machine_types` flag).** **Never-block:** machine `complete()`/`collect()` succeed even if
Payment creation or Stripe checkout fails; checkout is created post-commit best-effort (and can be regenerated
on demand via the member endpoint). **Webhook always settles:** `apply_webhook_event` verifies the
per-makerspace signature on `request.body`, is idempotent via `ProcessedStripeEvent`, and settles a matching
pending Payment to paid_online **regardless of the live feature toggle** (a real charge is never stranded); a
paid event for an already-terminal payment is audited (`payment.paid_after_terminal`), not dropped. Reconciling
(mark_offline/waive) best-effort **expires** any live Checkout session. Checkout return URLs come from
`platform.member_area_url` (VERIFIED custom domain → `/member`, else shared `/m/<slug>/member`). Legacy
`MachineServiceRequest.payment_*` are **read-only historic** (a backfill migration maps them into Payment);
provider refunds are handled by staff outside the application. **Counter settlement** (online payments off, or a credentialless check-in walk-in
who can never reach a checkout — but never with the `payments` MODULE off, which raises no new charge at
all) does NOT reopen those columns: `complete()` raises a pending `Payment`
through `payments.offline_payments.create_offline_payment` — which skips provider resolution, since
`services.create_payment` raises `PaymentsUnavailable` with no configured source — and the desk settles it
with `reconciliation.mark_offline` to `paid_offline`. A draft that instead wrote `payment_amount`/
`payment_status` and made `collect()` raise on them was caught at the review gate: it built a second mutable
ledger with no currency snapshot, outside the terminal-immutability trigger, and broke never-block. Because
settlement is a `Payment` act it carries Payment's authority — `_require_subject_authority` plus
`_require_machine_scope` — so a handout-only desk role can mark a job **collected** but needs payment
authority granted before it can record cash; that is a role-configuration task, not a code change. Amounts are staff-private (serializer split); requesters/members see status + own
checkout link only.

**Refund owed is bookkeeping beside a terminal charge, never a status change (2026-11).** Cancelling a
booking or an event registration (member, staff, space deactivation, or a whole-event cancel) routes
money through `payments.refunds.release_for_cancelled_subject`: a PENDING charge is cancelled as before;
a PAID (`paid_online`/`paid_offline`) charge gets `refund_due_at` and a `payment.refund_due` audit entry;
waived/cancelled need nothing. Staff close it with **Mark refunded**
(`POST admin/makerspace/<id>/payments/<pid>/mark-refunded`, `refunds.mark_refunded`: same
`_require_subject_authority` as mark-offline, idempotent on repeat, 409 `refund_not_due` otherwise),
which sets `refunded_at` and audits `payment.refunded`. **No gateway refund is ever issued.** Both
markers are write-once in `Payment.save()` and in the terminal-guard trigger (`payments/0015`), and two
check constraints keep `refund_due_at` on paid rows only and `refunded_at` behind `refund_due_at`. Who
set each marker lives only in the append-only audit log — deliberately no new `accounts.User` FK on the
ledger. Unlike mark-offline/waive, Mark refunded is **gated on the `payments` module** (owner directive:
nothing new runs with the module off). The staff payment list is DRF-paginated (24) with a
`refund_owed=true` filter.

**Payment credentials, subjects, and reconciliation (Phase C final tracks).** Self-hosted makerspaces
may manage their own encrypted Stripe credentials; managed hosting resolves through platform Stripe
Connect without exposing secret values. Credential mutation validates live Stripe ownership and protects
in-flight checkout/webhook sessions. Booking, event-registration, membership-dues, and machine-service
charges all create the same immutable `Payment` subject rows. Reconciliation is makerspace-scoped through
RBAC, reports/dashboard aggregates never flatten tenants, and offline/waive actions audit the actor and
best-effort expire live online sessions.

**Late captures and payment recovery.** Verify provider signature, charge binding, captured
amount and currency before settlement. A full late online capture against a terminal charge
has its own write-once `late_capture_fingerprint`, `late_refund_due_at` and `late_refunded_at`
fields, independent of regular refund markers. Credential changes are held while affected
captures remain unresolved. Provider retries for the same capture are idempotent. A further
distinct capture is audited for manual reconciliation. Record the late refund through
`mark-late-refunded`, which closes the separate late receipt. Use
`manage.py retry_payment_followup <audit_id>` for a recorded failed release or charge creation.
It reuses the original terms, including the activation period for dues. Reconcile historical
late captures from before these markers against the provider.

**Native clients use attested device grants, never browser-token shortcuts.** Device login starts with a
short-lived attestation challenge and creates a revocable `DeviceGrant`; access tokens carry
`device_grant_id`, refresh tokens rotate in a grant family, and replay revokes that family. Native
makerspace selection uses `X-Makerspace-Id` only with a valid grant and active scoped membership. Push
tokens are encrypted with an HMAC dedup fingerprint, owned by a device grant, and disabled when a provider
reports them invalid. Native Stripe PaymentSheet delegates to the same Payment/Connect resolution and
idempotency rules as web checkout.

**Generic OIDC providers are configuration, not a second verification path (phase 17).**
`accounts/models_oidc.OidcProvider` (superadmin-only, platform-scoped) holds `issuer`, `jwks_url`,
`client_id` and two switches; `social_oidc.verify_oidc_token` reuses the same
`social_jwt.decode_rs256_token` the built-ins use, because two RS256 implementations means two
places to get RS256 wrong. This covers Keycloak, Authentik, Azure AD, Okta and Google Workspace —
they differ only in configuration. Load-bearing details:
- **No client secret is stored.** This is the ID-token flow: verifying a signature needs only the
  JWKS, so there is no secret to leak and none is modelled.
- The stored provider key is **`oidc:<slug>`**, namespaced so a provider slugged `google` cannot
  shadow the built-in. `SocialIdentity.provider`/`SocialLoginNonce.provider` widened to 64 and lost
  their `choices` — validity is answered by configuration (`provider_for_slug`), which an enum never
  could. `_available_username` now strips the colon, which Django's username validator rejects.
- **`allow_auto_link` exists for an IdP that does not verify email ownership.** With it off, an email
  match demands an explicit link instead of silently handing over the account. Auto-link still
  additionally requires provider-asserted `email_verified` **and** a locally verified address — the
  switch only allows it to be considered. `email_verified` is parsed strictly: a missing claim must
  never read as verified.
- **`issuer` is compared verbatim, never normalized.** The built-ins accept two spellings only
  because Google genuinely issues both; tolerating a trailing slash generally is how an issuer check
  stops being a check. A provider row **cannot be deleted** in `/control/`, only disabled — deleting
  it orphans every `SocialIdentity` naming it and locks out anyone who never set a password, the same
  lockout `social_lockout` refuses for the built-ins.
- **SAML is deliberately NOT included.** It is not a configuration variant of the same flow: it needs
  XML signature verification (a new security-sensitive dependency), a POST binding, and its own
  assertion/replay handling. It is its own phase, not a footnote to this one.

**Social identity is global; authorization remains per makerspace.** `SocialIdentity(provider, sub)` links
Google/Apple to the global `User`; it never grants a role. Provider JWTs are server-verified against bounded,
cached static JWKS endpoints and one-time origin/device-bound nonces. Auto-linking is allowed only when both
provider and local email are verified; staff social login never creates an account or membership. Social
tokens carry `surface=member|staff`: member tokens are rejected by staff APIs, while staff tokens require
the exact trusted staff origin and matching tenant scope on access and refresh. Provider secrets remain
write-only/encrypted, and unconfigured social auth is omitted from public config.

**Phone is a login identity on a SEPARATE column, and only when VERIFIED (phase 18).**
`User.phone` stays free-text contact info (non-unique — two members may share a landline, and it is
copied onto requests as text). The identity is `User.phone_e164` + `phone_verified_at`, with a
partial unique constraint on non-empty `phone_e164` (the `uniq_telegram_user_id` shape). Reusing
`phone` was rejected: it would have meant rewriting existing free-text values in a migration and
putting a unique index on a column that already holds duplicates in real deployments; `phone_e164`
starts empty everywhere, so its constraint always applies cleanly.
- **`save()` clears `phone_verified_at` whenever `phone_e164` changes — unconditionally.** That is
  the guard stopping an edited number from inheriting a verified stamp, and `/control/` can edit the
  field, so it cannot live only in the service. Consequence: the linking service must write the
  stamp **after** `save()` via `User.objects.filter(...).update(...)`, exactly as
  `confirm_challenge` does for `email_verified_at`. Setting both in one `save()` silently loses it.
- **Deferred raise, or the attempt cap is inert.** `confirm_link`/`confirm_login` collect a failure
  and raise **after** `transaction.atomic()` exits. Raising inside rolls back the
  `failed_attempts` increment with everything else, so the counter never rises and a code stays
  guessable — the bug that shipped in the first draft and that `test_attempts_are_capped_per_challenge`
  caught. `services_registration.confirm_challenge` defers for the same reason.
- **MEMBER SURFACE ONLY.** `refresh["surface"]` is hardcoded `"member"`, never derived from the
  request. An SMS code is the weakest factor here (SIM swap, number recycling) and staff hold
  destructive powers, so staff must come through password or a social provider on the trusted origin.
- **The login start endpoint is a uniform 200 in every case** — unknown, malformed, suspended, or on
  cooldown. `ChallengeCooldown` is swallowed there on purpose: a 429 only for real numbers leaks
  exactly what the generic ack protects. `LINK` and `LOGIN` challenges are discriminated by
  `purpose`, so an abandoned link code cannot sign anyone in, and the code digest is
  **domain-separated by number** because a login challenge is resolved by number, not by user.
- **Requesting a code and guessing a code have SEPARATE per-number budgets**
  (`phone_otp_number` vs `phone_confirm_number`). One shared bucket meant three typos locked a
  member out for an hour holding a valid code.
- **E.164 is required, never guessed.** `phone_numbers.normalize_e164` strips only separators humans
  type and accepts a leading `00`; a bare local number is rejected rather than assigned a default
  region, because an ambiguous identity is a login that hands one person's account to another. No
  `phonenumbers` dependency.
- **SMS is platform-scoped and dormant by default.** `PlatformSmsSettings` (singleton, encrypted
  token, `/control/`-only) rather than env vars, matching `PlatformEmailSettings` — no new variable
  through four compose services and both installers. `apps/integrations/sms/` is the provider seam
  (`base.py` protocol, `twilio.py` the one impl, stdlib `urllib`), shaped like the encryption key
  broker so a self-hoster outside Twilio's footprint can add one without touching call sites.
  `get_sms_provider()` returns **None** when unconfigured and `/api/v1/config` **omits
  `phone_login` entirely**, preserving the dormant-payload invariant. `reserve_platform_otp_sms_quota`
  is the one quota that **also applies on self-host** — every text is billed to the operator, so it
  is a cost ceiling, not fair use — and it fails **open**, because the security controls are the
  cooldown and the attempt cap.
- **`accounts.User` is deliberately absent from the PII encryption registry**, which is what makes a
  plaintext unique index and a direct login lookup possible: scoped encryption is per-makerspace and
  `User` is platform-global, so it could never be scoped-encrypted.

**`Makerspace.clean()` NORMALIZES capabilities; the explicit call sites VALIDATE.** `clean()` prunes
features whose module is absent (and already adds core modules back rather than rejecting), because a
row must never be unsaveable: `enabled_features` takes its field default independently of
`enabled_modules`, so a makerspace created with a narrow module list is born holding the default-on
`payments.enabled`/`mobile.push` without their modules — and a strict `clean()` then rejected **every
later save, including ones touching neither field**. The operator-facing strictness lives at the two
direct `validate_capabilities` call sites (`/control/`'s capability matrix, `module_install`), so a
conflict somebody actually expressed is still reported instead of silently cleared, and
`MakerspaceSerializer.validate` prunes **only when the request does not carry `enabled_features`** —
if the caller sent features they expressed the combination; if they did not, it is not their conflict.
This reverses a phase-3 rule; `tests/makerspaces/test_module_install.py` carries the reversal and the
reasoning.

**Account-less identity: `accounts` removes the ECOSYSTEM, never identity (module program phase 9).**
`apps/accounts/member_identity.py` is the one seam every member-facing login surface asks, and it has
two exemptions that are load-bearing:
- **Staff authentication is never gated.** Core RBAC — a deployment that could switch off its own staff
  logins could not be administered (the A7 reasoning). The gate is therefore keyed on the login
  *surface*, not merely on the provider.
- **A configured `oidc:*` provider is never gated.** Those rows are the space's own directory and are
  precisely the identity source an accounts-off install authenticates against; gating them would remove
  the alternative at the moment it removes the default. `is_external_provider` reuses
  `slug_from_provider_key`, so the namespace has one parser.
Reads fail **OPEN** (a broken capability lookup must never lock people out), which is deliberately the
opposite of the access rules — do not "fix" one to match the other. Gated on the member surface only:
phone sign-in (checked on start **and** confirm, so a code issued before the switch cannot still mint a
session), the built-in Google/Apple providers, and self sign-up. `/api/v1/config` emits
`member_accounts` **only when off**, preserving the byte-for-byte payload; that key is discovery, and
`SocialLoginView` is enforcement — `social_auth` still advertises the built-ins because the STAFF login
screen reads the same endpoint.
- **`makerspaces/walk_in_services.py` is the substitute, and is gated by NO module.** `membership`
  requires `accounts`, so gating walk-ins by either would remove the substitute and the thing being
  substituted together. It creates a real `User` with an **unusable password** — naming a person, not
  provisioning a login — so every downstream PROTECT FK keeps working. Two rules: a typed number goes
  to free-text `User.phone` and **never `phone_e164`** (a login identity under a partial unique
  constraint, and a counter-typed number proves nothing), and a **known email is refused, never bound**
  — attaching an existing account to a roster is a `MANAGE_MAKERSPACE` decision, and binding would
  silently reactivate a deliberately revoked membership through the one form meant for strangers. The
  endpoint is gated on `ISSUE_DIRECT_LOAN`, because naming the stranger at the counter is the same
  front-desk act as handing them a tool.
- **The unusable password is NOT the boundary — `User.is_walk_in` is** (`accounts/0014`).
  `set_password` replaces an unusable password perfectly happily, so `ForgotPasswordView` finding the
  record by the email staff typed at the counter, and `ResetPasswordConfirmView` setting a password on
  it, is a complete path from person record to real login — past disabled self-registration, into a
  membership somebody else created. The flag is checked on **both** paths (request *and* confirm, so a
  link minted before the record was marked still fails), and both keep their generic response, because
  refusing visibly would disclose which addresses belong to walk-ins. Generalise it: an unusable
  password is a statement about the present, and every path that can *set* a password must know the
  record is not supposed to have one. **That means EVERY path**: `admin_api.services_user_access.
  reset_user_password` hands back a usable temporary password and is refused for a walk-in in the
  **shared service**, because the REST endpoint and the Django admin action both call it and a check
  in one leaves the other open. Migration `accounts/0015` backfills the marker from the **union** of
  the append-only `member.walk_in_created` audit trail and usernames beginning `walkin_`, and revokes
  any password/refresh token already acquired through the hole for both sets. The second signal is
  load-bearing: audit rows are makerspace-scoped and die with a tenant purge, while the username lives
  on the global `User` row and survives untouched. `walk_in_services._available_username()` assigns
  every walk-in the `walkin_<name>_<random>` namespace; self-registration uses `member_<uuid>`, so the
  two cannot collide. A marker that leaves the credential working changes nothing for exactly the
  accounts it exists for. Enforcement lives at credential *creation*, never at login: after these
  guards no application path can give a walk-in a password, so a login check would guard an
  impossible state while blocking a superadmin who deliberately set one in `/control/`. **The
  backfill must also clear what a working session was used to LINK** — `SocialIdentity` (whose
  login path returns on an existing identity match *before* the auto-link guard), `phone_e164` +
  `phone_verified_at` (a login identity resolved by number, which never reads the marker) and
  `DeviceGrant` (its own rotating refresh family, so blacklisting today's tokens is not enough).
  Revoking the password alone leaves three doors open. **And `_explicit_link` refuses a walk-in
  outright** — the migration cannot reach a live *access* token for ~15 minutes, and that window is
  long enough to link a fresh provider and undo the revocation. The guard sits inside
  `_explicit_link` (after its `select_for_update`), because that function is where every explicit
  link in the system is created.
- **AN ACCEPTED RISK IS A CLAIM ABOUT THE CODE AND MUST BE VERIFIED LIKE ONE.** A6 was accepted on
  the assertion that no durable signal identified a walk-in after tenant purge, even though the
  function generating exactly that global-row signal had already been read in the same session.
  Writing the dismissal into a report did not settle it; the next review correctly re-raised it.
- **Phone linking is guarded too** — `services_phone.confirm_link` writes a verified `phone_e164`,
  and a verified number IS a login identity resolved by number. The check sits inside its
  `transaction.atomic()` on a `select_for_update` re-read (the caller's `user` came off a JWT and
  may be stale) and uses the file's **deferred-raise** pattern, because raising inside the block
  rolls back the `failed_attempts` increment and silently disables the attempt cap. `start_link` is
  refused as well: it writes a challenge row and spends real SMS credit.
- **A guard that runs after a challenge or token has been consumed is itself a state-changing path
  and must emit an audit entry.** Phone `_confirm` persists `consumed_at` before the walk-in refusal,
  so that branch records `member.phone_link_refused_walk_in`; returning an error does not make the
  already-committed consumption read-only.
- **THE COMPLETE LIST of guarded credential-writers for a walk-in** — forgot-password,
  reset-password confirm, change-password, member sign-up, `admin_api` staff reset, social auto-link,
  social explicit link, phone `start_link` + `confirm_link`, plus username-collision assertions in
  `seed_demo` / `setup_instance`. The CLI checks protect data integrity rather than access control —
  shell access already overrides the application. **Adding any new way to set or verify a credential
  means adding it here.**
- **Audited and deliberately NOT guarded: phone unlink only.** `views_phone.py` only clears a login
  identity. A guard on that revocation path would make a walk-in's phone identity impossible to
  remove, which is the opposite of the marker's purpose. Change-password now refuses explicitly even
  though `check_password` already failed against an unusable password; member sign-up now returns
  silently before stamping `email_verified_at` on a reused walk-in row, preserving the endpoint's
  account-enumeration-safe response; and the two CLI commands now assert against collisions. The
  social new-user branch creates a fresh account and therefore has no existing walk-in target.
- **The meta-rule, learned across FIVE review rounds on this one seam:** when a marker means "this
  record must never hold a credential", **enumerate every writer of a credential once, as a list,
  and guard them together** — never close paths one at a time as a reviewer points at them. Each of
  the seven above was found in a separate round, all the same mistake. Note that this rule was
  already written here after round 5 and the *next* commit still guarded a single path: writing the
  lesson down did not apply it, so the list above exists instead of the advice alone.
- **A walk-in may carry neither an email nor a phone, and downstream models often require both.**
  `EventRegistration` has two non-blank contact columns, so the members this seam made registrable
  were exactly the ones that could not be registered. Each such surface needs a **caller-supplied
  fallback** (`member.email or email`, `member.phone or phone` — account first, so the fallback can
  never redirect a real member's mail) **and the matching console field**: a fallback the staffer
  cannot type is the same as no fallback. **A conditional console field must key off
  `StructuredApiError.body`, never `.message`** — the message is built from `Object.values(body)`
  alone, so a DRF field error arrives as the bare `"This field cannot be blank."` with the field
  name stripped. Matching the message for `/phone/i` looked right and never once fired, so the
  prompt it gates had been dead since the day it shipped.
- **Institution OIDC has a member browser flow.** `SocialSignInButtons` renders configured institution
  providers even when consumer accounts are disabled; `socialSdk` starts the server authorization flow
  and consumes its one-use callback nonce. This does not grant staff access: organization invitation
  redemption keeps the member session until explicit staff authentication succeeds.

**Login methods are four independent platform switches (module program phase 10).**
`accounts.PlatformLoginMethods` (`pk=1`, superadmin-only) governs password / social / phone /
self-registration. Platform-scoped and never a tenant feature, for the reason that keeps social sign-in
off the capability registry: each resolves before a makerspace is selected. All four default **on** and
are additive `AND`s in front of the readiness each method already had, so switching one on can never
make an unconfigured method work. `load()` deliberately does **not** `get_or_create` — this is read on
every unauthenticated login attempt, and a read path that writes is a write per login attempt.
- **The `social` switch covers the built-ins AND every OIDC provider**, because they share one endpoint,
  one nonce contract and one config entry. Disabling one provider is what `is_enabled` is for.
- **`login_methods.py` has two halves with opposite failure directions**: the reads fail OPEN, the
  lockout guards refuse whenever they cannot prove the change is survivable. `users_stranded_without_social`
  is the platform-wide twin of `social_lockout` (someone holding Google *and* Apple survives either being
  cleared and is stranded by social being switched off), and `superadmins_without_social` is the floor
  that keeps `/control/` reachable. Password + social both off is refused outright: **phone issues member
  sessions only** (the refresh claim is a hardcoded `"member"`), so it can never rescue an administrator.

**Maker profiles hang off `MakerspaceMembership`, and are deliberately NOT PII-encrypted (phase 12).**
`User` is platform-global and scoped encryption is per-makerspace, which is why `accounts.User` is
outside the PII registry — so a profile attached to the user could be scoped to nothing. Per-membership
is also the truer model: what someone publishes to one space is not theirs to publish in another.
`ScopedPiiModelMixin` is omitted on purpose (`separability.E001` only fires for models that take it, and
its own hint names dropping the mixin as the right answer): every field is content the member wrote and
asked to have shown, so encrypting it buys nothing and drags in the envelope/dual-read machinery.
- **Visibility is opt-in and defaults off**, and no profile row is the same answer as an invisible one.
  Directory rows carry display name, headline and avatar and **nothing else** — everyone who did not opt
  in becomes part of `hidden_count`, so a space can show its size without naming anyone. One 404 covers
  "no such member", "not a member here" and "has not published".
- **`member` is a fifth public-image kind and needed all four registrations plus the collision check.**
  `build_object_key`, `lifecycle._collect_public_image_keys`, `recompute_storage._public_image_keys`,
  `module_purge_plans["membership"].public_image_keys` and `public_image_key_in_use` (new `profile_id` /
  `project_id` exclusions). All but the first fail **open**. Profiles are reached through
  `membership__makerspace`, since the row carries no makerspace column.
- **Profiles go with a `membership` purge; the membership itself still does not** (plan A7 unchanged).
- **Link URLs are restricted to http/https**, because they render as an `href` on a page other members
  read — a stored `javascript:` URL is stored XSS and escaping the text does nothing for an href. Every
  member-writable list is length-capped.
- **GitHub is never fetched on a read path.** `refresh_github_contributions` (command + Celery) does it;
  a failure keeps the last known count and still stamps `github_synced_at` so a throttled API backs off.
  Unset `GITHUB_API_TOKEN` = dormant, count stays `None`, section omitted. Changing the handle clears the
  cached count outright, or one account's total shows under another account's name. **The write-back
  is filtered on the handle that was FETCHED, not just the pk**: a member can change their handle
  while the HTTP call is in flight, and an unconditional `.update()` then lands the old account's
  total under the new name. A count under the wrong name is a false claim about a person, not stale
  data, so the raced write is dropped rather than applied.

**Staff event registration is the SAME service, with exactly one relaxation (phase 13).**
`services_registration.register(..., staff_registration=True)` relaxes only the `is_public` check —
that flag means "listed in the public catalogue", and a staffer at the door is not the public, so
without it a members-only event could not be registered for by anyone. Published, not-ended, capacity,
waitlisting, duplicates, the custom form, the write fence and the charge are all unchanged, because the
state machine has one home. The endpoint takes a `member_id` only: a person with no account is given a
walk-in record first, so there is one identity path instead of the events surface minting
half-identified attendees. `phone` is a **fallback used only when the account has none** (`member.phone
or phone`) — `EventRegistration.phone` is non-blank, so an account without a number was previously a
dead end; the public path passes none and is unchanged. The picker hangs off the EVENT
(`EventEligibleMemberListView`), inheriting `_manageable_event` rather than inventing a second answer to
"who may see this makerspace's members", and excludes the already-registered.

**A login-method switch is enforced on `/control/` too — but only while another way in exists.**
`password_enabled` lives in `LoginView` (the JWT API) *and* in `AdminSuperuserOnlyMiddleware`, which
refuses a POST to `admin:login` **before the form authenticates**, so no session is minted. Enforcing
only the API left a password door on the one surface that can turn the switch back on. Existing
sessions are deliberately not revoked: a login-method switch is a policy change, not a revocation.
- **The middleware check ALSO requires `settings.PLATFORM_ADMIN_SSO`, and that is load-bearing.**
  Social sign-in mints **JWTs for the React console and never a Django session**, so there is no
  password-free route into `/control/` today — enforcing unconditionally sealed the only page that
  can undo the switch, the moment the last admin session expired, with no application-level recovery.
  The flag is declared in settings (default False) rather than read with a `getattr` default so it is
  findable and an operator building such a route has somewhere to flip. **Do not "tighten" this back
  to unconditional without first shipping the alternative route** — the accepted consequence (a
  superadmin can still sign into `/control/` with a password) is covered by
  `backend/tests/test_module_program_security_p11.py`.
- **The rule this came from: a fix to an auth path needs its own "what is now unreachable?" check**,
  not just "is the hole closed?". The original fix was correct about the hole and created a permanent
  lockout that only the next review pass caught.

**Member profile writes are audited WITHOUT their content.** `member.profile_updated` /
`member.profile_image_updated` / `member.profile_image_cleared` record the fields touched, the
visibility transition and the project counts — never the bio, the education entries or the object
key. The audit log is append-only, so anything written there is permanently undeletable member PII,
and an object key logged there outlives the image and every row that could name it.

**Notification channels are modules, one key each (phase 20).** `email`, `telegram`, `slack`,
`mattermost` and `discord` each own a module key, so a space living in Discord ships no Slack
surface. Each is an additive **AND** in front of the credential check that already existed:
enabling a key cannot make an unconfigured channel send, and disabling it stops delivery while the
**stored webhook survives**, so re-enabling needs no re-entry.
- **`dispatch_channels.channel_module_blocks` is checked in TWO places**, mirroring the email gate:
  `dispatch_channel` (new alerts) and `_deliver_notification` (a PENDING row can sit in Celery
  across an uninstall, and a retry re-enters there). A blocked message becomes a terminal
  `NotificationDeliveryStatus.SKIPPED` — recorded, not dropped — and `notify._run_guarded` counts
  SKIPPED as **neither** delivered nor failed, because `bool(delivered_counts)` must not read a
  suppressed channel as a reminder that went out. It fails **open** on a lookup error: a broken
  capability check must not silently mute a space's alerts.
- **`makerspaces/0056` backfills `slack`+`mattermost` UNCONDITIONALLY onto existing rows** — the
  `0050` email precedent. Both were previously governed by webhook presence alone, so the opt-in
  default would have muted every upgrading space silently. Unconditional (not "only spaces that
  already hold a webhook") because granting the key restores the old rule *including* for a space
  that configures Slack for the first time next month. `discord` is **not** backfilled: it is new,
  so opt-in is correct for it.
- **The notification matrix OMITS a channel whose module is uninstalled** rather than rendering it
  disabled (`views_notification_rules._response_data` filters both `channels` and `preferences`).
  A tickable column would accept the tick, store the preference, and then SKIP every send — the
  same reasoning as pruning a tombstoned sidebar entry instead of permission-hiding it.
- **Discord is not Slack-shaped.** `webhooks.py` maps channel → body key because Discord names the
  field `content` and ignores `text` (400, nothing delivered), and trims to its hard 2000-character
  limit, which rejects rather than clips. `native_push` has **no** module key — it is governed by
  the standalone `mobile.push` feature.
- **Chat credentials are per-makerspace by nature, identity credentials are platform-wide.** The
  tenant owns the destination channel and pays for it; identity resolves before a tenant exists.
  Do not re-propose per-makerspace auth credentials — that was considered and cancelled.

**Request lifecycle alerts (0.9.0).** Hardware lifecycle adapters emit one staff inbox event per
successful submitted/accepted/rejected/cancelled/issued/return transition; the old separate submission
emit is removed. Return reminders keep their existing path. Generic machine jobs use the
`machine_service` notification feature and actual machine/type scope; reprint children notify only
after their creation commits. Printer jobs use `printing`
exclusively, so one event cannot fan out through both adapters. Configured printing and generic
machine Telegram alerts default on; explicit off preferences, channel/module and destination gates
still win. Generic machine services add no requester-email stream. `staff_notifications_enabled`
retains its staff-email/push recipient meaning, not a new chat kill switch. Inbox writes and external
fan-out retain their existing best-effort on-commit behavior; this is not a durable outbox guarantee.

**Notifications v2 — recipients, rooms, templates, scoping (phase 21).** Four additions on top of the
per-feature×per-channel matrix, all additive and dormant until configured. The governing rule: this area
fails **OPEN** to the action-based default — a broken selection, scope, module or template lookup must
never mute a makerspace. Deliberately the opposite of the *access* rules, which fail closed.
- **`integrations/recipients.py` — per-event recipient selection, where NO ROWS MEANS TODAY'S BEHAVIOUR,
  not "nobody"** (`DEFAULT_CHANNEL_STATE` has bookings email+telegram ON, so default-nobody would have
  silently stopped booking mail that flows in production). Rows become authoritative only once one exists
  for a (feature, event); deleting them all restores the action-based default. Only
  `events`/`bookings`/`maintenance`/`members` are selectable — **`hardware_requests` and `printing` keep
  `EmailNotificationMute` untouched**, being the alerts a space cannot afford to lose to a wrong backfill.
  Kinds: `role` (a real FK, so a rename keeps its rules and a delete removes them), `requester` (a **flag
  the caller reads**, never an address this layer emits), `members`, `user`. **A named `user` must hold a
  membership of that makerspace**, enforced at the picker AND re-checked at send time — bodies carry
  requester names, machine detail and booking info, so an arbitrary platform account is a hand-operated
  cross-tenant leak. A member's `receives_notifications` opt-out **always wins**, filtered in the query so
  no branch can forget it. The module gate lives inside `selection_rows`, not in front of the resolver, so
  stale rows for an uninstalled module fall back rather than mute. Native push is filtered by the same
  selection, which is why `dispatch_channel` stores the scope on the log — push resolves recipients at
  DELIVERY time and would otherwise match nothing.
- **`NotificationDestination` — one row per room, and `[None]` means the legacy column.**
  `destinations.resolve_destinations` returns rows **or the single sentinel `None`**, which every sender
  already handles. No rows for a channel ⇒ `[None]` ⇒ byte-for-byte the old behaviour, which is what makes
  migration `0021` (one space-wide destination per configured webhook **and per Telegram chat id**) safe;
  the `Makerspace.*_webhook_url` columns stay readable for a release. The query is deliberately **not**
  filtered on `is_active` — that would make a deactivated sole room read as "no rooms" and fall back to the
  credential underneath. **No scope links ⇒ space-wide**, the OPPOSITE default to role machine-scope (an
  unscoped *role* must reach nothing; an unscoped *room* is not a permission); an alert naming no subject
  reaches no *scoped* room. Credentials are typed per channel with a check constraint, never one overloaded
  column. One log row per destination (D13), quota charged per room, and `destination_label` is snapshotted
  so a queued row whose room was deleted goes terminal instead of falling through to the space-wide webhook.
- **Telegram has a separate transport.** It never goes through `send_webhook`, so both senders take
  a destination. **Telegram destinations carry NO bot token**: `resolve_bot_token` uses the makerspace
  token, then `settings.TELEGRAM_BOT_TOKEN`. Telegram is outbound only; the retained authenticated
  webhook acknowledges and discards callbacks. No message may carry decision buttons or mutate a
  request from chat. `notification_enums.MAX_MESSAGE_LENGTH` is one table for all four
  (Telegram 4096, Slack 40000, Mattermost 16383, Discord 2000) because Telegram and Discord **reject** an
  oversized body rather than clipping it.
- **Templates extend `email_templates_registry`, never a second engine.** Four FabLab streams
  (`events`/`bookings`/`maintenance`/**`membership`**) × both audiences × 20 events = 40 entries with
  declared `fields`, `sample_context` and defaults reproducing what each adapter sent inline. The `members`
  feature maps to the **`membership`** stream — the one pair where feature key and stream name differ,
  because existing `EmailLog` rows carry `membership`. `ChatTemplate` is **one body per (makerspace,
  feature, event) shared by all four chat channels** (per-channel bodies quadruple the editing surface),
  falling back to `LifecyclePayload.text` when absent, inactive, unknown, empty or broken. **Chat is a
  STAFF surface, enforced in code**: `render_chat_text` raises on a requester audience and resolves only
  STAFF entries — a webhook is a room, so "your booking is confirmed" would expose that member's name to
  everyone with channel access. Native push takes `payload.text`, not the chat body.
- **Recipient object scoping composes as `role_scope AND (rule_scope OR all)` — narrowing only.** Rule
  links reuse the destination shape (`no links ⇒ everything`); the role floor reuses `machines/role_scope`
  via the batch `manage_scopes_for_memberships` (two queries, not an N+1), never a parallel resolver. **The
  floor applies to `kind=role` rows ONLY** — applying it to `members`/`user` would make those kinds
  unusable for maintenance, since a plain member holds no machine grant and resolves to the fail-closed
  `NOTHING`.
- **Staff API + console are mandatory, not optional** — `/control/` is not proxied on the public frontend
  port, so without `notification-recipient-rules` and `notification-destinations` a space manager could not
  configure any of this. Saves **replace** rather than merge (a merge makes unticking impossible), an
  unknown/foreign scope id is a **400, never a silent drop**, a room's channel cannot be changed after
  creation, and the credential is **write-only** (blank on update keeps the stored value).
  `admin_api/notification_scope.py` is the one scope writer shared by both surfaces. Email-template
  `STREAM_ACTIONS` gained the four streams (membership is `MANAGE_MAKERSPACE`-only: it carries applicant
  identity) plus a module gate.
- **G4/G5 fallout:** `integrations/health.py` gained a `chat_destinations` section reporting every room
  (configured / last delivery / last error, never the credential) plus the channels still on the legacy
  path. And `module_purge_plans` gained one plan per chat channel key: a destination holds an encrypted
  secret, so uninstall-then-purge of `discord` must destroy it. Delivery history survives (`SET_NULL` +
  label).

**Presence geofence is ADVISORY, not an access gate (C.7).** Browser coordinates are spoofable, so
`presence.geofence.evaluate_geofence` only classifies a reading (in_range / distance+accuracy buckets, raw
coords never stored) and records it in the `presence.started` audit — it **never blocks** session creation,
and the client never hard-blocks check-in on a location error. Do **not** convert it into a fail-closed gate
without an unforgeable proximity factor (owner decision). Dormant/self-host safe: no geo config ⇒ no check,
and the `geofence_enabled` bootstrap flag is **omitted entirely** (byte-for-byte-unchanged invariant).

**One colour vocabulary, and `tone-*` is GONE.** The four pastels existed twice under two names —
`--color-accent` == `--color-tone-blue`, `secondary` == `tone-pink`, `success` == `tone-mint`, `warn` ==
`tone-yellow` — so which name a component reached for was historical accident. The semantic vocabulary won
(`bg-success` says why the colour is there; `bg-tone-mint` does not) and the `tone-*` tokens are deleted
from `index.css` and `tailwind.config.ts`.
- **THE MIGRATION WAS NOT A RENAME, and treating it as one breaks dark mode.** Only the FILLS were
  byte-identical: `tone-*-ink` stays **fixed dark** in dark mode like `on-*`, while `{name}-ink` goes
  **light**. So all 39 `tone-*-ink` call sites map to **`on-*`**; mapping them to `-ink` puts light text on
  a light pastel fill. Fills map straight across.
- **The palette is the Space Works Design System's, from the submodule.** `frontend/src/index.css` imports
  `vendor/spaceworks-design-system/tokens/tokens.css` (v2.6.0 @ 5225d59) and declares no `--color-*` of its
  own; change colours by bumping the submodule, never by redeclaring a triplet. `accent` (Maker Teal) =
  interaction, primary actions, active nav, staff chrome; `brand` = the stranger-facing main action
  (`.desk-button-secondary`); the old Tailwind name `secondary` is now Workshop Orange (DS `emphasis`), the
  decorative second colour; `success`/`warn`/`info` keep their status meaning; `danger` is the only red.
  See `/DESIGN.md` for the full old-to-new map.
- **The display face was never unused — it was suppressed.** `@layer base` maps every `h1`–`h6` to the
  display face (Outfit Bold 700: open-licence fonts only, Gilroy is deliberately not shipped and
  `frontend/postcss.config.js` strips its `@font-face`; Outfit 400-700 is also the UI/body face and sets
  codes, IDs and QR values with tabular figures — the DS has no monospace family, so `font-mono` resolves to
  Outfit; Unbounded is `font-accent`. All come from the submodule's `fonts/` through tokens.css's
  `@font-face` rules; `font-synthesis: none` is on). The scale lives in `frontend/src/styles/type.css` as `text-display-*`, `text-h1..h4`,
  `text-title`, `text-body*`, `text-label`, `text-caption`, `text-overline`, `text-mono`; the legacy
  `.title-page` / `.title-panel` / `.title-section` / `.eyebrow` names share those rules (h1 / h3 / h4-ish /
  overline) so the decision sits in one place, not in 450 class strings. `lib/cn.ts` registers the custom
  `text-*` / `shadow-*` names with tailwind-merge — without it `cn("text-h1", "text-ink")` drops the size.
- **Two token layers, and `line` changed meaning.** `--color-*` triplets are the DS palette (and what the
  contrast guard parses, from the submodule's tokens.css); `--sw-*` roles in `styles/roles.css` map onto them (`canvas`, `subtle`, `fill`, `emphasis`, `line`,
  `line-strong`, `ink-secondary`, `ink-muted`, `primary`, `{success,warning,danger,info}-{bg,fg}`). The
  Tailwind name `line` is the DS decorative divider, never an essential boundary (`line-strong` is DS
  boundary-strong); `shadow-brutal*` and
  `shadow-hardsoft-*` survive only as aliases of the flat/raised shadows. Breakpoints are sm 640 / md 960 /
  lg 1200.
- `tests/test_frontend_theme_contrast.py` asserts the DS contrast matrix's required pairs (brand spec section I):
  every text ink on the four neutrals and six soft grounds, every `on-*` label on its fill in rest/hover/active,
  the sidebar, focus and the control boundary. It fails (not skips) when the submodule is not checked out.
- **Buttons are a CLOSED FAMILY in `@layer components`**, not per-component class strings: `desk-button`
  (neutral outline), `-primary` (staff main action, teal fill), `-secondary` (public/member main action, DS
  brand fill), `-success`, `-warn` (solid status fills with their `on-*` labels), `-danger` (outline, never a solid fill), `-ghost`
  (quiet tertiary, accent ink); `desk-button-sm` / `-lg` are size modifiers. All use the DS 10px control
  radius and sentence case. Each carries `min-h-11` at every size and the same `focus-visible` ring, so adopting one fixes the touch
  target and the keyboard focus together — most of why the family exists. The React `Button` in
  `components/ui` is the same family as a component (`primary | secondary | quiet | danger | danger-quiet |
  inverse | success | warn`).
- **Colour VARIES but is never RANDOM.** A repeating set distributes the four tones so a screen shows the
  whole system, but the tone is a **stable** property of the thing — assigned by meaning
  (`DashboardPanel.TILES`) or derived from identity (`MemberDirectory.identityTone`, a character-sum hash).
  Never `Math.random()`, never index-by-render-order, never over something already semantically coloured.
- **A tone is NEVER expressed as `border-l-4` on a card.** A side-tab accent stripe is the most recognisable
  generated-UI tell and the design detector fails on it; it was reached for twice, so the rule is written
  into `docs/superpowers/specs/2026-08-13-design-language-brief.md`. Carry the tone in the heading ink, the
  number, a badge, a `/15` tint, or a 1px full border.
- **On a filled tile every text colour must come from the fixed `on-*` set** (or `text-bg` for `danger`)
  — or use a soft status pair instead. `chip*` / `status-box*` / `Chip` / `StatusChip` now use the
  `{success,warning,danger,info}-bg` + `-fg` pairs, which are designed per theme; never mix a pair's `-fg`
  with a solid pastel fill or a solid fill's `on-*` with a soft `-bg`. A tile that added `text-danger` to
  the number and left the label `text-muted` once rendered dark red on red and grey on red.

**Accessibility floor (phase 22).** Four rules, each with a real counter-example in the tree:
- **Text contrast is drift-guarded from the backend suite.** `tests/test_frontend_theme_contrast.py` parses
  `frontend/src/index.css` and fails any text token below AA (4.5:1) on `bg`/`surface`/`panel`, or
  `--color-focus` below 3:1. It lives in pytest because **vitest resolves CSS imports to an empty string**
  under its default config (`?raw` included), so the check is impossible there; `docker-compose.dev.yml`
  already mounts `./frontend:ro` into the backend for this class of guard (`features.ts` is the precedent).
  Parse with comments stripped: the theme's own notes contain `{name}-ink`, whose brace ends a naive block
  scan early and hides every token after it.
- **`focus:outline-none` is banned.** Tailwind applies it on `:focus`, which subsumes `:focus-visible`, and
  `@layer components` outranks `@layer base` — so one `focus:outline-none` in a `.desk-*` class silently
  defeats any global focus style. Components carry `focus-visible:outline-2 focus-visible:outline-offset-2
  focus-visible:outline-focus` on a dedicated `--color-focus` token, not the pastel accent at `/40` alpha,
  which never reached 3:1.
- **A skip link needs `tabIndex={-1}` on its target, and the target must always render** (outside any
  conditional — the print page put `#main-content` inside `{enabled ? ... : null}`, so the link pointed at
  nothing while the module was loading or off). Without the tabindex the browser scrolls but leaves focus
  behind. The target is the **content region, not `<main>`** — these pages nest `<header>` inside `<main>`.
  `MemberArea` uses the shared public header, so it has a skip link like the other public pages.
- **Collapsed content is unmounted, never `hidden`-but-present** (`CollapsibleSection`), or keyboard users
  tab into controls they cannot see. Its count is one text node (`` `${n} items` ``) because the
  accessible-name algorithm trims each node and joins with no separator — `{n}<span> items</span>` is
  announced as "3items".

**Console parity principle.** Every backend lifecycle capability reachable in the Django `/control/` admin
must have a React staff-console surface — a capability with no console surface is a latent dead/broken
feature for normal staff. New workflow actions ship their staff UI in the same batch.

**Who may submit a borrow request is DERIVED, and `membership` + account-less requests is an impossible
pair.** `apps/makerspaces/request_access.py` is the only answer to the question. Four states fall out of
the single `public_request_mode` column plus the `membership` module: `membership` on (regardless of the
incoming stored mode) → **members**; with `membership` off, mode `disabled` → **accounts** (any active
signed-in account), mode `anyone` → **anyone**, and mode `checked_in` → **checked_in**. The last two are
account-less modes. `checked_in` also requires a configured upstream URL and a bound `checkin_space_id`;
the trust boundary and roster rules are documented under **Check-in gated requests** below rather than
duplicated here.

Membership plus either account-less mode must not exist, because `RequestSubmitView` takes its anonymous
branch *before* any membership guard runs, so a row carrying both would walk a stranger straight past the
membership requirement the operator had just switched on. It is enforced at three depths and all three
are load-bearing: `Makerspace.save()` reconciles the mode so **no writer** can persist the pair (module
install/uninstall, `apply_profile`, the `/control/` capability matrix, `setup_instance`, `seed_demo`, a
bare `obj.save()`) — and it appends `public_request_mode` to `update_fields` so a partial save cannot leave
the row inconsistent; the deliberate operator-facing writer, `set_request_access`, takes the row lock and
**refuses** an explicit request for an account-less mode while `membership` is installed (and refuses
`checked_in` without both of its prerequisites), while the module path *forces* the stored mode closed;
and the request-access helpers re-derive the policy at request time so a row from raw SQL or an old restore
still fails closed. Migration `makerspaces/0068` performs the data transition and its closing operation is
deliberately **not reversible**; `makerspaces/0069` adds the database constraints. Turning `membership` off
never re-opens account-less requests — opening an unauthenticated write surface is an explicit act, never a
side effect.

**A core module must work with every optional module uninstalled.** Two halves. The *declared* half is
checked at import time: `module_registry._validate_registry` refuses a registry where an `is_core` module
names a non-core key in `requires_modules`. The *undeclared* half — core code reaching for a row an optional
module owns — has no sound static check in this codebase, because an app label is not the unit of module
ownership (`hardware_requests` owns core `request_workflow` **and** optional `guest_handover`; `admin_api`
owns core `staff_admin` and many optional surfaces), so no per-file rule can tell a legitimate
optional-module gate from a genuine violation. It is covered behaviourally instead, by
`tests/makerspaces/test_core_module_independence.py`: the core loan spine (catalogue → submit → staff queue
→ accept → public status) is driven over HTTP on a core-only makerspace and on `core + every optional
module except M`, for every optional `M`, with the **test identity built to match each configuration** —
with `membership` installed the spine legitimately needs an active member and an open presence session, and
a test that always used a plain account would be refused before reaching the code under test and would
prove nothing. This is the regression `9e496997` shipped: core `request_workflow` called
`require_active_member_presence` unconditionally and the default `recommended` profile ships no
`membership`, so a fresh self-host install 403'd every public borrow request. Do not weaken the claim in
that file's docstring; it says what it proves and what it does not.

**Telegram is an OUTBOUND channel. Chat is not a decision surface.** The inline accept/reject keyboard and
the callback route that served it are gone: `LifecyclePayload` has no `telegram_reply_markup`,
`telegram.send_message` has no `reply_markup` parameter, and `TelegramWebhookView` acknowledges and
discards every callback. The webhook **route is kept on purpose** — a deployment that already ran
`setWebhook` has the URL registered, we cannot call `deleteWebhook` for them, and Telegram retries a
non-2xx for hours, so a 200 is the graceful retirement and a 404 would be a permanent error loop in
someone else's infrastructure. The secret check stays even though nothing acts behind it, because an
endpoint that had quietly stopped authenticating is exactly what would turn a reintroduced callback into a
vulnerability. The one-bot-per-makerspace rule (D16) survives on its **outbound** half only — one sender
identity across a tenant's rooms, one token secret — since its original inbound justification expired with
the buttons. Reintroducing a button means per-bot webhook secrets and inbound routing first.

**Accepting and rejecting a borrow request are one-at-a-time acts.** The `/control/` bulk `accept_selected`
and `reject_selected` actions were removed; `admin_request_review.RequestReviewAdminMixin` serves a
per-request review page instead, showing requester identity, contact-verification state and per-item
accepted quantities. Accepting reserves stock and rejecting closes a person's ask, and neither is a
judgement made about twenty rows from a checkbox column. The mutations still go through
`request_workflow`, so the state machine, audit entry and notification fan-out are unchanged — only the
entry point moved. The review URL must keep `admin_site.admin_view`, must load through
`self.get_queryset(request)` (the superadmin queryset excludes hard-hidden makerspaces), must re-check
`has_change_permission`, and must parse quantities as ints before calling the workflow.

**Accepted-request cancellation is staff-only and wholly unissued.** `workflow.cancel_request` delegates
only `accepted → cancelled` to `cancellation_workflow`, requiring an authenticated, active actor without
a password-change gate and canonical `REJECT_REQUEST` authority in the exact request tenant. No public
requester or handover-only authority is added. Pending reads require accept OR reject; accepted reads
require issue OR reject. History gives issue holders the previous terminal statuses plus cancelled;
reject-only holders see rejected/cancelled only. Active-loan authority stays issue-only.

The transaction fences mapped PII **before** locking the request, verifies the locked tenant, rejects any
issue actor/time/evidence, nonzero issue/return/damage/missing/needs-fix item counter, return/accountability
record, asset link or public loan (regardless of outcome). It clears only the same-tenant request's optional
box FK through the handover owner **before product locks**; physical box state and immutable scans stay.
The availability owner locks products in PK order and proves the pooled reservation equals **all accepted
request demand plus independent physically reserved assets**. Quantity-tracked asset backing, foreign
bindings, shortage, surplus and an individual available bucket inconsistent with physical AVAILABLE minus
accepted demand refuse atomically; cancellation never repairs drift. Only this request's accepted quantity
moves reserved → available; approval quantities/actor/time, totals, issued stock, assets and other requests
remain unchanged. A duplicate cancellation is a conflict without another stock release or audit event.

`cancellation_reason` is trimmed, required, at most 500 characters and source-scoped encrypted PII without
a search index. It appears only on authorized staff detail; public bearer status remains minimal. Existing
`closed_by`/`closed_at` identify cancellation and derive its timeline event. `request.cancelled` audit
metadata records `reason_recorded: true` and, only when present, typed `previous_box_id` (`boxes.Box`), never
the reason. Generic requester/staff notifications use the existing on-commit fan-out and verified-contact
safeguard; no reason enters notifications. `/control/` uses the guarded per-request review page with a
reason and explicit confirmation, never a bulk cancellation or direct status write.

**The shared account-less requester principal is not a person, and no per-PERSON aggregate may rank it.**
Every anonymous submission in a makerspace points at one `Makerspace.anonymous_requester`, so grouping by
`requester_id` folds every unrelated stranger into a single fictional human. `_repeat_offenders`,
`_top_borrowers`, `globally_ranked_borrowers` and `_restricted_requesters` exclude
`anonymous_requesters.anonymous_requester_ids(...)` **before** any limit or slice, so the principal cannot
displace a real borrower from the top N. The excluded damage and loss is not dropped: `accountability_data`
reports it as an additive `anonymous_accountability` total, because an accountability panel that silently
lost every account-less incident would be worse than one naming a fake person. Per-request rows keep
showing, but route their `requester_username` through `display.requester_label` so an overdue account-less
loan shows the contact the borrower gave rather than the principal's internal `member_<uuid>`. Restricting
the principal is refused at the write side by
`accounts.principal_guards.refuse_anonymous_requester_access_mutation` — it would restrict every future
account-less requester at once — and the read-side exclusion is the backstop for rows predating that guard.
The staff console marks an account-less request's row and drawer **Unverified contact** when
`requester_contact_verified` is false (`QueuesRequestDetail.hasUnverifiedContact`); check-in requests are
excluded because their identity is the roster match, shown as **Checked in**, not the absent contact.
## Inventory and stocktake integrity (D2)

- **Tracking mode** changes only through `availability_tracking.change_tracking_mode` (locked; empty product
  only: no non-zero bucket, no assets, no open loan). A refusal is `TrackingModeChangeRefused` -> 409
  `tracking_mode_locked`. Product PATCH, bulk-import update and asset generation all use it; the `/control/`
  change form shows `tracking_mode` and the quantity buckets read-only. A **stocked** product converts only
  through `availability_conversion` (`convert-to-units` / `convert-to-quantity`), which also refuses (409
  `tracking_mode_locked`) while a self-checkout problem report on the product awaits triage: triage settles
  the report's units on the backing they came back on, so converting first would leave it nothing to move.
  Conversion commits the stock backing and its audit entry together. Converting to quantity also retires
  the units and revokes their QRs in that transaction. The item editor exposes those records read-only
  under **View unit history** after converting. Conversions and single-unit retirement re-check staff
  modules, account standing, visibility and edit authority after acquiring the makerspace lock.
- **Individual-tracked reservations** are never recomputed from asset rows: `reserved_quantity` is owned by
  the request workflow, so reconciliation must keep it.
- **Stock transfers** may only move an asset to `available`, `maintenance` or `damaged`, and refuse issued or
  loan-linked assets (checked under the lock).
- **Product stocktake lines are quantity-only.** Individual-tracked tools must be counted through
  asset rows/QRs. Creation refuses an aggregate line (400); application **skips** one (legacy, or counted
  before the item was converted to unit tracking) and lists it in `skipped_lines` with a reason, applying
  the rest — it never writes an aggregate count onto unit-backed buckets. Batched asset generation also
  rechecks `qr_print_batches` under the makerspace lock.
- **Asset generation has two count semantics** (`POST /admin/products/<pk>/assets/generate`). Default
  (QR Tools): units without an active QR are labelled first and only the rest of `count` creates units.
  `add_units: true` (the item editor's Add units): exactly `count` new units are created and every
  unlabelled live unit is labelled on top, so the stock always grows by `count`; the quota check covers only
  the new units and the audit meta records `labelled_existing`/`created`. Retired units never get a QR.
- **Cross-makerspace quantity transfers** match destination categories by their local slug, never a
  foreign category FK. A missing destination match remains uncategorized. Missing/foreign stock
  references return scoped 404s and roll back the entire operation.
- **Stocktake approve/apply**: any `manage_makerspace` holder in the stocktake's makerspace (superadmin
  included, except where the makerspace is hidden from them), **including the person who completed the
  count** — the owner chose self-approval over the former four-eyes rule (2026-11), and rows with no
  recorded completer follow the same rule. Accountability is the record, not a second person:
  `completed_by` and `approved_by` are both kept and the `stocktake.approved` audit entry carries
  `completed_by_id` beside the approving actor. The rule lives in `operations/stocktake_authority.py`, is
  enforced inside the locked services (so `/control/` obeys it) and is exposed as `can_approve`/`can_apply`.
- **One request per box.** A container assigned to an open request (`accepted`, `issued` or
  `partially_returned`) cannot be assigned to another until that request is returned, closed with issue or
  cancelled (cancellation clears the assignment). `handover_workflow.assign_box` refuses under the box row
  lock: another request holding it as **accepted** is a 400 `box_validation_error`, one with it **out on
  loan** a 409 `box_unavailable`; both name the other request number. It is deliberately *not* a DB
  constraint: shared accepted assignments made before the rule (2026-11) still exist, so re-scanning the
  box a request already holds is allowed and those pairs still issue and return — the older
  `uniq_active_loan_per_box` constraint still lets only one of them be out at a time. The holding statuses
  and the holder lookup live in `hardware_requests/box_holding.py`; the container list/detail expose the
  holder as `held_by_request_id`, which the issue form's container picker uses to disable held boxes.
- **Bulk import** refuses reserved/issued/damaged/lost columns on create, bounds quantities, and attaches
  `image_key` through `public_image_attach.finalize_product_image`. A **create** row with
  `tracking_mode=individual` must carry `total_quantity`/`available_quantity` of 0 (per-row error otherwise,
  in preview and apply): individual counts are derived from asset rows and an import creates none, so any
  quantity would be phantom stock the next reconcile silently zeroes. Units are generated afterwards with
  their QR codes.

- **All individual item creation starts with zero stock**, including the admin API. Generate verified
  units afterwards in QR Tools. Manual API and `/control/` quantity changes use the locked
  `availability_manual_adjustments` wrapper and reject individual items; the underlying
  `adjust_quantities` remains available for asset-backed transfers/rebinding. Procurement refuses
  individual create/topup atomically. No automatic repair of existing counts is performed: verify
  physical units before generating assets. Reservation errors distinguish missing unit rows from
  unavailable/reserved units and identify the product.

- **Manual quantity adjustments carry optional preconditions** (`POST /admin/inventory/<pk>/adjust-quantity`).
  Each delta is bounded to ±1,000,000 (`serializers_inventory_assets.MAX_ADJUSTMENT`; the buckets are
  32-bit, so a typo is a 400, never an overflow 500) and at least one delta must be non-zero.
  `expected_available` / `expected_damaged` / `expected_lost` are the counts the client computed its
  deltas from (the console's "Set available 5" is a delta from the count on screen);
  `availability_manual_adjustments.adjust_manual_quantities` compares them **under the product row
  lock** and refuses a mismatch with `StaleStockCount` -> 409 `stale_count`, writing nothing. That turns
  a stale screen or a double submit into a reload prompt instead of a wrong number. Omitted fields are
  not checked. The `/control/` **Adjust quantities** action validates with the same
  `InventoryQuantityAdjustmentSerializer` (it does not send expectations) — never a parallel form with
  its own bounds.
- **Archived items** (`InventoryProduct.is_archived`) leave the lending catalogue but never strand stock.
  `request_workflow.accept_request` refuses (400 `validation_error`) a line with a non-zero accepted
  quantity whose product is archived, reading the flag from product rows it locks in pk order first
  (the order `reserve_for_request` re-locks them in); declining that line with 0 is allowed. A request
  accepted **before** the archive still issues and returns, and archiving stays allowed while stock is
  reserved or on loan — the console's archive confirmation states those counts. Direct handout and
  self-checkout already refuse archived items. Staff request rows expose `product_is_archived` so review
  shows an **Archived** chip. The fix shelf keeps listing archived items (broken units must still be
  repaired or scrapped) and marks them; container contents list no **retired** units (history keeps them).
- **Reports: history includes archived items, shelf figures do not.** `taken-items`, `most-lent`,
  `top-borrowers` (and the organization-wide borrower ranking) count past loans of archived items. The
  summary's shelf figures (`products`, `assets`, `available`/`damaged`/`missing_quantity`) exclude them;
  its loan figures (`active_loans`, `issued_quantity`) include them, so the two always agree — an open
  loan is not ended by an archive.
- **Unarchiving is a quota event.** An archived item and its live units are outside the `products` /
  `assets` counters, so `inventory/archive_quota.lock_product` (makerspace row, then product row) checks
  both before an unarchive. The staff PATCH and the `/control/` change form (`InventoryProductAdminForm.clean`,
  inside the admin's atomic change view) both go through it.
- **Every product/asset creation point checks `limits.check_quota`**, including the ones that are not a
  "create" in the UI: a stock-transfer **split row** (`services_transfer_splits`), a **cross-makerspace
  destination product** (destination's quota) and a **cross-makerspace asset move** (`boxes/asset_rebind`:
  one asset, plus one product when no same-name destination item exists — checked before the product row
  locks). Managed limits are dormant on self-hosts (`resource_limit` returns `None`), so these are no-ops
  there.

- **Stocktake freshness.** Count-time snapshots record the subject's scope, location, status and
  underlying stock. Apply locks the subjects and skips stale lines with a recount reason. Legacy
  lines without a usable snapshot also need a recount. Other valid lines can still apply, and each
  successful adjustment records its movements and before/after buckets.
- **Transfer replay and lock order.** Lock both makerspaces in primary-key order before inventory
  subjects. Lock asset rows before the sorted set of source and potential destination product rows.
  A replay of the same transfer key and fingerprint returns the recorded transfer. Without a key,
  the body fingerprint acts as the key. Supply a fresh `idempotency_key` for each intentionally
  identical transfer. A reused explicit key with different input is refused.
- **Counted fix-shelf moves.** The staff console supplies `expected_needs_fix` and
  `expected_available` together. The availability service compares them under the product lock
  before shelving, repairing or scrapping. A mismatch returns 409 `stale_count`. Older API clients
  can omit both counts. Every successful move audits the before and after bucket totals.
- **Problem-report triage is an inventory operation.** Active staff with tenant-scoped
  `EDIT_INVENTORY` can list open reports and settle them through
  `/api/v1/admin/makerspace/<id>/problem-reports` and its triage/resolve subroutes with Reports off.
  The accountability analytics and audit log have their own grants and module gates.
- **Purchase and stock posting.** Purchases start requested and advance through approved, ordered
  and received. Staff can cancel before receipt. Receipt posting locks the purchase, limits the
  delivery to the ordered quantity minus `inventory_received_quantity` and records the resulting
  product. A later delivery requires a new key and must top up that product. Replay the same key
  and payload to recover the original result. Quantity and unit costs are frozen after posting,
  and received purchases are retained. Migration `procurement/0008` recovers posted counts from
  existing receipt audit events. It preserves legacy completion markers, since mutable old order
  quantities cannot establish an outstanding balance.
- **Report visibility and units.** Public most-lent rankings, historical issued totals and live
  quantity totals include currently public, unarchived items with both `exact_count` and
  `show_public_count`. Catalogue size and recent additions use public visibility. The deployment
  inventory summary returns one row per eligible makerspace, including spaces with zero stock.
  Organization payment totals group by currency, subject and status. Maintenance costs retain
  the recorded currency so amounts in different currencies are never added together.
- **Maintenance document deletion** persists a delete request before object I/O and keeps the row
  and key reserved if deletion or quota settlement fails. Retry the same document deletion after
  restoring storage access. A confirmed surviving reference, including a completed tenant import's
  object journal, allows the attachment to be unlinked while retaining object versions and managed
  quota at deletion time. The deletion audit records that the object was retained. Storage
  reconciliation counts the retained maintenance bytes once when the deletion audit matches a
  verified target still owned by a local completed import, even after the journal becomes its
  sole owner. Foreign references alone do not contribute to that makerspace's recalculated usage.
  When no other reference exists, completion rechecks
  references after object deletion and releases managed quota only with local charge proof, in the
  transaction that records deletion and removes the row.

## Handover roles and the retired Guest Admin

**Guest Admin is no longer a built-in role** (migration `makerspaces/0052`); handover staff get a **custom
role** holding the handout actions. `rbac.HANDOUT_ACTIONS` is no longer a cap on what a role may hold
(`role_services._validate_actions` dropped that branch) and now only defines what counts as handover-only
for `rbac.is_handout_only`, which decides how narrow the console is. A handout role issues accepted
requests, creates **direct handouts** (`ISSUE_DIRECT_LOAN` is in the set, pinned by
`test_guest_admin_can_create_direct_loan`), processes scoped returns, and uploads evidence — through the
same evidence/QR/remark/audit workflow as staff. It still cannot accept/reject requests, edit inventory,
or manage QR unless granted those actions. `ISSUE_DIRECT_LOAN` implies `VIEW_INVENTORY` (the handout
picker lists inventory); because `VIEW_INVENTORY` is a handout action too, a role holding only direct
loans still reads as handover-only. **Both enum members are gone**: `makerspaces/0053` moved every
remaining `role="guest_admin"` membership onto a real role row (reusing the space's untouched handover
role only when its actions still equal the frozen six, else creating a collision-safe "Front Desk" role)
and `0054` dropped the choice; `accounts/0009`/`0010` did the same for `User.Role.GUEST_ADMIN`. The
`_MEMBERSHIP_ROLE_ACTIONS` fallback entry went with them, so `print_manager` is the only frozen legacy
string left. Tests build a front-desk staffer through `tests/handout_roles.py`
(`handout_role`/`grant_handout`/`make_handout_member`), whose default action set
is deliberately the exact six the built-in granted. The `guest-admin/` **URL paths** in
`hardware_requests/urls.py` are untouched: they are the handover API surface (module key
`guest_handover`), not the role, and renaming them would break clients.

**A reviewed handover may issue fewer than approved.** Both
`POST /api/v1/admin/requests/<pk>/issue` and `POST /api/v1/guest-admin/requests/<pk>/issue`
use the same workflow. `issue_quantities` maps request-item IDs to actual counts. Omitted lines
default to accepted minus broken. The workflow preserves the original approval and, under the
inventory locks, removes each accepted reservation exactly once. Counted broken units and
individually scanned broken units go to `needs_fix` or are removed, according to the selected
disposition. Sound units left behind become available. Individually tracked units require one
unique QR for each unit issued or rejected as broken. Released sound units need no scan. A
voluntarily reduced quantity requires a trimmed `short_reason` of 1–500 characters, recorded in
`request.issued_short` for each affected line. When every issue quantity would be zero, use the
accepted-request cancellation workflow. Issue evidence and assigned-container confirmation are
still required.

**Assignment, issue and upload are separate grants.** `ASSIGN_BOX` can read the accepted queue
in scope and assign a container. `ISSUE_REQUEST` can issue against the current assignment.
`UPLOAD_EVIDENCE` controls evidence upload independently. Both issue URLs accept
`expected_box_id` and `expected_assignment_revision` from the confirmed request. Use a null box
ID for a loose handover. The locked comparison catches reassignment, including a change back to
the same container. Issue also checks that the assigned container and label are still eligible.

**Reviewed scan provenance is explicit.** `capture_source` distinguishes camera, manual entry
and list selection. A list assignment records a revision with `box.selected`. A reviewed return
can confirm the assigned container by its ID with list provenance, which creates a return event
without a physical scan. Camera and manual paths validate the matching label and preserve their
source on the immutable scan event. For individually tracked assets, a list outcome changes the
asset ledger without creating a scan. Camera or manual outcomes require a matching asset QR.
Missing outcomes never create a scan. Legacy records without a known source remain unspecified.

**Outstanding loans keep their settlement paths.** The accepted container hold excludes public
checkout and direct handout as well as other reviewed assignments. Disabling new public lending
does not invalidate an outstanding return in a servable makerspace. The authenticated return-access
read checks membership, waiver, presence when installed, and the caller's own outstanding public
loan. It remains available when the presence app is tombstoned. A direct return can use the
recorded loan QR even if that label was subsequently revoked. Direct returns without a recorded QR
set use an active label for the loan container when one exists. Reviewed returns accept a revoked
label still bound to the assigned container. For a revoked asset label, the historical issue scan
must also prove that the same QR identified that asset. New QR scan events snapshot the target
type and ID at the time of the scan, so a rebind does not rewrite the original target.

**Print Manager is retired too** — migration `makerspaces/0046` historically reassigned its memberships
to Machine Manager, whose `MANAGE_MACHINES` implies the internal `MANAGE_PRINTING` alias. Migration
`machines/0026` now binds remaining null-FK `print_manager` memberships to a newly created bounded
local machine role. The frozen fallback string remains for compatibility, not as a new role grant.

## Separability and tombstoning

**Separability: two registries, and the gap that fails OPEN (Phase 7, `apps/separability/`).**
An app can be **tombstoned** — surfaces gone, rows and migrations retained (`apps/printing`,
`apps/roadmap` are the precedent) — and that forces two registries with opposite lifetimes.
**Retention** (PII field mappings, purge plans, storage collectors, historical payment subjects) is
registered **even when tombstoned**: deregistering it makes retained rows unpurgeable and
unencryptable and strands private S3 objects nothing can name. **Runtime** (URLs, reports, admin,
frontend surfaces, origin-scope routes) registers only while the app is active.
- **A missing PII registration fails OPEN, which is why B3 is a system check and not an assertion.**
  `ScopedPiiModelMixin` asks the registry for a model's fields and reads an empty answer as "holds no
  PII"; every protection then no-ops in the safe-looking direction — `__getattribute__` returns the raw
  column, the `bulk_create` guard passes, the save boundary writes no envelope, the write fence is
  skipped — and the row lands in the clear with nothing raised. `separability.E001` now **refuses
  startup** (verified: deleting `bookings.Booking` from the map makes `manage.py check` a
  `SystemCheckError`), and `UnmappedPiiModel` is the runtime backstop for a `--skip-checks` process.
  The check is deliberately **not** gated on `PII_ENCRYPTION_ENABLED` — the deployment that has not
  enabled encryption yet is exactly the one that will, and the gap must be caught before the flip.
- **Registration happens in `AppConfig.ready()`, so it must be query-free and idempotent** — `ready()`
  also runs for `migrate`, `makemigrations`, tests, Celery workers and management commands.
- **`apps.separability` must stay LAST in `INSTALLED_APPS`.** Django imports every models module, then
  calls every `ready()` in list order; being last is what guarantees all registration precedes
  `finalize()`, which freezes the maps. Registering after the freeze raises rather than mutating a map
  some consumers already read.
- **Duplicate keys are fatal, never last-write-wins** — two apps claiming one purge node or PII model
  means one is silently unprotected, and the loser is invisible.
- **Consumers call accessors (`fields_for_label`, `all_fields`, `registered_labels`, `runtime_active`),
  never `from ... import BY_MODEL`/`ALL_FIELDS`** — a module-level import binds an import-time snapshot
  that stops being true once registration is per-app.
- **`runtime_active(app_label)` replaces `apps.is_installed()`** at the two call sites that had it
  (`member_activity_service`, `reports_health`): a tombstoned app is still installed — it must be, or
  its migrations unapply — so `is_installed()` answers "are the tables there?" when the caller means
  "are the surfaces live?". Unregistered defaults to **active**, so no app must opt in to keep working.

**Tombstoning an app: `TOMBSTONED_APPS` + `SEPARABLE_APPS` (Phase 8+, `separability/tombstones.py`).**
A tombstone is a **deployment** decision, never per-tenant — URL routing, admin registration and the
OpenAPI schema are process-global, so an app's surfaces are present for everyone or absent for everyone.
It composes with, and does not replace, the per-makerspace `enabled_modules` switch: a module is usable
only when the tenant enabled it **and** the deployment ships the app. The env var names **app labels,
not module keys** (one app can own several keys — `printing`/`machines`/`machine_service` are all
`apps.machines`), and it never touches data: rows, migrations, purge plans and PII mappings all stay.
- **`payments` is separable; `updates` is now retired.** A makerspace that takes no money
  online ships **no Stripe surfaces at all**. The import counts are a red herring — 26 modules import
  `apps.payments` and every one keeps working, because a tombstone removes *surfaces*, never models: the rows stay
  readable, purgeable and nameable by the retention registry. Three things this needed beyond the
  standard pattern:
  - **The Stripe webhook is spliced out, not left answering.** An endpoint that still verified and
    settled a charge for an app whose reconciliation console is gone would move real money nobody
    can see. `config.urls.separable_paths` is the shape of `separable()` for inline single-view
    routes rather than an app urlconf.
  - **Some routes live in another app's urlconf.** `admin_api` owns the staff surface for payments,
    so those cannot be removed by dropping an `include()` — `admin_api/urls.py` has its
    own in-place `_separable()` gate. The tombstone tests assert a **neighbouring** route in the
    same list still resolves, because splicing in place is exactly where an off-by-one removes too
    much.
  - **`_managed_item` had to become None-safe.** It called `_item(...)` and then subscripted the
    result; `_item` returns `None` for a tombstoned app, so the Stripe Connect entry would have
    turned a supported tombstone into a boot crash.
  `payments` owns a module key, so `available_modules` drops it when tombstoned; `unavailable_apps()`
  also tells the console which apps are absent, including keyless `warranty` and `presence`.
  `TOMBSTONE_PROFILE_APPS` in `tests/tombstone/conftest.py` now contains **nine** apps, including
  `tenant_migration`, whose whole superadmin surface is separable.
- **The in-app updater is retired; only its model stays, for one release.** The update panel,
  admin API routes, `/control/` page, `update_control` command and `updates` module key are
  removed, and makerspaces migration `0070_remove_in_app_updates` strips `updates` from every
  `enabled_modules`. `apps/updates` keeps only `PlatformUpdateSettings` and its migration for
  one release: a failed deploy rolls back without migrations and the previous image needs that table, and compound backups refuse any table no installed model classifies.
  The next release deletes the app and drops the table together; never drop the table while
  the app is installed, nor uninstall the app while the table exists.
  `updates` is absent from `SEPARABLE_APPS`, so E007 would refuse a stale
  `TOMBSTONED_APPS=updates`; `setup.sh` and `update.sh` strip that label first
  (`scripts/retire-update-tombstone.sh`).
- **Still NOT separable, with reasons:** `integrations` (platform mail carries password reset and
  email verification — removing it locks users out of their own accounts), `encryption` (the
  `ScopedPiiModelMixin` substrate six models depend on), `operations` (owns six module keys and the
  report registry that `machines`/`bookings`/`events` builders extend), `apiclients` (its HMAC
  middleware authenticates the whole public API surface), plus the core apps. `machines` is
  removable in principle and is the remaining piece for an inventory-only install; it has the widest
  surface area of any candidate and is deliberately left to its own phase.
- **`SEPARABLE_APPS` is declared, not derived.** Nothing in the module registry encodes "can this app's
  surfaces be removed without leaving the rest incoherent" — `is_core` comes closest and is a different
  question (`apps.makerspaces` owns only non-core modules yet is the tenant root; `apps.inventory` owns
  a core module *and* two optional ones). Anything in `TOMBSTONED_APPS` but absent from
  `SEPARABLE_APPS` **refuses startup** (`separability.E007`), which turns a typo,
  a dotted path or a core app from a silently inert setting into a boot failure. The set grows one app per B6 phase.
- **`module_enabled()` is the chokepoint**, ANDing `module_registry.module_available(key)` in, so a
  guard written later inherits the check without knowing it exists. `platform.available_modules()` is
  the read side — used by the bootstrap payload and both staff makerspace serializers, because the
  console turns those keys straight into tabs and a stale key renders a tab whose every request 404s.
  `/control/` and `module_install` keep reading the **raw** field: a superadmin must see what is stored.
- **Admin registration cannot ask the manifest.** `django.contrib.admin` sits above every `apps.*` entry
  in `INSTALLED_APPS`, so autodiscovery imports every `admin.py` *before* the owning app's `ready()` has
  registered anything. An `admin.py` must therefore call `app_is_tombstoned()` (settings) rather than
  `runtime_active()` (manifest); both derive from `tombstoned_app_labels()`, so they cannot disagree.
- **A sidebar entry must be omitted, not permission-hidden.** Unfold calls `str(link)` on every item to
  compute `active` **before** consulting the permission callback, so a `reverse_lazy` to a route the
  tombstoned app no longer registers raises `NoReverseMatch` and 500s the whole console.
  `_item(..., app_label=...)` in `config/unfold_navigation.py` returns `None` and `prune_navigation`
  drops it (and any group left empty). That module reads the env directly because settings imports
  `config/unfold.py`, which imports it.
- **URL includes are spliced in place, never appended** (`config.urls.separable`): resolution is
  order-sensitive. `include()` is evaluated only when the app is active, because a genuinely gutted app
  has no urlconf to import.
- **Every Django service in every compose file and Render blueprint receives `TOMBSTONED_APPS`.** Until
  D3 it lived only in `.env`, which compose never forwards, so a tombstone was silently inert in every
  container. `tests/test_compose_tombstones.py` pins the compose side.
- **The tombstone suite is a separate pytest run** (`tests/tombstone/`), because import-time surfaces
  cannot be re-derived in-process and the all-active suite asserts the opposite for the same objects:
  `TOMBSTONED_APPS=bookings,events,maintenance,notifications,payments,presence,procurement,tenant_migration,warranty
  pytest tests/tombstone` — the conftest demands the **whole nine-app profile** and names the exact
  string it wants, so a single app (this line said `procurement` alone until 2026-08-11) is a hard
  `UsageError`, not a partial run. A whole-tree run skips the directory; an
  explicit run without the profile is a hard `UsageError`, never a green no-op. `TOMBSTONE_PROFILE_APPS`
  in its conftest must stay in step with `SEPARABLE_APPS`.

## Machine scoping — `MANAGE_MACHINES` is per role, and fails CLOSED

Moved here from "Hard Rules", where it had been appended and had grown to ~430 lines.

- **Machine-service authority follows the current assignment first.** Once a job has an assigned
  machine, queue/type scope cannot override that machine's scope. Unassigned jobs use the intake
  machine or type. List and action checks share this rule, and actions re-evaluate authority on the
  locked request. Staff printer job queues also require the Printing module. Manual usage retains
  its own machine authority.
- **Public machine-service admission is shared.** Child modules, published eligible machines or
  an eligible queue, and the selected public request policy are checked at intake and rechecked
  before writing. Public submission and supported staff job-creation actions accept optional
  `idempotency_key` in the body. The same caller, makerspace, operation, key and payload recover
  the existing job. Changed input with the same key conflicts. Use a new key for a new job.
- **Machine-job cancellation.** Accepted jobs can be cancelled with a reason and carry no run
  usage. Running jobs settle actual use, release the unused reservation on the run's original
  pool even if retired, and release the machine when appropriate. Historical payment charges use
  the cancelled-subject release/refund workflow. New charges normally start at completion.
  Where mapped PII participates, take its fence before write locks. Workflow mutations lock the
  makerspace and request before machine and stock rows, preserving the saved run plan for settlement.

- **One editable LOCAL machine capability: `MANAGE_MACHINES`, including printing.** The catalog and
  presets no longer offer `manage_printing`; local role create/update rejects that stored action with
  a `granted_actions` validation error directing the caller to `manage_machines` plus scope. Keep the
  internal implied alias, `ALL_ACTIONS` / `ROLE_GRANTABLE_ACTIONS`, and organization compatibility
  readers: adding the alias to global forbidden actions would revoke unrelated organization authority.
  Module switches remain independent: machine authority never enables the printing feature by itself.
  Role scope applies to everyone holding the role; personal **Users → People → Machine types** links
  supplement a machine-capable role only. Save/reopen before selecting scope for a new role or after
  enabling the capability. The default Inventory Manager is unchanged; combine inventory actions with
  `manage_machines` in a custom role for one inventory/printing staffer.
  - **Migration `machines/0026` converts LOCAL grants only.** Replace `manage_printing` with
    `manage_machines`, preserve other actions and role identity/protection/assignments, and union
    existing type scope with IDs of global or same-makerspace types whose managing action was printing,
    including the actual global built-in printer. Never match a local type by bare `3d_printer` slug.
    Space Managers remain exempt; individual-machine and personal links stay untouched. Corrupt non-list
    action values remain inert. Null-role legacy print memberships receive a collision-safe new bounded
    role with exactly `manage_machines` and eligible printer type links; reuse only a role created by this
    migration invocation, never an edited default. Organization memberships are neither converted nor
    mirrored. Its reverse is a deliberate data no-op: original scope provenance cannot be reconstructed
    safely, and schema rollback must not guess or remove permissions. Exact undo requires a backup. Historical
    audit rows remain untouched; the versioned migration records the upgrade without runtime services
    or invented staff audit events.
  - **Former local printing bypasses are now compatibility readers.** Converted roles no longer store
    the direct alias, so printer queues/materials, procurement, dashboards and inbox eligibility follow
    existing machine scope. Printing-only scoped managers lose the broad inbox; mixed inventory roles
    retain their independent inventory authority. Unassigned legacy printing procurement remains with
    scope-exempt administrators (including Space Managers), never a guessed type. Collection-only and
    organization authority keep their independent boundaries. The historical exceptions below describe
    retained readers, not a permission administrators can grant anew.

- **`MANAGE_MACHINES` is scoped per role, and the scoping fails CLOSED.** `machines/role_scope.py`
  narrows **tier 1** of `access.py` using two link tables (`RoleMachineTypeScope`,
  `RoleMachineScope`, migration `0019`): a role holding `MANAGE_MACHINES` reaches a machine when
  **its type is linked or the machine itself is linked** — a union, not a hierarchy, so "all
  printers plus that one laser" needs no third concept. **No links ⇒ no machines.** Two exemptions,
  both in `role_scope` and neither optional: a role holding `MANAGE_MAKERSPACE` covers everything
  *including types created later* (making a space manager enumerate types to administer their own
  lab is a worse failure than the broad grant this replaces), and a membership with a **null
  `assigned_role`** resolves through the frozen legacy fallback, which is not a role row and has
  nothing to link — scoping it would silently strip a legacy Machine Manager.
  - **Two seeding paths keep it from being a regression.** Migration `0020` links every existing
    `MANAGE_MACHINES` role to every type that existed at that moment — **types, not machines**, so
    coverage keeps extending to hardware bought after the upgrade; freezing each role at that day's
    fleet would make the first new printer unmanageable. And `roles.ensure_default_roles` calls
    `role_scope.grant_builtin_type_scope` on **creation**, because the seeded Machine Manager
    default would otherwise be born inert on every makerspace created after the upgrade — grant
    without links, and a Machines tab that never appears. Space Manager gets no links (it is exempt;
    rows would be dead data misrepresenting the role in the console).
  - **Tier 2 now requires a DIRECTLY granted `managing_action`** (`role_scope.grants_directly`, and
    its query-level twin `makerspaces_granting_directly`). This is the hole that made the whole
    feature nearly worthless: `IMPLIED_ACTIONS[MANAGE_MACHINES]` contains `MANAGE_PRINTING`, and the
    built-in `3d_printer` type's `managing_action` **is** `manage_printing` — so a role scoped to
    lasers alone still satisfied the type-manager check for every 3D printer in the lab, straight
    through tier 1's links. Historically a direct Print Manager grant kept unscoped type authority;
    migration `0026` removes that stored LOCAL bypass and grants eligible type links instead.
    Tier 2 remains for historical/custom managing actions; canonical local printer authority uses
    tier 1's links. `rbac.can` and the internal implication remain unchanged. The object
    check and the list filter **must stay in step** — disagreeing is how a row lists and then 403s
    on click, which is why `capabilities_for_machines`' `_type_mgr` carries the same check.
  - **Tier 3 (per-machine operators) is untouched** — an operator row already names one machine.
  - **A MACHINE-TYPE SLUG IS NOT UNIQUE, and three surfaces assumed it was.** Uniqueness is
    *scoped* (`uniq_global_machinetype_slug` among globals, `uniq_lab_machinetype_slug` per
    makerspace), so a makerspace may legally create a local type carrying a built-in's slug — and
    a global type must be `is_builtin` (`machinetype_builtin_is_global`). Filtering service data
    by slug therefore returned **both** types' rows, so one type's jobs appeared under another and
    a manager could accept or reject from the wrong section. The staff queue and typed manual
    usage now accept **`machine_type_id`**, which takes precedence; the slug parameter stays for
    existing callers, and a malformed id is a **400 via `_query_int`, never a silent fall-through**
    to the printer default. The frontend `isBuiltinPrinterType` mirrors
    `printer_capabilities.is_printer_type` (`makerspace === null && slug === "3d_printer"`) —
    matching the bare slug mounted the printer console for a generic service.
  - **The machine-service REPORT still discriminates on the SLUG, and switching it to the id is a
    crash.** `MakerspaceMachineServiceReportView` branches on `machine_type` to decide whether to
    emit `printer_metrics`; sending an id returns the generic report, and `PrinterServiceConsole`
    dereferences `printer_metrics`, taking the **whole Machines panel** into its error boundary.
    Requests and manual usage use the id; the report keeps the slug. A test that stubs the
    transport cannot catch this — the existing report test answered regardless of query string, so
    the regression test asserts on the **request URL**.
  - **Changing TYPE-WIDE stock needs a TYPE link; a machine link only reads it.** `scoped_pools`
    reaches a pool scoped to a machine type through a link to *any one machine* of that type, which
    is right for reading it and for drawing from it on that machine. Correcting/restocking it or
    flipping its public visibility (`_mutable_pool` in `views_machine_service_printer.py`) also
    requires `consumable_scope.can_manage_type_pools` (which is `access.can_create_machine`) on the
    pool's type — the same rule as pricing and machine creation, because that stock serves every
    machine of the type. **Creating** a type-wide pool needs it too (2026-11): `_scoped_types` reaches a
    type through one linked machine, which used to let a single-machine role add type-wide stock it
    could then not adjust. Machine-specific and makerspace-shared pools keep the `scoped_pools` rule,
    so a single-machine role still creates stock with `machine_id` for its own machine.
  - **The console hides what the pool endpoints refuse (owner decision, 2026-11).** The machine-type
    list carries `can_manage_type_pools` (the batched twin of `can_manage_type_pools`, equal to
    `can_create_machine`), and every staff pool row carries `can_change`
    (`consumable_scope.can_change_pool`, the exact `_mutable_pool` rule). `ConsumablePoolList` shows
    Adjust stock / Visible to requesters only where `can_change` holds, and `MachineTypePage` shows the
    type-wide create form only with `can_manage_type_pools`; without it the form creates
    machine-specific stock for the type's machines the caller can edit, and is absent when there are
    none. `tests/machines/test_type_pool_capability_flag.py` pins each flag to the endpoint outcome.
  - **Per-machine staff run EVERY setting of their machine; type-wide settings stay type-wide.** A
    `RoleMachineScope` link satisfies `covers_machine`, so `is_machine_admin`/`can_manage_machine`
    and every surface built on them (details, status, publicity, usage and error logs, machine-level
    consumable links, operators, documents, image, retire/unretire, maintenance, warranty,
    machine-specific stock, manual usage, and that machine's bucket queue) already accept it — audited
    2026-11, no per-machine surface required a type link. What stays type-scoped: registering a
    machine of the type, type-wide stock, type pricing, the public printer queue setup, and type
    configuration (Space Manager). A pooled-queue job with no machine assigned is type-wide work and
    stays invisible to a single-machine role until it is assigned to its machine. Pinned three ways
    (own machine allowed, another machine of the same type refused, type-wide refused) by
    `tests/machines/test_single_machine_settings_matrix.py`.
  - **The machine team's inventory exception: the count-consumable picker.**
    `MachineConsumableCandidatesView` lists every non-archived quantity-tracked product in the
    makerspace, non-public ones included, **without** `VIEW_INVENTORY` — the default Machine
    Manager holds no inventory action, and requiring one would take linking away from the
    machine's own team. It is bounded instead: it needs `can_manage_machine` on that machine
    (linking needs manage, so operate-only operators get nothing from it), and it serializes only
    `id`, `name` and `available`. Do not widen the serializer or drop back to operate. The debit
    paths (`log_consumption`, `debit_consumptions`) re-check the linked product at use time
    (`services_consumables.count_product_problem`): an archived or no-longer-quantity-tracked
    product is a 400 telling staff to update the link, never an inventory-ledger 500. The consumables
    response reports `available: null` for that count link, so the console offers link repair and lets
    staff clear any amount already drafted against it.

**Staff Machines console has one workspace per type, with equipment and requests views.** `MachinesPanel` owns the
machines/types queries, ONE permission-gated canonical pool query, the status filter, service drafts,
creation and drawer. It routes between type cards (`MachineTypeCards`), equipment/stock
(`MachineTypePage`) and the existing printer or generic service console. Consumable creation is per type.
- **The URL is `/admin/machines/<id>-<slug>` and THE ID IS AUTHORITATIVE.** Machine-type slug
  uniqueness is only *scoped* (`uniq_global_machinetype_slug` / `uniq_lab_machinetype_slug`), so a
  makerspace may legally own a local type carrying a global built-in's slug and both appear in one
  console — three shipped surfaces have already served one type's jobs under another by keying on
  the slug. `parseMachineTypeSegment` reads the leading integer; a malformed segment is "no
  selection" (the index), never a silent fall-through to a default type.
- **Requests use `/admin/machines/<id>-<slug>/queue`**, also under `/m/<space>/admin`.
  `machineTypeRoutes.ts` distinguishes equipment from requests without changing the ID parser.
  The expanded sidebar uses the same server-scoped type cache for one row per type, targeting its
  equipment URL with no separate requests row. That row stays current across both views by type ID;
  the collapsed rail has one Machines row, current for every Machines route. Within the workspace,
  both views share the type name and configured icon as their title and the same description:
  machines, stock and requests when requests are enabled, otherwise machines and stock only.
  The existing Requests and Machines & stock links use the staff primary accent for the active view
  and quiet styling for the inactive view. Requests still require explicit `MANAGE_MACHINES`,
  `machine_service` and global-printer `printing` gates; type visibility alone grants no queue
  authority. Unavailable queue URLs retain a working equipment link and make no queue/pool calls.
- **`StaffWorkspace` canonicalizes the URL to the active tab's path, so the subpath had to be
  threaded through it** (`keptStaffSubPath`) — otherwise the redirect fires on every load and strips
  the segment, and no per-type link can survive its first render. Subpaths are opt-in per tab
  (`TABS_WITH_SUBPATHS`): every other tab still normalises trailing junk away, and relaxing that
  globally would change how existing bookmarks resolve. The rule is extracted from the component
  precisely so a test can hold it — the panel's own tests mount a router at the deep link and stay
  green with it reverted.
- **A single reachable type renders its page INLINE at the index URL; it does NOT redirect.**
  Redirecting would make the index — and with it machine creation, machine-type configuration and
  the delegated recipient picker — permanently unreachable for exactly the scoped
  maintainer those controls exist for. Rendering inline also removes the redirect loop, the
  flash-redirect and the one-versus-many decision during loading.
- **An unknown or unreachable id normalises to the index, and only once BOTH server-scoped sources
  have settled successfully.** Judging on the types query alone contradicts the navigable nested
  fallback; judging while loading bounces every direct link; judging after a failure turns a network
  blip into an apparent permission revocation. A failed unresolved catalog shows a retryable error,
  keeps the requested URL and never stays falsely busy on a loading skeleton.
- **The machines query walks EVERY page** (`?page=N`, never DRF's absolute `next`, which
  `staffRequest` would prefix with the API base into a malformed URL). The cards state a count and a
  status roll-up as fact, so a first-page-only read prints a wrong number rather than an obviously
  truncated list.
- **`useServiceDrafts` lives in the container, not the page.** Only one type is mounted at a time
  now, so a hook inside the page would discard a half-typed service form on every navigation.
  Active queue consoles mount only on Requests; leaving for equipment revokes their pending action
  owners while preserving drafts. With `printing` off, the printer's manual-only console remains on
  Machines & stock under `machine_service`, without mounting request or printer-report reads.
  Returning to Requests refetches the typed request query even inside its stale
  window. Explicit Refresh preserves action/manual drafts and refreshes machines and consumable pools
  for current start eligibility and stock.
  An initial scoped queue load must not mount a temporary orphan action form; only a settled queue
  can render that retained draft. Background refreshes keep the current row and draft available.
- **Service file viewing owns one makerspace/request/session/attachment-membership/route visit.**
  `ServiceRequestDetails` fetches the existing staff file URL only on demand through
  `useAuthActionOwner`; revoked owners cannot publish a ready link or late error/state change.
  A real user-clickable link opens the prepared URL, rather than an automatic popup after awaiting
  the API. Its click still checks current ownership. Source and file links allow HTTP(S) only.
  Signed file URLs live only in the mounted visit, never in persistent storage or a query cache.

Load-bearing console details:
- **Consumables are type-first.** Console creation requires a machine type and sends its id.
  Type pages show type-bound and machine-bound stock via `ConsumablePoolList`; there is no Shared
  section or global creation form. Existing global and machine-specific database scopes remain
  compatible: legacy unbound pools are still usable in job forms and compatible machine drawers,
  without deleting, reassigning or duplicating their balances. Inventory links/local grams ledgers
  are separate workflows, not a way to link filament pools to inventory products.
- **Drawer pooled stock uses the canonical `poolPath`/`poolQueryKey`.** Fetch AND rendering,
  including cached data, require `MANAGE_MACHINES` and `machine_service`; operator-only actors
  do not access this endpoint. Only compatible active pools are shown. Pool controls require the
  explicit `canManage` prop; a read-only list exposes no adjustment or visibility mutations.
- **Public intake chooses a machine TYPE; staff assign the machine later.** The allowlisted,
  paginated catalog requires a servable public space, public inventory, `machines`, `machine_service`,
  and a same-tenant active PUBLIC machine in idle/running/reserved state. The type belongs to the
  space or is global. The built-in printer also requires `printing`, including legacy machine-id
  submissions. Never publish private hardware as a side effect. Catalog GET never writes; only
  type id/name/icon, printer flag, safe file policy and compatible public material choices leave it.
- **A request aimed at ONE machine QUEUES while that machine is busy (owner decision, 2026-11).**
  `service_workflow.submit` on a machine target (the public legacy `machine_id` path and the staff
  create-for-member route) used `_require_available`, so it 409'd unless the machine was idle while a
  pooled type proposal was accepted. It now uses `_require_queueable`, and the default bucket
  `get_or_create_default_bucket`, both on `models_service_requests.machine_accepts_queued_requests`
  (the one rule — the bucket helper had its own idle-only check): idle, running and reserved
  machines accept a PENDING request in that machine's default bucket with `assigned_machine` set, so
  it lists under that machine (`?machine=` filter, machine-scoped staff) and ranks in the bucket's
  queue positions. **Start still requires idle** (`_require_available` in `start`), and a retired,
  maintenance or offline machine still refuses submission with `service_machine_unavailable` — those
  are out of service, not busy. Identity, check-in, throttle, module and audit rules are unchanged.
- **The staff start form follows the request's server-reported `allocation_policy`.** Only an
  explicit `first_idle` permits a blank machine for either printers or other types. Staff selection,
  legacy buckets, unknown/missing policy and drafts whose row left the list require a specific
  machine. This read-only staff field never enters public/token status projections. The backend
  retains its locked allocation and compatibility checks. A newly opened action gets fresh values;
  Start seeds only that request's stored estimate, and repeating the same open action preserves edits.
  Only active idle machines appear as start candidates. A saved selection that is no longer eligible
  blocks submission even for `first_idle`; a blank automatic selection requires a current candidate.
  Completion and manual history keep the full machine list. Missing candidates do not erase drafts.
- **Automatic public queue setup happens only on an authorized real upload/submission POST.**
  Recheck public type eligibility and modules under the makerspace lock; prefer an active same-type
  queue in deterministic name/id order. With no queues, create and audit `Public Requests - type <id>`.
  If only inactive queues exist or another type owns that name, return 409 without activation or
  replacement. Upload returns `queue_id`; files must all be unused and owned by the same requester
  in that tenant and exact queue. Recover the queue from files, reject mixed/missing/foreign files,
  mismatched pins and deactivated queues, and never reroute when active queue ordering changes.
  Validate declarations before setup/storage; staging/finalization failures roll back DB setup and
  request changes. Finalize through the existing policy/ownership/object-validation service.
- **Staff printer setup remains explicit and audited.** `service_public_queue` requires `machines`,
  `machine_service`, `printing`, `MANAGE_MACHINES`, and full scope for the GLOBAL printer type on GET
  and POST. The type-list-only `can_manage_public_queue` mirrors that authority. Its deliberate POST
  may activate/create `Public Requests`; it preserves capacity, allocation and other inactive queues.
  Audit only actual create/activate; repeated POST and every GET have no writes.
- **PII fence precedes makerspace, then queue/machine locks.** All shared-kernel submission targets
  (queue, machine, legacy bucket) and public intake use this order, resolving ownership from stored
  rows and rechecking it under locks; bucket callers lock the machine before the bucket. They acquire the
  mapped-write fence first, including self-hosts. Use `FOR NO KEY UPDATE` for the makerspace throughout:
  module/quota/storage writers still serialize while staff can finish audit FK checks and release
  their queue. `limits.check_quota` and `add_storage` opt into `no_key=True` only at service workflow,
  public printer/typed quota and service-file finalization callsites; other callers keep their default
  stronger lock. Never upgrade this lock while holding a queue. Printer quota is charged once.
- **Public printer stock is compatible and explicitly public.** Only same-tenant, active, in-stock
  gram pools for the printer type or an eligible public machine of that type are selectable. Exclude
  unbound legacy, foreign/private/inactive-machine and incompatible-material pools. Typed printer
  input reuses the printer serializer and validated kernel payload; generic types reject printer
  fields and arbitrary capability payloads. Generic token status exposes the lifecycle/queue allowlist
  and actual `in_progress`, with servability, `machines`, `machine_service` and printer `printing`
  gates; a disabled module gives the same 404 as an unknown token.
- **Machine status and details saves are separate.** Unsaved status disables details save; scalar
  effect dependencies keep unrelated refreshes from discarding drafts. Status uses its dedicated
  operator-accessible endpoint and authoritative response. `MachineSerializer.update` locks a fresh
  machine row (no nullable joined lock) and saves only validated editable columns, so stale details
  cannot overwrite workflow-owned status, publicity or lifecycle fields. These fields keep the
  existing read-only API contract; the machine type stays immutable.
- **Pages derive from TYPES, never from status-filtered machine rows** — a status filter
  matching nothing must still render that type's queue, manual usage and bound pools. But the
  type list is **merged with the nested `machine.machine_type`** as a display-only fallback: the
  two requests are independent, so building the index from the types response alone makes machines
  **vanish** whenever it fails or goes stale. Those fallback types **are navigable** (the machines
  list is server-scoped too, so a machine the server returned implies a reachable type) but grant no
  creation authority, because nested copies carry no `can_create_machine`. The governing rule is
  "navigate from server-scoped responses only, never from inferred action strings".
- **Drafts must reset after a completed ACTION.** Drafts live in `useServiceDrafts` keyed by
  machine-type id;
  clearing only `action` on success left the previous job's machine, pool and grams in the form, so
  confirming a prefilled value could **reserve or reconcile the wrong consumable amount**.
  `clearedActionDraft` resets the values with it.
- **Service transitions must invalidate `machineKeys.list`**, not just service queries: they change
  the assigned machine's status and usage hours, and the integrated row would otherwise stay stale.
  They also cancel and invalidate exact canonical detail keys, including an initial read without
  cached data. Await cancellation and recheck action ownership before launching the fresh detail
  read; launch it before clearing the action draft. Settlement awaits this success processing,
  so draft clearing cannot revoke the action's own refresh, and an old session cannot refresh a
  replacement session's views. Detail network completion does not block settlement.
- **Recorded machine hours have one projection owner: `machines/usage_totals.py`.** Staff/public
  machine lists and details, public machine stats and general operations reports combine independent
  manual ledger hours with completed/collected/failed service actual minutes. Never use estimates or
  apply the failure progress percentage to elapsed time. Exact machine and makerspace identity must
  match. A positive terminal run supersedes its matching linked ledger hours before date filtering,
  so moving between report periods cannot count that run twice. Separate correlated sums avoid join
  multiplication; sum minutes before converting and round the combined per-machine total once.
  Aggregate displays sum those rounded machine totals. Manual ledger row counts retain their meaning;
  no historical rows are rewritten and separate printer/service analytics keep their own contracts.
- **Two service implementations, never three** — `MachineServiceConsole` takes a fixed
  `machineType` prop; the printer console keeps its genuine differences (planned/actual grams,
  reprint, printer reports) and **lost its duplicate roster/create panel**, which meant restoring
  `type_payload.model` to the shared create form and the machine row: that roster was the only
  place a printer model was ever written *or* displayed, and `run_machine_model` reads it.
- Pool load failure renders at **panel level**, because pools feed every type's forms while the
  Shared section may be collapsed; and the empty-machine copy requires a **successful** load, or a
  failed request tells the operator no machines are registered.
  - **FIVE SERVICE SURFACES BYPASSED THE SCOPE ENTIRELY until Phase 5 (2026-08-12).** Each resolved
    a machine (or a service request) by **makerspace alone**, so a laser-scoped maintainer reached
    every printer: typed manual-usage **GET** and **POST** (`views_machine_service_printer`), the
    optional `service_request_id` on that POST (scoped machine, unscoped request — attach a laser
    job's usage to a printer), **pool creation**'s bound `machine_id`, and **staff service-request
    submission** (`views_machine_service`), where an out-of-scope maintainer created a request that
    fired notifications, audit and quota and which they then could not see.
  - **`service_workflow.start()` takes a REQUIRED resolved machine scope, and the scope constrains
    the CANDIDATE QUERYSET, not the winner.** `FIRST_IDLE` picks the first idle machine before any
    scope consideration, so checking the chosen machine afterwards **rejects an authorized start**
    whenever an unauthorized machine sorts earlier — the failure is a wrong outcome, not a 403,
    which is why the regression test asserts on `assigned_machine_id` rather than status. The
    argument is **required** so a future call site cannot silently revert to unscoped behaviour; the
    view resolves the actor's scope and passes it, keeping general RBAC out of the workflow kernel,
    and trusted kernel tests pass `role_scope.EXEMPT` explicitly.
  - **The machine-type list is scoped, and VISIBILITY IS NOT CREATION AUTHORITY.** It previously
    returned every global and tenant type once the actor could see any machine, so per-type sections
    would render headings a role cannot reach. "Reachable" is the union of linked types (**including
    types with zero machines**), types of individually linked machines, types reached through direct
    type-manager authority, and explicit operator machines; a **shared machine-less pool does NOT
    make a type reachable**. `can_create_machine` needs a **type** link — a per-machine link exposes
    the type without authorizing another machine of that kind — and the console must filter its
    creation selector by it, or it offers an action that can only 403. The field lives on a
    **dedicated** `serializers_machine_types.MachineTypeAccessSerializer`, never on the shared
    `MachineTypeSerializer`, which is nested inside machine responses and reused by create/update
    where the actor context is absent; for the same reason the frontend `MachineType.can_create_machine`
    is **optional** — nested copies genuinely lack it, and absent correctly reads as no authority.
  - **The makerspace-level surfaces AND it in too** (Phase 3), or the narrowing would have been
    cosmetic: the queue, the detail view, service files, consumable pools, machine payments,
    publicity and the machine-service report were each gated on `MANAGE_MACHINES` alone, so a
    laser-scoped role still read every printer job, its costs, its uploaded CAD and its requester's
    contact details. `role_scope.scoped_related_q` is the shared helper; **callers name the lookup
    paths explicitly** because the route from a row to a machine is genuinely per-model and often
    plural — a service request reaches one through `assigned_machine` (null until allocated),
    through its bucket, and through its queue's machine **type**. Naming them at the call site is
    what makes a missed path reviewable. Reports take a resolved scope
    (`build_machine_service_report(..., machine_scope=)`); `None` means "no actor to scope by" (the
    report registry, the superadmin aggregate) and matches everything, and an EXEMPT actor resolves
    to an empty `Q()` so their report is the query it always was.
    - **A collect-only role is added back untouched.** Machine scoping narrows the
      `MANAGE_MACHINES`-derived scope only; `COLLECT_SERVICE_REQUEST` is a different action and
      front-desk handover has nothing to do with which machines a team runs.
    - **Consumable pools with no machine stay visible to everyone** holding `MANAGE_MACHINES` in the
      space — shared stock belongs to no team, and hiding it would make shared filament unmanageable
      by everyone rather than by the wrong people.
    - **Deliberately NOT narrowed:** `views_notification_recipients` (`MANAGE_MACHINES` there
      selects who *receives* maintenance alerts — makerspace configuration, not machine data) and
      `reconciliation.list_payments` (already gated on `MANAGE_MAKERSPACE`, which is exempt anyway).
      The reconciliation **bulk** path is narrowed, via `_require_subject_authority`.
  - **The console owns the links** (Phase 4): `PUT/GET /admin/makerspaces/<id>/roles/<role_id>/machine-scope`
    (`RoleMachineScopeView` → `machines/role_scope_services.py`), rendered by
    `RoleMachineScopeEditor.tsx` inside the role editor. Console parity is not optional here —
    scoping fails closed, so without this surface a Space Manager could create a machine-managing
    role and have **no way to make it manage anything** short of `/control/` (unreachable for staff)
    or the shell. The service lives in `apps.machines`, not `makerspaces.role_services`, so it
    disappears with a `machines` tombstone instead of lingering as a management surface for an app
    with nothing to manage. It takes the **makerspace lock before the role lock**, matching
    `role_services` exactly — a concurrent role edit and scope edit take both, and a different order
    between them deadlocks. Saves **replace** rather than merge (a merge makes unticking impossible),
    an unknown/foreign id is a **400 rather than a silent drop** (a save that quietly discards half
    the selection leaves the administrator believing a team has access it does not), and a change
    audits `role.machine_scope_changed` — `role.updated` covers the action list and would not show it.
    The payload carries `scoping_applies:false` for an exempt or non-machine role so the editor
    renders inert rather than offering ticks `role_scope` will ignore. A role being **created** has no
    id to link to, so the editor appears on reopen and says so.
  - **Personal type links** (`MembershipMachineTypeScope`, migration `0025`) let one member reach
    extra types without a role per person. `role_scope_resolution` unions them into the role's
    type set **only in the role-scoped branch** (`_role_links` + `_personal_types`, shared by
    `manage_scopes_for` and `manage_scopes_for_memberships` so the two cannot drift): EXEMPT and
    NOTHING are decided by the role first, so a personal link can neither narrow a space manager
    nor revive a tenant-mismatched role. They **never grant** `MANAGE_MACHINES` — `rbac.can` is
    untouched, and a member whose role lacks the action gains nothing. Edited at
    `PUT/GET /admin/makerspaces/<id>/memberships/<membership_id>/machine-scope`
    (`member_scope_services.py`, rendered by `MemberMachineScopeModal.tsx` from the Users table),
    with the same rules as the role editor: `MANAGE_MAKERSPACE` revalidated under the makerspace
    lock, replace-not-merge, unknown id is a 400, audited as `membership.machine_scope_changed`.
    Like role scopes they are **dropped** on tenant migration and never travel.
  - `can_create_machine` needs a **type** link specifically: a machine link granted one machine, not
    the right to add more of its kind. `can_see_machines` requires a link too, since a tab that
    renders an empty list and 403s on every action is worse than no tab. Resolution always ANDs the
    makerspace, so a link written across tenants is **inert, not a leak**.
- **`COLLECT_SERVICE_REQUEST` splits job handover out of `MANAGE_MACHINES`.** Collecting a finished machine job is a front-desk act; `MANAGE_MACHINES` is the whole machine lifecycle, so requiring it to hand someone their print forced a front-desk role to also be able to retire a printer. `IMPLIED_ACTIONS[MANAGE_MACHINES]` now includes it, which is why the split needed **no migration and caused no regression** — every Space Manager and Machine Manager already holds `MANAGE_MACHINES`. `_manageable_request(actor, pk, action)` in `views_machine_service` takes the required action per operation: **only** collect passes the narrow one; accept/reject/start/complete/fail/reprint/create keep `MANAGE_MACHINES`. A collect-only actor's queryset is narrowed to `COMPLETED` rows (`_collect_only`), so the queue, drafts and in-progress work stay invisible — the list and detail reads are allowed on the narrow action precisely so the narrowed view has something to show. The action was deliberately **not** granted to anyone by migration: widening real permissions on deployments that never asked is not a migration's job.
- **Collection is CUMULATIVE with machine scope, and the two partitions must stay separate
  (phase 6a).** A role holding scoped `MANAGE_MACHINES` **and** a **directly** granted
  `COLLECT_SERVICE_REQUEST` previously got neither the union nor front-desk breadth, because the
  code recognised only makerspaces that were collect-*only*. The contract is now
  `machine-scoped rows (all statuses) UNION makerspace-wide COMPLETED rows where collect is
  granted DIRECTLY`, split across **two** querysets in `views_machine_service_common.py`:
  `_read_or_collect_queryset` (list, detail, collect) and `_manage_queryset` (every lifecycle
  mutation, plus service files). Adding the union to one shared queryset would have let an
  out-of-scope completed job reach `reprint` and any future completed-state action. An
  **implied** collect grant must never activate the second arm.
  - **`role_grants_directly` exists because `grants_directly` short-circuits on superadmin.**
    That short-circuit is right for tier-2 type authority (it does not come from a role row) and
    wrong for "did this role grant this?". A global superadmin who *also* holds an explicit
    machine-scoped membership in a **hard-hidden** space is reduced to that role's authority by
    design, and `superadmin_hidden_block_applies` resolves through `actions_for_membership`,
    which **expands implied actions** — so `MANAGE_MACHINES` implying collect made the union fire
    for a role that never stored it. The role-only variant reads `granted_actions` directly.
  - **Organization collection has its own direct-grant predicate and no machine arm.**
    `organization_grants_directly` uses the filtered organization vocabulary and the centralized
    hidden/servable organization-membership query, and is ORed only into the makerspace-wide
    `COMPLETED` collection partition. It never participates in `grants_directly`, type-manager
    authority, `_manage_queryset`, or service-file access. Thus a direct organization
    `collect_service_request` grant can list/detail/collect finished jobs, while pending and
    in-progress jobs and every lifecycle/file operation stay unavailable; organization
    `manage_printing` likewise grants no machine or machine-type manager authority.
  - **`_machine_partition_q` resolves exemption with `role_scope.manage_scope_for`, NOT with
    `makerspaces_for_action(...) is rbac.ALL`.** Those disagree for exactly that same hidden-space
    superadmin, who still answers `ALL` at the action level — so the `ALL` shortcut (inherited from
    the pre-6a `_narrow_to_machine_scope`) handed them every row and their machine links did
    nothing. `manage_scopes_for` already answers correctly for both shapes: EXEMPT when a
    superadmin has no membership there, the role's links when they do.
  - **AN EMPTY `Q()` IS THE IDENTITY FOR `filter` AND AN ANNIHILATOR FOR `|`.** Django's
    `Q._combine` short-circuits a falsy operand, so `Q() | Q(status=COMPLETED)` returns
    `Q(status=COMPLETED)` — not "everything OR completed". Representing "unrestricted" as `Q()`
    therefore **inverted** the union for unrestricted actors, narrowing them to COMPLETED rows and
    hiding the whole live queue (a superadmin's detail view 404'd on every pending job).
    Unrestricted is now `None` and callers branch on it. `scope_q_for` may still return `Q()`
    because every one of its callers only ever passes it to `.filter()`.
- **The dashboard narrows machine counters and OMITS non-machine ones — two INDEPENDENT
  decisions (phase 6a).** `build_dashboard` takes `machine_scope` (narrows machine-derived
  counters) and `machine_only` (whether the non-machine counters appear at all). Conflating them
  was wrong, because roles here are **editable and action-based**: a custom role can hold
  `VIEW_INVENTORY` *and* a scoped `MANAGE_MACHINES`, and treating "has a machine scope" as "is a
  maintainer" silently removed hardware and stock counts that role is independently authorized
  for. Machine scoping must narrow machine data without revoking another granted action.
  - **The response carries a server-derived `scope_mode: "machine" | "full"`.** `DashboardPanel`
    renders an absent field as `0`, so omission alone silently reads as "nothing to do". The
    frontend must **not** infer exemption from effective actions — that cannot express a
    null-`assigned_role` legacy membership, which is exempt.
  - **Printing is identified by the GLOBAL built-in printer type ID, never the slug.** Slug
    uniqueness is scoped (`uniq_global_machinetype_slug` / `uniq_lab_machinetype_slug`), so a
    makerspace may legally own a local type slugged `3d_printer`; filtering by slug counts its
    jobs as prints. Mirrors `printer_capabilities.is_printer_type`.
  - **`prints_awaiting_collection` follows COLLECTION authority, not machine scope**, or the tile
    disagrees with the Handover queue it links to — a job actionable there and invisible here. It
    is built as a **separate queryset** rather than by OR-ing the scope clause, precisely because
    of the empty-`Q` collapse above.
  - **Asset warranties are inventory data.** A machine-only maintainer sees only their own
    machines' warranty rows; a mixed role also keeps asset rows, which machine scoping has nothing
    to say about. Maintenance schedules are always scoped, since a schedule names a machine and
    there is no non-machine remainder.
  - **Organization-only authority deliberately does not open this dashboard or the notification
    inbox.** Both remain rooted in local membership visibility: their mixed, makerspace-wide
    projections have narrower parity than the action-specific surfaces converted for organization
    reach. This exclusion is intentional, not a missed `scope_by_visibility_or_action` conversion.
- **The hardware `requests` tab is hidden when `canSeeHardware` is false.** It previously also
  passed for `canSeePrinting`, so a machine-only role got a tab whose panel renders no hardware
  rows at all — only a pointer to Machines. Hardware API authorization is **untouched**; a
  deep-linked or stored route normalises to the actor's first allowed tab rather than rendering a
  dead-tab denial.
- **A NARROWED RECIPIENT RULE MUST NOT SUPPRESS THE DEFAULT FOR SUBJECTS IT DOES NOT COVER
  (phase 6c2).** This was a live bug, not a consequence of the delegation feature.
  `staff_emails_for_feature` and `staff_user_ids_for_feature` asked
  `has_selection(makerspace, feature, event)`, which **ignored `scope`** — so once any row existed
  for a (feature, event) the selection became authoritative, and if every row was scoped to the
  lasers while the alert was about a printer, `selected_*` matched nothing and **the printer
  warning reached nobody**. `has_selection` now takes `scope` and is True only when at least one
  row **covers** the subject (`recipient_scope_matching.rule_covers`), so an uncovered subject falls
  through to the action-based default. That restores the module's governing rule: everything here
  fails **OPEN** — over-notifying is recoverable, a missed maintenance warning is not.
- **PRECEDENCE APPLIES ONLY AMONG ROWS THAT COVER THE SUBJECT (phase 6c2).**
  `_selected_memberships` chose one responsible row per membership — members-wide first, then
  role, then user — and tested `rule_covers` **after**. So a members row scoped to the printers
  was picked for a laser alert, failed coverage, and skipped the membership, meaning the
  laser-scoped role row that *did* cover it was never consulted and **the alert reached nobody**.
  That is the same suppression `has_selection` was fixed for, one level further down, and 6c2 makes
  the pairing ordinary: a delegated laser rule sits beside a preserved space-wide members rule by
  design. Rows are filtered by coverage **before** precedence is applied.
- **THE ACTION-BASED FALLBACK IS SCOPED TOO, BUT NO LINKS MEANS UNCONFIGURED, NOT "REACHES
  NOTHING" (phase 6c2).** Once `has_selection` learned to fall through per subject, the fallback
  became reachable for an alert naming a machine — and it predates machine scoping, so it would
  mail every `MANAGE_MACHINES` holder the printer's maintenance detail, including a laser-only
  maintainer who cannot open that machine in the console. `recipients.reach_filter_for` narrows it.
  **The asymmetry with access is deliberate and must not be "fixed":** for access, a
  machine-managing role with no links reaches nothing (fail closed); here the same state means the
  role was never configured, and treating it as "reaches no machine" would mute a space's
  maintenance mail the instant an alert named a machine. The filter therefore removes a membership
  only when its role holds links that genuinely exclude the subject. Exempt actors always admit,
  so a machine nobody is scoped to still reaches whoever administers the space, and alerts naming
  no machine admit everyone — leaving every non-machine feature untouched.
- **Delegated recipient rules: a maintainer edits their own partition and nothing else
  (phase 6c2).** Behind the `notifications.delegated_recipients` feature (SM-writable,
  **default OFF**, and OFF means *invisible* — today's 403, not a greyed editor). Authority is
  `feature_enabled(...) AND role_scope.is_machine_only(...)`, and **maintenance only**;
  `MANAGE_MAKERSPACE` keeps full authority over every feature.
  - **`PUT` deletes by an explicit id list, and for a delegated actor that list is only the rows
    ENTIRELY within their reach.** A full replace would have destroyed space-wide and other-team
    rows the actor cannot even see. `row_fully_reachable` returns **False for a row with no scope
    links** — that is what preserves a space-wide policy — and False for any category link, since
    `manage_scope_for` grants no category reach (fail closed).
  - **A rule with no scope links means "everything", so a delegated actor may never write one**, or
    a narrow grant authors space-wide policy. A multi-type rule needs **full** coverage to edit, or
    one team silently narrows another's.
  - **Identities are validated, not merely offered.** The picker shows a delegated actor their own
    role and the teammates holding it; the API refuses anything else. Accepting identities the
    editor never presents is the inverse of a list that 403s on click — it would let a narrow grant
    point alerts at an arbitrary colleague or a role it does not hold.
  - **Hidden policies surface as an identity-free marker** (`{feature, event, count}`) — never full
    rows (which expose recipient identities and role configuration to a narrow grant) and never
    silence (which makes the operator reason wrongly about fallback).
  - **Chat destinations and `receives_notifications` stay Space-Manager-only** and were deliberately
    not widened.
  - **A `requester`/`members` row is SHARED, and is merged rather than replaced.**
    `uniq_notification_recipient_special` is `(makerspace, feature, event, kind)`, so exactly one
    such row can exist per event — two teams wanting "notify the requester for MY machines" are
    describing one row, and delete-then-insert cannot express that (the second team's insert tripped
    the constraint and surfaced as a misleading "a Space Manager-managed policy already uses one of
    these recipients"). `recipient_rule_merge` therefore strips only the links inside the delegate's
    reach and adds their submission back. Refusing the two kinds outright was tried and reverted: it
    removes a capability the design intends, and a pre-existing test asserts a delegate CAN write a
    scoped `requester` rule.
    - **`_manageable_identity` returns True for these two kinds**, reversing the original rule.
      They name no identity at all, so scope is the only question — and refusing them meant a
      delegate could not round-trip their own save. **The accepted consequence is that SCOPE IS
      OWNERSHIP here: `created_by` is never consulted, so a delegate may delete a Space Manager's
      special row lying entirely inside their reach.** That is already the contract for a `role`
      row naming their own role, and the schema carries no per-link contributor provenance to
      express anything finer. Pinned by a test rather than left implicit.
    - **A partially-overlapping row is PROJECTED, not hidden.** `payload` would otherwise omit it
      and the delegate's successful save would read back as absent — the same "looks dropped"
      defect the merge exists to remove. `project_special_row` emits their own links only, with
      **`id: None`** (PUT is not id-addressed, nothing reads it, and the real key would disclose a
      row they do not own), and the row is *still* counted in `managed_policy_markers`. The
      projection and the merge **share `owned_links`**, or an untouched form silently changes
      policy on save.
    - **A link-less row is refused with a 400, never narrowed or silently no-oped.** No links means
      EVERYTHING, so adding the delegate's links would shrink somebody else's space-wide policy.
      Omitting the kind leaves it untouched.
    - **Delete-on-last-link is UNREACHABLE by construction** (a preserved row always keeps an
      out-of-reach, cross-tenant or category link) and is kept only as a fail-safe, because a
      linkless leftover would silently promote a narrow rule to space-wide. It counts remaining
      links **through the link models, never `row.machine_type_scopes.count()`** — the service hands
      these rows over `prefetch_related`, and a populated related manager answers `.count()` from
      that stale cache, reporting one link for a row that has none. Driven by a direct unit test,
      since no API path reaches it.
    - The marker copy names **no author**: with a shared row the hidden remainder may be another
      maintainer's links, so "a Space Manager-managed policy" would often be false.
  - **`revalidate` refreshes the identity gate as well as the reach**, and the success response
    serializes with `keep.reach` — both were resolved before the makerspace lock, so a concurrent
    role reassignment or scope narrowing left the write and the reply using authority the actor no
    longer held.
- **`role_scope.is_machine_only` is the ONE answer to "is this actor a per-type maintainer and
  nothing else" (phase 6c1).** Shared by the dashboard's non-machine counters and the in-app
  notification inbox, because two copies would drift and the failure is silent — a surface that
  keeps appearing for the very role it was meant to hide from. Three conditions: holds
  `MANAGE_MACHINES`; resolves to a **non-EXEMPT** scope (so space managers, membership-less
  superadmins and null-`assigned_role` legacy Machine Managers are excluded); and holds neither
  `VIEW_INVENTORY` nor `MANAGE_MAKERSPACE`. `MANAGE_PRINTING` deliberately does not count —
  `MANAGE_MACHINES` implies it, so asking `rbac.can` would make the answer always False and the
  whole predicate inert. The historical compatibility reader exempts a role that **stores**
  `manage_printing` (converted away for local roles by `0026`), read through
  `role_grants_directly` — same distinction, and the same reason, as
  `procurement.access.machine_type_scope`. The batched copy in `accounts/serializers.py` must read
  the stored grant too: its `actions` set is the *expanded* one, where the implication is always
  present.
  - **`AuthMembershipSerializer` in `accounts/views.py` is the documented contract for this
    payload, and it is easy to forget.** `user_payload` emits the dict; the inline serializer is
    what reaches `openapi-schema.json` and `api.ts`. Adding a key to the dict alone leaves a
    generated client unable to discover it — and a schema-sync check still passes, because nothing
    told spectacular the field exists. `can_configure_machine_types` had been undocumented that way
    since it shipped. **Two exact-payload tests pin this dict** (`tests/accounts/test_auth_payload_l4.py`
    and `tests/test_auth_profile_scope.py`); both must be updated, and they exist to catch exactly
    this drift.
  - **The inbox is withheld, not scoped.** A `Notification` carries no machine provenance and its
    `read_at` is makerspace-wide, so one team's acknowledgement silences the row for everyone.
    Accepted cost: a scoped maintainer gets no in-app alerts and relies on email/chat, where
    per-event recipient rules already narrow by machine. Adding provenance plus a per-recipient
    read state is the alternative and is its own phase. All four endpoints share
    `_makerspace_for_manager`, so the denial is one check rather than four.
  - **The console reads `is_machine_only` off the membership** (`/auth/me` + `/auth/login`, beside
    `can_configure_machine_types`) and passes it into `getStaffAccess`; it must not be re-derived
    from effective actions, for the same reason as `scope_mode` and `machine_type_required`. It is
    resolved with the **batch** `manage_scopes_for_memberships` — the per-actor call would put an
    N+1 behind both endpoints, which is the query budget that payload is written to protect. The
    tab is **omitted**, not permission-hidden, and the unread badge lives inside that link so it
    stops polling with it. The flag defaults permissive so a caller that has not loaded it yet does
    not flicker the tab away.
  - **`can_see_machines` rides the same payload** and gates the Machines tab the same way. It is
    `machines.access_payload.machines_visible`, the batched twin of `access.can_see_machines`
    (role scope EXEMPT or non-empty, a directly stored type `managing_action`, or a live operator
    row), so the two must change together; `tests/machines/test_can_see_machines_payload.py`
    pins the parity. It only narrows (`canSeePrinting && canSeeMachines`) and defaults `true` when
    absent; organization-only entries are always `false`.
- **`ToBuyItem.machine_type` narrows procurement, and `NULL` means LEGACY — never "shared"
  (phase 6b).** `MANAGE_MACHINES` implies `MANAGE_PRINTING`, and `procurement/access.py` keys the
  PRINTING stream off that action, so a laser-scoped role read **every** printing To Buy row in the
  space: `vendor_name`, `actual_unit_cost`, `purchaser`, `link` and every attached receipt.
  - **A NULL row is visible only to scope-exempt actors**, under an explicit "Unassigned" heading.
    Reading NULL as "shared" would have exposed every pre-migration row to every maintainer — the
    exact leak the phase exists to close. Migration `procurement/0007` therefore infers a type
    **only from durable provenance**, in order: `resulting_machine`, then a **machine-bound**
    `source_pool`, then a machine-bound `resulting_pool`. Everything else stays NULL. Never guess
    from `name`, `kind` or the creator's role: a wrong stamp hides a row from the Space Manager who
    created it, which is worse than leaving it unassigned.
  - **`access.machine_type_scope` returns `None` for "not narrowed" and an EMPTY SET for "narrowed
    and reaches nothing".** Callers must test `is None`; conflating them makes a role with no links
    fail *open*. Three exits, in this order: no `MANAGE_MACHINES`; scope-EXEMPT; or the role
    **stores** `MANAGE_PRINTING`. That last exit is retained compatibility code: historically a
    direct grant deliberately owned the broad stream. Migration `0026` now removes the stored LOCAL
    bypass, so converted roles follow selected types, including mixed inventory/printing roles
    (their independent hardware stream survives). EXEMPT is checked first, or a legacy null-role membership's frozen
    action set would answer that question instead. Read with `role_grants_directly`.
  - **Use the linked TYPE ids only, never types derived from per-machine links.** A machine link
    granted one machine, not authority to procure for its whole kind; a role holding only machine
    links reaches no To Buy rows at all.
  - **`kind` stays server-derived and orthogonal**, and the narrowing applies to PRINTING rows only
    — hardware rows survive for a role that independently holds `EDIT_INVENTORY`.
  - **Scoping the list is not enough; `procurement/access.py` is stream-based, so the object
    endpoints were the real hole.** One `scope_items` helper feeds list, detail get/patch/delete,
    export, both move endpoints and `resolve_item` — and `resolve_receipt` delegates to
    `resolve_item`, so the receipt-pk paths (url, delete) are scoped transitively rather than by a
    second copy of the rule.
  - **`machine_type_required` is SERVER-derived** (`access.machine_type_is_required`, the same
    predicate `validate_machine_type` enforces) and shipped on the options endpoint. The console
    originally inferred it from effective actions plus `role_id !== null`, which is the mistake
    `scope_mode` exists to prevent: a null-`assigned_role` legacy membership is exempt and cannot be
    expressed client-side, and "holds `manage_machines`" is a different question from "is narrowed"
    (a `MANAGE_MAKERSPACE` role holds it and is exempt). It defaults to `false` while the query is
    in flight, so the form never demands a value before the options that satisfy it exist.
  - **`select_for_update()` cannot be combined with `select_related()` on a NULLABLE FK.** Postgres
    rejects it outright — *"FOR UPDATE cannot be applied to the nullable side of an outer join"* —
    so `move_to_printing` must not select-related `machine_type`; it lazy-loads in one extra query,
    free next to the writes that transaction already performs. `makerspace` is non-nullable, so its
    INNER JOIN is fine to lock against.
  - **The type cannot be retagged away from durable provenance.** Because `scope_items` treats the
    column as an authorization label, relabelling a row that came from a real machine (or clearing
    it to the exempt-only NULL bucket) hides it from the team owning that machine and shows it to
    another, while contradicting the asset it names. Only a scope-exempt actor can reach that PATCH,
    so this is an **integrity** rule, not an escalation one. `validate_machine_type_provenance`
    refuses a mismatch; re-asserting what provenance already implies is a no-op and rows with no
    provenance stay freely taggable, so nothing is trapped — a mislabelled row is fixed by
    correcting the provenance, not the label.
  - **A BARREL SPLIT MUST NOT MAKE SUBMODULES IMPORT EACH OTHER.** Extracting the export view into
    `views_items_export.py` while leaving the shared constants in `views_items.py` created a real
    cycle — `views_items_export` imported `views_items`, which imported `ToBuyExportView` back at
    the **bottom of the file** — so importing the export module *first* raised
    `ImportError: cannot import name ... from partially initialized module`. It stayed hidden
    because the urlconf always imported `views_items` first. Shared constants and query helpers
    live in a neutral `views_common.py`; submodules depend on it and never on each other, and
    `views.py` is the only thing that names the public surface. Verified by importing **each**
    submodule first in its own process, which is the check that fails when this regresses.
  - **A migration test must pin every app whose historical model it instantiates.**
    `MigrationExecutor.project_state(targets)` replays only the named targets and their
    dependencies, so `makerspaces` left unpinned yields a historical `Makerspace` behind the real
    table; Django applies field defaults in Python rather than DDL, so the INSERT omits newer
    columns and Postgres rejects the NOT NULL. Rewind the full graph forward in `finally`.

## Events program invariants (four phases, `f16896f`..`dab0354`)

- **Registering for an event does NOT require a `PresenceSession`; check-in does.**
  `require_active_member` (identity + membership + waiver) was split out of
  `require_active_member_presence`, and **only** `PublicEventRegistrationView` switched wholesale. The
  hardware and facility invocations — self-checkout ×3, direct handout, public booking, and the two
  machine-service surfaces — still require a session, because "is this member here right now" is the
  whole question. Request submission also keeps that guard while `membership` is enabled; with
  `membership` off it uses the separate identity-only guard because a request is only a proposal and
  staff acceptance is the control. There is no waiver check on that branch because waiver acceptance
  can only be recorded on a membership row. Signing up for an event is planning to attend; presence is
  proven later by the staff-scanned QR, which is stronger evidence than a self-declared session.
- **`events.member_history.registrations_for_space` is the ONE answer to "which registrations does
  this member hold in this space"**, shared by the profile counts, the profile's recent-attended list,
  member activity and the QR lookup. It filters on **durable provenance**
  (`EventRegistration.registered_via_makerspace`, `SET_NULL`), **not** current collaboration: accepted
  collaboration authorizes *discovery and creation*, provenance records *where participation
  happened*, so an administrator editing a collaborator list cannot retroactively delete a member's
  history or break a QR someone already holds. A **NULL provenance falls back to the host**, so the
  read fails OPEN to pre-provenance behaviour and the backfill is tidiness rather than load-bearing.
  History still stops at the **host's** archival or withdrawn `events` module.
- **Presentation and PAYMENT are gated differently, and conflating them loses money.**
  `payments.member_scope.member_payment_queryset` widens the three member payment surfaces (history,
  web checkout, native intent) to an `EVENT_REGISTRATION` charge raised by another host when the
  member's own registration names this space as provenance — otherwise a visitor's charge exists and
  is undiscoverable, since the host 403s them and their own space filters it out. It is gated by
  **neither** the host's module **nor** archival: a module toggle must never hide a receipt or block a
  pending charge, and the separability contract keeps historical payment subjects usable when
  tombstoned.
- **PAYMENT ROUTING LIVES ON `Payment.via_makerspace`, NOT ON THE REGISTRATION'S PROVENANCE.**
  One column cannot serve both: `module_purge_collectors.events_delete` must clear
  `registered_via_makerspace` (destroying activity history is what a purge is *for*), and keying
  payment visibility on that same column meant a collaborator's purge made a host-raised charge
  invisible in the member's area while the host still 403s them — a receipt gone and a **pending
  charge unpayable**. The routing therefore sits on the money record, which no purge touches:
  stamped at creation by `service_payments._get_or_create` as
  `registered_via_makerspace or event.makerspace`, read directly by `member_scope`'s second arm, and
  **never cleared by any collector**. The `subject_type=EVENT_REGISTRATION` clause stays on that arm
  so it can never widen to "every payment this user has anywhere". Two traps this hit: the backfill
  (`payments/0011`) stamps **only where the registration's member matches the payment's member** —
  `Payment.clean()` does not validate that, and the old subquery did, so stamping blindly would newly
  expose one member's charge through another space; and a payment whose registration was already
  deleted by an earlier purge is **unrecoverable and reported**, not silently skipped. The immutability
  trigger permits the backfill because it raises only when `status` or `amount` change.
- **A DELAYED charge needs routing preserved BEFORE the purge, which `Payment` cannot do.** A
  waitlisted registration has no `Payment` at all — one is raised only when `_promote()` lifts it to
  REGISTERED — so if the collaborator purges `events` in between, provenance is already NULL and the
  charge falls back to the **host**, where the visiting member holds no membership: refused there,
  filtered out at home, payable from neither. `EventRegistration.payment_via_makerspace` is the second
  durable copy, written beside `registered_via_makerspace` at registration and **deliberately not
  cleared** by `events_delete`; `_get_or_create` reads it first. Keeping it resurrects nothing —
  member history, the maker profile and the QR lookup all read `registered_via_makerspace`, never
  this column. **Both columns are scoped to the COLLABORATOR's purge, not the host's** — and what
  the HOST's purge does has since CHANGED, so the text that stood here is corrected rather than
  preserved. It read that a host purging `events` destroyed every host-owned event charge
  (visitors' included) through the plan's `payment_subjects=("event_registration",)`, deleting
  payments before their subject so none survived as a dangling generic reference, and it recorded
  that as an **open question**. That question is now **settled the other way, and the mechanism it
  described no longer exists**: `ModulePurgePlan` has no `payment_subjects` field at all (removed
  2026-08-11 — see "NO MODULE PURGE DELETES A `Payment`" under the per-module purge invariant),
  `module_purge_plans.py` carries a comment saying so deliberately, and
  `tests/payments/test_payment_survives_module_purge.py` asserts
  `not hasattr(ModulePurgePlan, "payment_subjects")` for every plan. **A host purge therefore leaves
  a visiting member's receipt readable and their pending charge payable.** The dangling generic
  subject the old design refused to accept is exactly what `Payment.subject_label`'s creation-time
  snapshot and the relaxed `Payment.clean()` were built to tolerate. This contradiction survived in
  this file because the two programs were written weeks apart and neither re-read the other —
  **verify against `module_purge_plans.py` before relying on any account of purge-versus-payment.**
- **`create_for_registered_registration` SWALLOWS EVERY EXCEPTION**, so a signature mismatch against
  `payments.services.create_payment` does not raise — it silently stops creating charges while
  registration still returns 201. Any test covering event charging must drive the real path; one that
  fabricates a `Payment` row proves nothing about the wiring. `create_payment`'s `via_makerspace`
  keyword defaults to `None`, so bookings/membership/machine-service call sites are unaffected (their
  charges are owned by the member's own space, which arm 1 already covers).
- **The collaborative registration route shares the CREATE budget and splits the RETRY budget.**
  `_collaborative_events()` deliberately includes the member's own space's events, so the same event
  is reachable through both `MemberCollaborativeEventRegistrationView` and
  `PublicEventRegistrationView`; throttling only one is a bypass. Both therefore use
  `ClientTierRateThrottle` + scope `event_register` — **not** `MemberPrincipalRateThrottle`, whose
  `member:<pk>` ident is a *different* DRF cache key and would hand out the limit twice, closing half
  the bypass. But DRF checks throttles in `initial()`, before `post()`, so a blanket throttle 429s the
  `DuplicateRegistration` retry that is a member's **only** way to repair a registration holding no
  waiver acceptance — and since the bucket is shared, the public route could exhaust it and strand
  them at the door. `check_throttles` therefore reassigns `self.throttle_scope` to
  `event_registration_retry` when a registration already exists (`self.kwargs` is set by `dispatch()`
  before `initial()`). Retries stay bounded; they are never blocked by the create budget.
- **`checkin_token` is surfaced only while the registration is REGISTERED AND the event is still
  checkable.** `services.cancel()` changes only `Event.status` and leaves registrations REGISTERED, so
  gating on the registration alone hands out an admission code nothing can ever confirm. The QR route
  and `member_activity_service` must agree, or a token is advertised whose route refuses it.
- **Resolve answers unknown, malformed and wrong-event tokens identically.** Distinguishing them makes
  it an oracle for "this code is real but belongs elsewhere". **UUID4 entropy** is what makes
  enumeration infeasible; authorization + event scoping + the uniform 404 stop a stolen token crossing
  tenants; the staff-keyed throttle only bounds abuse. Resolve is **read-only** and confirm reuses the
  existing pk-authorized `mark-attended`, so a scanned token never mutates anything.
- **A `MODEL_LOOKUPS` entry looks its object up by `pk` unless it names its kwarg** — the optional
  third element (`('inventory.InventoryProduct', 'makerspace_id', 'product_pk')`). A kwarg the route
  does not have marks every request invalid, so the route is **denied on every tenant custom domain
  despite being registered** (presence-current and verify-domain were, until D3 moved them to
  `MAKERSPACE_KWARG_ROUTES`). `tests/makerspaces/test_origin_scope_d3.py` now checks every declared
  kwarg against the real route.
- **The collaboration API has TWO tenant scopes and needs four DISTINCT route names**, because
  `origin_scope_routes` is keyed by route name, not HTTP method: host invite/list → `events.Event`,
  host remove → `EventCollaborator.event__makerspace_id`, collaborator inbox → its `makerspace_id`
  kwarg, accept/decline → `EventCollaborator.makerspace_id`. Registering accept against the host would
  **403 it from the collaborator's own domain**, which is the entire feature.
- **Lock order in `apps.events` is `event → makerspace(s)`**, matching shipped `publish()`,
  `update_event()` and image attach. `require_module_locked` goes **after** `_locked_event` in
  `register()` (before would deadlock against `publish`), two makerspaces lock in **sorted pk order**,
  and `remove_collaborator` reads the event id **unlocked** first — a `select_for_update()
  .select_related("event")` locks both rows in the wrong order.
- **The host waiver lives on the `EventRegistration`, not a membership** (a visitor membership would
  corrupt the host's member reporting, roster, quota and dues — `reports_members` counts every row).
  Three fields under an all-or-none check constraint, `PROTECT`, with acceptance an **explicit API
  field** — inferring it from a submitted id lets any caller manufacture evidence about a real person.
  Re-read under the host lock so a superseded version is refused. Stamping is one helper shared by the
  create and idempotent-retry paths. Audited with id + version, **never the body**: the purge clears
  the columns, so the append-only log is the surviving evidence, and the body would be undeletable
  member data. A registration with **no** acceptance yields no QR — but **not** gated on the *current*
  version, or revising a waiver strands a legitimate member at the door.
- **Waiver evidence lives in TWO places, and reading one reports a falsehood about a real person.**
  A visitor's acceptance is stamped on the `EventRegistration`; a **host member's lives on their
  `MakerspaceMembership`**, because the registration path deliberately does not re-record an agreement
  the member already gave their own space. The check-in resolve payload shipped as
  `bool(registration.host_waiver_id)`, which is therefore **structurally false for every host member**
  — the scanner told correctly-accepted members to "take one at the desk", and said the same when the
  host had configured no waiver at all. `views_checkin.host_waiver_state()` is the one answer:
  `not_required` when the host has no active waiver, `on_file` when either location holds an
  acceptance, `missing` otherwise. Not compared against the *current* version, matching the QR gate.
  **"Not a visitor" is NOT "not required"** — `views_admin`'s staff registration only checks that a
  membership exists, never `require_active_member`, so a host member genuinely can hold a registration
  with an active waiver and no acceptance anywhere. That contract had **no test at all** before
  (nothing ever asserted on the field), which is how it shipped wrong.
- **`confirmable` mirrors `mark_attended`'s own precondition** (`status == REGISTERED` **and**
  `event.status in CHECKABLE_EVENT_STATUSES`) rather than inventing a second rule. Resolve accepts
  waitlisted/cancelled/attended rows and previously omitted event status, so a registered row on a
  **cancelled event** rendered a Confirm button whose request could only ever 409. Everything on this
  screen stays reported-never-enforced: it is the button that is withheld, never the door.
- **That `PROTECT` FK breaks BOTH purges if unhandled**: `membership_delete` must clear the
  registration's three fields alongside the membership's, and `lifecycle.purge` must clear them for
  registrations hosted **elsewhere** before its explicit
  `EventRegistration.objects.filter(event__makerspace=makerspace).delete()` (placed after the
  `ProcessedStripeEvent` delete, since Payment must precede its generic subject). Verified: removing
  either clearing step raises `ProtectedError`.
- **The member QR route lives in its own separable `events/urls_member.py`.** Declared alongside the
  rest of the `member/` surface it kept resolving, and stayed in the OpenAPI schema, on a deployment
  that ships no events app — caught by the tombstone suite.
- **Purging `events` at a collaborator must clear `registered_via_makerspace` on registrations hosted
  elsewhere**, or reinstalling resurrects supposedly purged activity and profile history.
- **A re-registration after a cancellation is a NEW `EventRegistration` row, never a revived one
  (2026-11).** Reviving the cancelled row also revived its subject id, and `Payment` is one row per
  subject, so `_get_or_create` found the CANCELLED charge and raised nothing — a free seat. Email
  uniqueness (`uniq_event_registration_email_live` / `_email_hash_live`, `events/0023`) now applies to
  non-cancelled rows only; `_existing_registration` ignores cancelled rows, so a live duplicate is still
  `DuplicateRegistration` and a rejected one still `RegistrationRejected`. The cancelled row keeps its
  provenance, QR token, calendar UID, audit trail and cancelled charge as history. Anything that looks a
  registration up by `(event, member)` must exclude cancelled rows (the collaborative retry path does).
- **Cancellation has two callers and one service.** `cancel_registration` serves the member route
  (`member/makerspaces/<id>/event-registrations/<pk>/cancel/`, ownership via `registrations_for_space`
  with `include_disabled_hosts=True` so a host with `events` off answers 400, not 404) and the staff
  route (`admin/event-registrations/<pk>/cancel/`, `_manageable_registration`). It re-checks the module
  under the event lock (event → makerspace order). `before_start=True` (member route only) refuses once
  `event.starts_at` has passed; staff may still cancel. Ported from upstream `8491a867`.
- **Only staff cancellations email the registrant (owner decision, 2026-11).** The staff route passes
  `notify_registrant=True`; the member route never does, so self-cancel sends no email. `cancel()` of a
  PUBLISHED event emails every PENDING_APPROVAL/REGISTERED/WAITLISTED registrant, regardless of
  `notify` (that flag only folds a series' STAFF alert). Both go through
  `events/notifications_registrant.py`: scheduled on commit after the charge is released (so a paid place
  reads refund-owed), rendered from the `events`/`requester` templates `registration_cancelled` and
  `cancelled`, and sent with `dispatch_email` (the `email` module gate and EmailLog apply), never through
  `notify_lifecycle` — the Events channel-matrix row stays a staff-alert switch, and the staff alerts are
  not duplicated. Each registrant's send is fail-safe on its own.
- **Drafts: cancel, or delete only when unreferenced.** `cancel()` accepts DRAFT (no notification —
  it was never public). `delete_draft` refuses a non-draft, a series date (the series schedule owns
  those) and any draft with a registration or check-in event, releasing the image key on commit under
  `storage_lifecycle`; the audit entry (`event.deleted`) is written before the row goes.
- **`EventSeriesDetailSerializer.can_complete` mirrors `complete_series` exactly** (published,
  `recurrence_exhausted`, no published date), so the console never offers a button that can only 409.
- **`MemberProfile.show_attended_events` is consent, not configurability.** `is_visible` publishes the
  fields the member typed into the profile form; attendance is neither typed nor on that form. The
  `activity` payload is now a typed nested serializer that **omits** absent keys — a zero says
  "attended nothing", an absent key says "this space does not run events".

**Commerce retries and check-in windows.** Staff event-draft creation accepts an optional
`Idempotency-Key` scoped to the actor, makerspace and draft input. A replay can recover the
original draft. Changed input, or a deleted original draft, conflicts. Public signed-in booking
submissions for the same member, space, start and end reuse an existing pending request after
validating current admission. Confirmed bookings still use overlap checks. Accepting a staff
invitation records acceptance and leaves it pending staff approval. Eligible referrals retain
their auto-activation path, while staff-revoked members need a new approval.

Station logout revokes that session under the event lock. Online scans, roster downloads and
offline synchronization recheck revocation and credential version. Offline sync returns a
stored refusal for the same operation and authority, and reports a duplicate to other authority.
A reschedule that changes the scan or sync window invalidates the previous lease. Attendance
writes, roster issuance and sync obey the tenant source gate, including the freeze during
migration capture.

## Backup, restore and tenant migration (Phase 5A/5B and Lane D D1-D4/D6 built)

**Restore decisions, bearer redemption and import retention.** Restore comparison can update the report and decision window
while the operation is active, quiesced and pending. A recorded decision freezes that report and
deadline. Archive download validates the bearer before entering the tenant source gate, opens the
archive within the gate and then revalidates and consumes the bearer under the archive row lock.
A storage-open failure is audited and leaves a valid bearer retryable until expiry. Tenant import
materialization and retention cleanup use the same per-job execution lock. Audit snapshot IDs
whose rows can be deleted or omitted are source-local evidence and cannot bind a target row.
Use `manage.py verify_audit_macs --require-attested` for ID ranges where every row is required to
carry a valid signing-key attestation.

### The SHAPE a projected model must have (catalog-driven, 2026-09-03)

Being classified is not the same as being importable. Two shapes break a tenant move
silently, and each was found only by running a full round-trip *after* the model had
already shipped, so both are now enumerated over the whole
`PROJECTED_MODEL_LABELS` catalog by
`tests/tenant_migration/test_projected_catalog_travel_guard.py` — a newly projected
model inherits the checks instead of waiting for a bespoke round-trip test:

- **The primary key must be an auto-integer or a UUID.** `pk_maps` can only reserve
  target values for those shapes and raises `UnsupportedPrimaryKey` otherwise, and a
  `OneToOneField(primary_key=True)` additionally exports no `id` column at all, so the
  materializer's read of the pk fails mid-move. **A `OneToOneField(primary_key=True)`
  on any model that travels is a latent break — prefer a normal auto pk plus a unique
  `OneToOne`.** Both evidence retention models shipped this way and had to be amended.
  `pk_maps.SUPPORTED_PK_FIELD_TYPES` is the single source of truth; the guard asserts
  against it rather than keeping a second copy.
- **Every deployment-global unique column needs a `DEPLOYMENT_GLOBAL_UNIQUE_RULES`
  entry** deciding REGENERATE versus PRESERVE-and-refuse. An unruled unique column
  violates its own constraint the first time a target already holds the value. The one
  deliberate exemption is `accounts.User.username`, resolved before insertion by
  `identity_resolution.allocate_username`; the guard holds that exemption as an exact
  set, so adding a rule for it fails the test until the exemption is removed.

Relational uniqueness is scoped by the row it points at, so a unique `OneToOne` is not
a deployment-global collision and is deliberately out of scope. Object pointers are a
separate, already-guarded axis: `tests/backup/test_object_field_coverage.py` requires
every `*_key` field to be either captured by name in `OBJECT_FIELD_NAMES` or exempted
with a reason in `NON_OBJECT_KEY_FIELDS`.

### Lane D tenant-exclusive identity and payment closure (D6, 2026-08-23)

**Lane D does not use the older per-identity `DisclosureClosureApproval` policy.** That
path remains for the older PORTABLE data-export/API contract, but a sovereign tenant
dump classifies identities from its immutable captured database image: a referenced
user is full only when at least one `MakerspaceMembership` exists and every membership,
active or revoked, belongs to the exiting makerspace. Every other referenced person is
an artifact-scoped, PII-free `is_tenant_dump_stub` row. Missing users, unclassified
edges, dangling non-null edges, and semantic user references without a rewrite handler
refuse the build. The persisted stub marker is a permanent denial input to password,
JWT/refresh, device, phone, social, password-reset, member-claim, and RBAC paths; editing
the stub's password, active flag, access status, or role does not make it a principal.

The manifest's `user_closure` has exact sorted `included`, `stubbed`, and `refused`
lists and a canonical SHA-256 digest. Entries contain only the artifact-scoped user
reference, emitted source PK, reason, stub schema version, and sorted referencing-edge
tuples. Source derivation, the migrated scratch database, the restored target-shaped
verification database, and publication manifest validation reproduce or validate that
same digest independently. Source audit stores only its digest, counts, and
artifact/capture identifiers—never the identity lists.

**Cross-tenant and payment history is fail-closed.** Foreign EventCollaborator rows and
foreign-owned stock-transfer lines are dropped with PII-free lost-edge records;
StockTransfer foreign makerspace/container pairs are nulled atomically. Registration
routing is cleared. One pending tenant Payment refuses the whole dump. The four terminal
statuses keep readable amount/currency/provider/status/subject history while clearing
all routing, merchant/account/order/payment/session/intent handles and checkout URLs.
The exact external-FK registry and independent scratch/target postconditions refuse
schema drift or a surviving live provider binding.

### Archive-recipient custody: the two-recipient admission floor (BUILT 2026-08-22)

**A makerspace archive is encrypted to its own verified recipients, and the platform is added as a
recipient ONLY when `superadmin_access_enabled` is true** (`backup/recipient_selection.py`). That is the
whole custody model: with the switch off, the operator can *run* a tenant backup but cannot *open* it.

**Lane E readable-main exclusion is BUILT (E1–E3, 2026-08-22).** A deployment archive keeps
`manifest.json` and `database.dump` at the bundle root for restore compatibility and carries sealed tenant
slices under `slices/`. The exclusion registry assigns every physical table either a deployment-global
retain disposition or a tenant-owner predicate, and it assigns retained-row foreign keys into sliced tables
an explicit project-null or drop-row disposition. A sovereign row is excluded from the readable main only
after the same frozen makerspace has a plaintext-verified slice. The resulting main dump is restored into a
fresh PostgreSQL verification database before packaging; its ownership postconditions, row-identity ledger,
catalog and sequence high-water state are checked there. Slice rows and object digests are checked while
plaintext is available before sealing. After sealing, the platform verifies only ciphertext size and digest;
the platform cannot perform semantic verification without a tenant-held identity.

**Lane E object ownership and W8 rewrap are fail-closed (E4, 2026-08-23).** Deployment capture builds one
typed pre-projection multimap for every declared object-bearing field plus the exact object-bearing
`AuditLog.meta` variants. Bucket selection is row-dependent where the schema says it is
(`RestoreRollbackObject.copy_key` uses that row's `bucket_kind`). The same physical `(bucket_kind, key)`
may have only one canonical component candidate: a main/slice or slice/slice conflict refuses the whole
archive; first ship never duplicates bytes and has no shared envelope. Historical audit object strings and
recursive archive pointers are explicit coordination references, not generic JSON discoveries. Each
component then proves reference/manifest equality, binds immutable captured size and SHA-256 facts, and
re-reads every packaged byte against them before the readable main can be projected. The only no-byte
member is an evidence-retention tombstone backed by a terminal `EvidenceObjectRetentionState`: it remains
part of exact reference/manifest equality, records the expiry timestamp and prior size, and is rejected if
either final or staging bytes (including historical versions) still exist.

`MakerspaceEncryptionKey` is tenant-owned for Lane E projection even though manager data export omits it.
Its source-broker row must not survive in the readable main. Inside the same immutable snapshot, W8 freezes
the exact raw row identity, makerspace/version/status, broker coordinates, wrapped-DEK bytes and wrapped-byte
digest. Only that frozen tuple may enter `backup/dek_rewrap.py`; inside `dek_cache_disabled()` the adapter
unwraps those exact bytes and streams each plaintext DEK through stdin directly into an age envelope for
the complete frozen tenant-recipient set. Plaintext DEKs never enter a manifest, filesystem member, process
argv, log, exception or database row. Missing, duplicate, extra, unsupported or digest-substituted rows and
any sealed-inventory or ciphertext-ledger mismatch fail the slice before outer sealing.

**Lane E promotion is a signed, staged, durable protocol (E5, 2026-08-23).** The readable outer manifest
is an allowlist: capture/build identity, source PostgreSQL/client compatibility facts, frozen
retained/readable/sovereign ID sets, opaque component facts, component-level object/content ledger digests
and counts, reservation/fence facts, not-restored seeds and the versioned length-framed
`user_closure_digest`. Raw identity tuples remain inside sealed slices. Raw rows, object keys, low-entropy
unique values, boundary endpoints, W8 payloads and inverse deltas must never be added to that manifest. The
source build and PostgreSQL major are signed compatibility facts because restore preflight must reject an
incompatible target before decryption or deployment mutation. Its Ed25519 signature binds canonical
manifest bytes plus the component ledger;
the artifact carries only the signer fingerprint and signature, never a public or private signing key.
Verification trusts `BACKUP_ARCHIVE_VERIFY_PUBLIC_KEY` from the host channel, while the producer alone gets
`BACKUP_ARCHIVE_SIGNING_PRIVATE_KEY`. A manifest-provided key can never authenticate itself.

`BackupArtifactLedger`, `BackupArtifactComponent` and `BackupComponentRecipient` outlive the optional
`BackupArchive` row. Artifact/component identity facts are immutable, transitions are database-guarded,
component-recipient associations are unique and recipient-use history is tombstoned when managed bytes are
deleted. Do not fold this state back into `BackupArchive`: byte retention may delete that convenience row,
but reconciliation and recipient history must survive it. `B1ActivationState` is seeded here only because
promotion must atomically advance captured `off_pending` rows; the general switch transition service remains
Lane E E6 work.

**A deployment artifact is never uploaded directly to its advertised key.** The server uploads to the
artifact-unique staging locator, streams it back for size plus SHA-256, conditionally creates the immutable
final locator with `If-None-Match: *`, and streams the final object back too. HEAD and ETag are not integrity
proofs. No makerspace, recipient, activation or artifact row lock may be held during those remote steps.
Only then may `promotion.promote_verified_artifact()` run its one short no-I/O transaction, in this lock
order: frozen makerspaces by ID; recipient rows by PK; activation rows; artifact rows; components;
recipient associations; `BackupArchive`; `PlatformBackupSettings`. That transaction revalidates the full
frozen population, access/activation/custody and exact valid recipient sets, signed identities/digests,
durable associations, final verification facts and predecessor success state. Availability, eligible
activation, all success audits (including the exact manifest `user_closure_digest`) and `last_success_at`
commit or roll back together.

The initial runner and `reconcile_backup_artifacts_task` call the same promotion primitive. Pending with
staging resumes final creation; pending with final bytes stream-verifies and enters the same transaction;
available with leftover staging retries cleanup only. Staging is deleted after promotion commit, and a
cleanup failure never demotes a verified final. A failed newer run may set `last_error`, but must preserve
the prior artifact and `last_success_at`.

**Compound production is admitted only by the separate host-installed producer-capability marker (Lane E
P1, 2026-08-24).** This is not the H1 restore-state marker and is not an entrypoint launch grant. The root
installer writes `/var/lib/spaceworks/host/public/producer-capability.json` mode `0444` through file fsync,
same-directory atomic replacement and parent-directory fsync, after the archive verification public key is
installed. It records SHA-256 for the installed `host-capability.py`, `import-backup.sh`, `restore.sh`,
`spaceworks-compose.sh` and `validate-compose-wrapper.py` host scripts, SHA-256 for the image's actual common
entrypoint, the closed supported compound-protocol range, only the verification-key fingerprint, and a
length-framed digest of source/data files within installed Django migration packages, including extracted
SQL and nested helper modules; compiler caches are excluded. It never records or receives the private
archive-signing key. The installer runs as a bare `docker run --entrypoint python` with no Django settings,
so the import closure of `backend/scripts/install_producer_capability.py` must never require configured
settings or app loading; `BackupBuildError` therefore lives in the settings-free `apps/backup/errors.py`,
and `test_producer_capability_installer_standalone.py` guards it.

`backup/archive_builder.py` checks this marker only for deployment/compound builds and does so before
recipient resolution, temporary workspace creation, capture bytes, encryption, staging upload or artifact
ledger persistence. The marker and directory must be root-owned and non-writable by non-root principals,
and the marker must be exactly mode `0444`. The producer re-hashes every privileged script from the
read-only host scripts mount, the common entrypoint from the running image and the installed migration
package inputs; recorded versions never substitute for those byte comparisons. Helper-only changes also
require the normal trusted installer/update flow to regenerate the capability marker; production never
automatically accepts a changed fingerprint. It also proves the protocol to be
emitted is inside the marker range, derives the public identity of the configured private signing key,
requires it to equal the configured verification key, and compares its fingerprint with the marker. A
missing, unreadable, malformed, misowned, wrong-mode, locally modified or rolled-back input refuses with a
stable reason code. Ordinary makerspace/single archives do not read this marker and remain available on
hosts that do not have one.

**Lane E activation is one switch over two state machines (E6, 2026-08-23).**
`Makerspace.superadmin_access_enabled` is live platform authority;
`B1ActivationState.state` is the deployment-archive guarantee (`on`, `off_pending`, `off_effective`). They
must satisfy `flag=on ⇔ state=on` and `flag=off ⇔ state∈{off_pending,off_effective}`. Raw writes to either
surface are forbidden. `backup/activation.py::set_superadmin_access` is the sole switch writer: under Part
A's makerspace-first custody lock it locks recipients in PK order and the activation row next, then commits
the flag, activation transition and `makerspace.superadmin_access_changed` audit together. Its committed
event is scheduled with `transaction.on_commit(..., robust=True)`, so outbound consumers cannot run under
the lock or roll back the switch. The deployment check `backup.E001`/`backup.E002` and
`repair_b1_activation_state` independently detect missing rows and both directions of cross-table
divergence; applied repairs require an accountable active superuser and audit every repaired row.

The only switch-off transition is `on → off_pending`, after the two-recipient admission floor; it never
claims effective exclusion. The only `off_pending → off_effective` writer remains E5's
`promotion.promote_verified_artifact()` transaction, and it advances sovereign IDs only after the whole
compound artifact is verified and available. Failed, historical or partially valid runs do not advance it.
`off_effective → off_pending` is forbidden. Either off state may return to `on` through the authorized
re-enable switch; this clears only the current activation pointer, while prior ciphertext, durable component
recipient associations and recipient lifecycle facts remain unchanged. Capture and promotion both refuse
flag/state divergence even if the deployment check was skipped. Rollout is deliberately conservative:
existing flag-on rows seed `on`, existing flag-off rows seed `off_pending` regardless of recipient count or
historical artifacts, and migration 0013 asserts one activation row for every retained makerspace.

**Lane E restore reservations are database enforcement, not advisory metadata (E7, 2026-08-23).**
Rehydrating an installed `B1ReservationEntry` installs a PostgreSQL row trigger on the registered target
table in the same transaction. Numeric ranges reject explicit reserved identities; high-entropy
commitments evaluate the reproduced index predicate and ordered expressions with the target-verified SQL
canonicalizers before applying `reservation-key-v1`; low-entropy unique rules fence the affected writes;
relationship fences cover inbound/endpoint and semantic-reference inserts, updates and deletes; and
object-namespace fences cover creation, overwrite and deletion. The signed manifest fact remains unchanged:
target-only executable SQL is derived from the reproduced catalog and stored only in the immutable local
reservation row. An unknown constraint, definition or canonicalizer refuses installation.

Relationship-fence ownership is evaluated through each boundary rule's derived `target_predicate`, not the
target table's direct ownership predicate. A retained/global target may have no direct predicate while the
boundary still carries a transitive makerspace path; treating that valid absence as an empty match would
omit required fences and permit later writes to collide with an opaque slice.

Outer-manifest validation rejects non-positive makerspace identities and validates sequence values as a
coherent PostgreSQL range, not merely as integers: increments are non-zero, cache sizes are positive,
captured/installed/next values stay within bounds, and `next = installed + increment`.
The pre-cutover SQL proof compares the exact signed sequence names to the live catalog in bytewise
`C` order. Catalog `name` columns and SQL `text` variables can have different collations on the same
database. The proof also checks each sequence's ownership, definition and collision-safe frontier.

The main-component header binds two different facts: `schema_catalog_digest` is the digest of the physical
PostgreSQL catalog, while `semantic_digest` is the readable-main row/reference verification digest. They are
not aliases and must not be collapsed into the former field's old semantic-only meaning.

Physical-catalog and E7 unique-rule identities use the same named, proved catalog canonicalizer on both the
live-source and dump-restored definitions. Its sole accepted deparse equivalence is a literal
`character varying[]` cast to `text[]` at array level versus the same ordered literals cast from
`character varying` to `text` element by element. Literal bytes, order and all surrounding constraint/index
SQL remain exact. Non-literal arrays, mixed cast shapes and every unrecognised rendering receive no
normalization; if their text differs, the catalog digest and unique-rule reproduction checks refuse the
artifact. Never add general whitespace, parenthesis or arbitrary-cast tolerance to this comparison.

The operation/component bindings are database foreign keys. Restore-operation proof identity, reservation
facts and fence-continuity facts cannot be updated or deleted through ORM, Celery, cron, management commands
or raw SQL. The operation-stage trigger permits only the next §8.4 step (or a typed fail-closed transition),
and component state cannot jump directly from pending to restored. A component in any non-restored state is
part of canonical makerspace servability: RBAC, machine-role resolution, tenant worker/fan-out gates and
scheduled servability queries all deny it. PostgreSQL also rejects creation of a `Makerspace` at that
reserved identity, so an opaque tenant can never be mistaken for an empty/new tenant.

The source-proof module exposes neither a verifier-pass builder nor a signing function. Only the independent
`source_verifier` constructs the `pass` result and opens the host signing identity, after reconstruction,
catalog, reservation-key and readable-main non-occupancy verification. OCI identity is required from the
real build environment and is exactly `sha256:` plus 64 lowercase hexadecimal digits; it is never synthesized
from a build label. Target manifest validation reproduces every canonicalizer identity rather than accepting
an unknown digest-shaped label.

A deployment or tenant backup is refused while its scope contains a non-restored component. This applies at
the archive builder boundary shared by HTTP, Celery, beat and the beat-less scheduled runner, preventing a
follow-on backup from representing an opaque tenant as an absent/empty tenant.

**Lane E delayed slice merge is fill-only and tenant-authorized (E8, 2026-08-24).** A tenant identity enters
only through a consumed input stream and is sent to `age-keygen`/`age` through stdin; it is never a command
argument, environment value, path, journal fact, log value, exception detail or database field, and its
transient mutable buffer is cleared before final verification. Before decryption, the merge verifies the
host-trusted outer signature, immutable restore/artifact/capture/component bindings, the stored ciphertext
size and digest, and the derived recipient fingerprint. Plaintext exists only in a mode-`0700` scratch tree
or an operation-owned staging schema while the component remains not-restored. Staging and application use
raw fixture values and declared inverse deltas; mapped field getters are never part of the merge.

`spaceworks_b1_merge` is a `NOLOGIN`, `NOINHERIT`, non-superuser PostgreSQL role with no sequence privileges
and no delete grant. It can insert only a row reproduced byte-for-byte in the operation schema, and can
update only a registered inverse-delta column from its exact projected value to its exact preimage. The
database trigger also binds every write to an advisory-locked `merging` component, while E7's reservation
trigger bypasses only that same component's reservations. Therefore the merge role cannot claim another
component's slot, overwrite an occupied identity, mutate an undeclared main-owned value or call `setval`.

W8 payloads are checked as one exact set, decrypted through the same transient identity, and rewrapped to
the configured target broker with the original makerspace/version AAD; only target-wrapped bytes enter raw
staging. Authenticated cross-component dependencies are persisted as component IDs plus reason codes. If a
required opaque component identity is absent, all plaintext staging and merge-staged object bytes are
discarded, the checkpoint resets to `dependency_wait`, and the original opaque slice remains the only
tenant payload. A cross-linked group uses one ordered lock set and one database apply transaction.

Database rows commit while every component is still not-restored. Object bytes then move from hashed
merge-staging locators to create-only final keys under a mode-`0600`, file-and-directory-fsynced host journal.
Any post-apply failure leaves the component `merging`, its reservations intact and the journal resumable;
pre-apply terminal failure may mark it `failed` but still cannot release reservations. Only after raw rows,
inverse boundaries, promoted object bytes, target DEKs, constraints and installed reservations verify does
the final transaction drop plaintext staging, mark the whole locked group `restored`, delete only that
group's reservation entries and release now-unused reservation triggers. Canonical servability therefore
cannot expose a half-merged makerspace: addressability changes only at that final commit.

**The PostgreSQL client major must equal the server major for anything that dumps or restores THIS
deployment**, and `apps/backup/postgres_client.py` is the only place that resolves those binaries. The
image ships two client majors on purpose: `pg_dump` must be at least as new as any *source* server tenant
migration reads (14-17), so the newest is on `PATH`, while the deployment's own dump and restore need the
server's own major. Getting this wrong does not degrade, it breaks silently in both directions: `pg_dump`
17 writes archive header version **1.16**, which `pg_restore` 16 refuses outright, and `pg_restore` 17+
emits an unconditional `SET transaction_timeout = 0;`, a GUC that does not exist before 17, so a PG16
server rejects it and `--exit-on-error` aborts. This was not hypothetical: until 2026-08-23 the backend
dumped with client 17 against `postgres:16` while `scripts/restore.sh` restored inside the `db` container
with client 16, so **every deployment archive produced was unrestorable through the shipped restore path**.
Never call a bare `pg_dump`/`pg_restore`/`createdb`/`dropdb` from application code, and keep the archive
build's readiness gate checking the *resolved* binaries rather than `PATH`.

**A host-supplied deployment archive is rejected before any deployment mutation.**
`apps.backup.import_preflight.validate_import_preflight` is the shared, side-effect-free admission path for both
the validate-only management command and `import_backup_archive`. It binds the optional caller digest to the
encrypted outer artifact; verifies the host-trusted signer, signature, compound format/version, declared
component paths/sizes/digests and member allowlist; validates the exact nine-name single-line continuity-key
shape; and requires source-build plus exact pg_dump/source-server/target-server major compatibility. The
host wrapper holds its existing `flock` while it decrypts into the operation-owned temporary directory and
runs that validator through `docker compose run --rm --no-deps`; only success permits the `.env` backup and
rewrite or recreation of backend, worker and beat. Refusal writes no restore intent or audit, calls no object
store, leaves `.env` byte-identical with no `.env.pre-restore-*`, does not restart a service, and cleans the
temporary directory. The compound coordinator library calls this same validator while holding the host
operation lock, then independently validates the installed host capability record and topology before its
first ledger effect. It requires an injected target host adapter; this checkout ships no installed B1
compound restore launcher. The installed bundled supervisor handles signed-full and admissible registered
historical same-host archives; it refuses B1 restoration, including protocol 2. The B1 custody, protocol and
fence invariants above still govern any coordinator adapter. `host_restore_gate_status()` remains
descriptive only and never confers launch authority.

**Auto-created many-to-many through tables are physical tables, not fields embedded in their owning
model's row.** Each must therefore have its own literal physical-table disposition and its own count,
identity digest and concrete-column row digest. The owning model's digest covers only its concrete columns.
Never bypass `raw_projection.fixture_payload`'s refusal to synthesize missing auto-created M2M rows: a new
through table without an explicit disposition is registry drift and must fail the build.

> **The guarantee:** the platform-readable portion of a deployment artifact excludes sovereign tenant
> content. The artifact still carries that content as opaque ciphertext, together with slice identifiers,
> sizes, ciphertext digests and recipient facts. Opening the readable main does not open a sovereign slice;
> doing that requires a matching tenant-held identity.

This guarantee **does not establish** physical absence, data residency, deletion, storage reduction,
concealment of a tenant's existence, or reduced subpoena/discovery scope. It is a custody and readability
boundary only. Infrastructure snapshots, database PITR, the live service, older application artifacts and
copies downloaded by their holders remain governed by their own controls and retention. No UI, API, audit
event, log line, manifest field, docstring or comment may describe this as removal from the archive or claim
one of those excluded properties.

**The decision is snapshotted at request time, and selection FAILS CLOSED without it.** An archive is
requested in a web process (`create_archive`) and built later in a Celery worker (`run_archive` via
`run_backup_archive_task`), so the switch can be flipped in between. `create_archive` therefore
re-reads the makerspace under `select_for_update()` and stores `superadmin_access_at_decision`; a NULL
snapshot on a makerspace-scoped archive **raises** rather than falling back to the live flag. Falling
back to the live flag is the bug this closes — never reintroduce it. Rows predating the field carry
`legacy_pre_decision_snapshot` and are exempt from the constraint.

**The floor is an ADMISSION floor, not an absolute invariant.** Ordinary revocation may not take a
makerspace below **two** verified, non-revoked, non-compromised recipients, and switching
`superadmin_access_enabled` off requires two. But **compromise always proceeds immediately**, even if
that breaches the floor — security response must never wait for redundancy. A makerspace left at **one**
recipient **continues** to back up under a recorded degraded state (owner decision); at **zero** it
fails closed. Creating a makerspace with the switch already off is refused: at creation no recipient can
exist, so the supported sequence is **create on → enrol and verify two → switch off**.

**Every transaction that changes the effective recipient count must go through
`backup/custody.py::with_makerspace_custody_lock`, which locks the MAKERSPACE ROW FIRST, then recipient
rows in `pk` order.** The full count-changing set is revoke, compromise, verify, reactivate, switch
changes and restore activation. Archive creation directly locks the makerspace first to snapshot the
switch decision; it changes no recipient count, so it does not widen that lock to recipient rows. A
uniform order is mandatory: `verify_recipient` once locked the
recipient row first and `reactivate_recipient` locked nothing at all, which is a deadlock and a lost
update. **This supersedes Lane K1's "recipient mutation takes no lock".** K1's actual concern still
holds — a backup build holds a *file* lock and its own `REPEATABLE READ` snapshot, never the makerspace
row, so an urgent revocation is still never blocked by a running backup.

**`MakerspaceArchiveCustodyState` is the authoritative alarm record**, written in the same transaction
as the mutation that caused it. Custody is `not_applicable` while superadmin access is enabled;
`alarm_revision` advances once for every state-or-reason transition and is the delivery identity.
`alarm_episode` remains the reporting identity for repeat unhealthy episodes. The state is **derived,
recomputable**, so backfilling it is idempotent. `ArchiveCustodyAlarmDelivery` is the recoverable outbox:
tenant repair-capable staff receive the primary warning, and platform operators receive zero-recipient,
unreachable-recipient, and exhausted-delivery escalations. Delivery is **at-least-once** — SMTP may accept
a message before a worker dies and its retry may duplicate it, but the outbox never knowingly drops it.
Readiness surfaces below-floor, zero-recipient, undelivered, and missing-operator-address counts.

**Never combine a `RunPython` data migration and an `AddConstraint` on the same table in one
migration.** PostgreSQL raises *"cannot ALTER TABLE because it has pending trigger events"* as soon as
there are rows to update, so the migration passes on a fresh database and aborts on a real upgrade.
This cost a real bug here and is why the constraint lives in its own migration. `makemigrations --check`
cannot catch it — **a `MigrationExecutor` test that actually runs the migration over pre-seeded rows is
required** (pattern: `tests/test_procurement_machine_type_migration.py`).

**The deployment recovery gate reads live state on EVERY request, deliberately uncached.**
`apps/backup/middleware.py` is first in `MIDDLEWARE` and resolves `DeploymentRecoveryState.mode`
before anything else. A cache was written and **reverted**, and the reasoning is the invariant: a TTL
leaves a deployment that has *just* been quarantined still serving traffic, which is the one failure
a default-deny gate exists to prevent. It also made the per-request query count depend on cache
warmth, which broke three query-count tests that capture a count with N rows and assert **equality**
with N+1 — the first request paid for the lookup and later ones did not. The cost is one primary-key
lookup on a single-row table. **If it ever needs optimising, use an invalidation mechanism with no
staleness window (connection-level or `LISTEN`/`NOTIFY`), never a TTL.** A cache miss must still
query and still fail closed; treating a miss as `NORMAL` makes the gate fail open.

**Consequence for query-count tests:** the gate is a constant **+1 on every request**, not an N+1.
`tests/events/test_public_api.py`'s constant is 3 for that reason. The tests that capture-then-assert
equality (`test_perf_query_counts.py`, `test_machines.py`) stay correct **because** the count is
deterministic — which is the second reason not to reintroduce caching.

**A new app must classify its models in `apps/data_export`, or the drift guards refuse the build.**
Phase 5A added six `backup.*` models and four user edges and hit this, exactly as phases 7 and 8 did
at their integration. Deployment-scoped operational state is `OmittedModel` even when a row names a
makerspace: `BackupArchive.makerspace` records which tenant an archive covers, and exporting the row
would carry its single-use download token into a tenant archive. **Archives are outside the purge
guarantee, so they must not travel inside one either.**

**`select_for_update()` + `select_related()` across a NULLABLE FK is rejected by Postgres** — *"FOR
UPDATE cannot be applied to the nullable side of an outer join"*. Already documented under
procurement (`move_to_printing`); Phase 5A hit it again in three places. Drop the `select_related`
and lazy-load; the extra query is free next to the writes the transaction already performs. **This
is now a recurring trap, not a one-off.**

**Phase 5B (tenant migration) is BUILT on `dev`.** The plan is
`docs/superpowers/specs/2026-08-16-phase5b-plan-v13.md` (gitignored) — **cumulative and standalone;
v1–v12 are history only**. Conclusions that cost thirteen review rounds and must not be re-derived:

**Lane D D1 adds a separate deny-by-default source catalog.** Its literal model and
concrete-or-M2M field snapshots are checked against `apps.get_models(include_auto_created=True)` and a
pinned graph digest before source projection reads a row. A new field, M2M, model, generated through table,
unmanaged model or model-bearing app fails closed until classified. The projection reuses
`backup.raw_projection` under its no-decrypt guard. Owner decision 22 deliberately reverses the older
portable-import rule: every `MachineOperator` assignment travels as live authority with `assigned_at` and
`assigned_by`, and a missing machine, operator or non-null assigner refuses the build.

**Lane D D2 derives its database dump only through a migrated, run-owned scratch database.** The loader
uses D1's row/field catalog and its reviewed concrete-column snapshot, deletes portable predicates in
reverse dependency order, and inserts raw rows in actual FK order while every database constraint remains
active. Migrations run in a child process whose Django `default` connection is the scratch database; this
is required because historical `RunPython` functions with unqualified managers would otherwise route their
data writes back to the live in-process `default` connection. It never sets `session_replication_role`;
only an actual strongly connected component whose cycle
edges are all nullable may use the two-pass NULL-then-update path. Global `MachineType` built-ins resolve by
`(makerspace IS NULL, slug)` only when the canonical `name`/`icon`/`is_builtin`/`managing_action`/
`capability_config` fingerprint equals the migrated target definition; tenant custom rows retain their PKs.
The tenant PII fence is explicitly closed under the matching `tenant_import` GUC for mapped raw insertion
and is dumped `open` with operation fields cleared. Immediately before `pg_dump`, `spaceworks_cache` must be
empty and every owned sequence is normalized to `max(pk), true` or `seqstart, false`. The server-matched
client from `backup/postgres_client.py` creates the custom `--no-owner --no-acl` dump; a second empty database
restores it and repeats catalog, FK-closure, open-fence, cache and raw mapped-value digest checks before the
candidate is atomically exposed. Object members are copied only from immutable capture staging and carry an
opaque member path plus original key, version ID, size, content type and SHA-256; ETag is never a digest.
Terminal evidence expiry instead carries a typed tombstone with no member path or bytes, an empty digest,
the terminal timestamp and the recorded expired size; import allocates/remaps a collision-safe final key
but creates no staged or promoted object journal row.

**Lane D D3 freezes custody and source bytes as one immutable capture lineage.** The request transaction
reuses `backup/custody.py::with_makerspace_custody_lock`: makerspace first, every archive-recipient row in
PK order, then the capture and audit decision. It stores the Part-A superadmin decision plus the exact sorted
canonical native-age recipient/fingerprint tuples. Zero tenant recipients refuses the request even when the
platform could open an outer envelope; one continues under `degraded_one_recipient`. Publication authority
never comes from that old snapshot alone: `tenant_dump_publication.py` re-locks in the same order and requires
exact tuple equality immediately before each encryption boundary and again while the final transaction makes
the object discoverable and creates its single-use download state. Addition, revocation, compromise, invalid
canonicalization, missing durable current-revision alarm intent, or an outbox that cannot retry/escalate makes
the pending artifact unusable; its unpublished bytes and owned staging are deleted and a new request is
required. Recipient substitution and silent age-header removal are forbidden.
If object deletion fails, the refused capture retains the private unpublished key as a retry journal;
`cleanup_refused_tenant_dump_artifacts_task` retries it hourly, and only confirmed deletion clears the key.

`MakerspaceTenantExitCustodyState` is deliberately separate from Part A custody and ignores
`superadmin_access_enabled`: two recipients is healthy, one degraded, zero breached. Thus Part A
`not_applicable` and Lane D degraded may coexist truthfully. Its `TenantExitCustodyAlarmDelivery` outbox is
deployment-local and decision-19b sovereign: active non-operator `MANAGE_MAKERSPACE` members are primary;
operators receive every zero-recipient revision and resolve-time no-repair/no-mail fallback, plus exhausted
tenant delivery escalation. Intents are created under the custody revision lock and delivery is at-least-once;
SMTP success is not publication authority, but durable retry/escalation capacity is. Both rows are DROP in
the Lane D catalog and are independently derived on source and target.

Phase S uses a `copy_capture` source-gate purpose and exports one PostgreSQL `REPEATABLE READ` snapshot to a
full custom database image while copying the exact object closure under the same frozen source. Database and
object-ledger SHA-256 facts, gate owner/fencing token, source identity, PostgreSQL major, encryption mode,
catalog digest and completion time are committed before a live fenced release reopens the source. D2 then
works only from those staged bytes. Run-owned filesystem and scratch-database markers make crash cleanup
conservative: sweepers delete only marked Lane D resources, never an operator database or unmarked directory.
The final `spaceworks-tenant-dump-v1` manifest binds the parent database digest, parent object-ledger digest
and derivation-policy digest; companion slices are forbidden in this format. Publication also requires a
fail-closed negative proof that no external audit anchor exists for the tenant.
The attestation scheduler and final Lane D publication share the audit scope advisory lock, so anchor
activation/sealing/publication cannot race between the negative proof and the discoverability commit.

**Lane D D4 makes outer readability and tenant-DEK custody separate cryptographic facts.**
`outer_recipients` is the exact frozen tenant-recipient set plus the platform recipient only when the
request-time `superadmin_access_at_decision` snapshot is true. `tenant_dek_recipients` is always exactly the
frozen tenant set and never gains the platform recipient. The age command builders consume those distinctly
named sets directly; `spaceworks-tenant-dump-v1` does not call the obsolete
`spaceworks-tenant-migration-v1` `archive_envelope.py` layout, whose platform-readable member contains
plaintext DEKs.

A plaintext source is scanned across every registered mapped raw column and refuses if any non-empty value
has the PII-envelope prefix. Its manifest declares `source_pii_mode=plaintext`, an empty retained-key
inventory and a `present=false` content-ledger entry for `keys/tenant-deks.age`; that member must not exist.
An encrypted source refuses non-envelope mapped values, and the scratch plus restored-dump digest checks bind
the exact raw ciphertext. The source makerspace PK and every mapped-row PK are compared explicitly because
they form AES-GCM AAD and cannot be remapped. `MakerspaceEncryptionKey`, `PiiBlindIndex` and
`SearchKeyGeneration` remain DROP tables and are verified empty in `database.dump`.

For encrypted sources, D4 enumerates the source key rows from the restored immutable database image and
retains only exact active/rotated rows. Identity, makerspace, version, status, recorded broker coordinates,
wrapped bytes and wrapped-byte digest must equal that frozen enumeration; missing, duplicate, extra,
disabled-as-live and live-source-substituted rows refuse the build. The parent process handles only wrapped
bytes, non-secret inventory and resulting ciphertext. One short-lived helper receives wrapped rows over an
anonymous stdin pipe, disables the DEK cache, unwraps each row once through its recorded source broker and
streams a length-framed `(makerspace_id, version, status, DEK bytes)` payload to one age process addressed to
every `tenant_dek_recipient`; ciphertext returns through anonymous stdout. Failures terminate and reap child
processes, close pipes/caches, and remove partial ciphertext and staging before a generic secret-free error.
The bounded guarantee is only that no Lane-D-created persistent application output retains a plaintext DEK
after this operation. Python buffers, privileged host observation, process dumps, OS core dumps and swap
remain outside that application-level guarantee; cache clearing is best effort and is not secure zeroization.

Only `keys/tenant-deks.age`, its ciphertext size/digest and the non-secret retained-key inventory enter the
sanitized inner bundle. Its payload-member ledger is a positive allowlist: `database.dump`, the conditional
tenant-DEK envelope and opaque SHA-256-named private/public object members; `manifest.json` is admitted only as
the encrypted inner manifest at the sealing boundary. The inner bundle is streamed directly into `payload.age`
without a plaintext tar on disk. A canonical two-member outer tar then carries separately readable
`outer-manifest.json` plus that ciphertext. The outer manifest has an exact structural allowlist containing
only artifact/capture identities, recipient fingerprints, ciphertext size/digest, source-build/PostgreSQL
compatibility facts and content-ledger digest/count; its reader validates the canonical wrapper and re-hashes
`payload.age` before any caller may decrypt it. The plaintext derived directory is removed before derivation
commits. The derivation-policy version is bumped whenever this custody/layout contract changes, and publication
re-verifies the source mode, mapped findings, key inventory and content-ledger declaration against the immutable
capture.

**Lane D D5 reconstructs target cryptography and custody only from tenant-held proof.** Before any target
state is changed, `tenant_dump_target_identities.py` accepts only absolute regular files that are mode `0600`
on a non-root read-only host mount. Raw identities in argv or environment are refused. Each file is streamed
to `age-keygen -y`, and the resulting canonical recipient/fingerprint set must equal the frozen tenant-DEK
recipient set exactly; the platform-only outer identity therefore cannot pass. The path and identity bytes are
never copied into target operation storage or database state.

After restore, source broker rows, generic/event blind indexes and search generations must all be absent.
`tenant_dump_target_deks.py` binds the earlier identity preflight to the exact manifest and inner-ciphertext
digest, then starts one bounded process group. Only `tenant_dump_target_helper.py` opens the identity mounts,
streams the inner age plaintext, compares every `(makerspace_id, version, status)` record to the manifest and
feeds the iterator to `import_keys.install_streamed_deks`. That installer wraps under the configured target
broker while preserving the source makerspace PK and version and commits exactly one ACTIVE row. The parent
handles no plaintext DEK; helper failure kills its process group and the database transaction rolls back.
`dek_cache_disabled()` clears both sides of the sensitive scope. This is the same bounded application-level
retention guarantee as D4, not secure zeroization: the helper, target broker, Python buffers and privileged
target host can observe plaintext transiently, and process dumps or swap are not claimed to be protected.

The target creates a fresh generation bound to its own `PII_SEARCH_HASH_KEY`, rebuilds every generic and event
blind index, runs strict encryption readiness and performs authenticated deterministic sample decrypts while
the makerspace remains `IMPORTING`. Imported archive-recipient rows retain only canonical public metadata:
source challenge and `verified_at` state, reservations, both custody-state rows and both alarm outboxes are
refused if restored. Matching mounted identities pass the normal target challenge/verification path, gain
target reservations and a new `tenant_migration.target_archive_recipient_verified` audit event. Recomputing
under the makerspace-first custody lock always leaves Part A `not_applicable` because target superadmin access
is forced on; Lane D independently derives healthy/degraded/zero. Zero refuses readiness. One requires a
positive degraded revision and every current decision-19b intent. Routing is explicitly rerunnable after the
target superadmin is created, so missing repair-capable or mailable tenant staff must gain a durable operator
escalation before activation readiness succeeds.

- **Phase 4's archive projection DECRYPTS mapped PII.** `archive.source_value` reads fields through
  `getattr`, and `ScopedPiiModelMixin.__getattribute__` decrypts — so a PORTABLE archive built on it
  contains **plaintext**, and the target then calls `parse_envelope()` on plaintext and aborts.
  PORTABLE needs a raw-column path (`row.__dict__[attname]` / `.values()`).
- **Do not reuse Phase 7's `PendingImportedMembership` / `ImportedUserReconciliation` for migration.**
  Both are makerspace-FK'd (so cannot hold a pre-tenant decision), the former rejects an empty email
  at the database level, and its adoption path discovers rows by `email__iexact` **on every social
  login**. The anonymous OIDC walk-in transition has the same shape. **Phase 7 built safe mechanisms
  whose safety depends on a target-authorized person having authored the input** — a foreign archive
  is not that person.
- **A Space Manager must never obtain a PORTABLE archive**, and authorizing the export *request* does
  not authorize the *closure*: a manager can plant unrelated global accounts into the user closure
  with an ordinary invitation or a membership for an existing username, and PORTABLE emits their
  email and phone. Phase 4 already forces `REDACTED` for Space Managers.
- **`REDACTED` is NOT a PII-free fidelity, and its name has already misled one review.** The line
  above is a narrow, true contrast — the **global-user closure** at `REDACTED` emits only `id` and
  `username` (`data_export/fields.py:9`), so platform account email/phone do not travel. But every
  field without an explicit disposition falls through to `Emitted()` (`fields.py:139`), so the
  scoped-PII mapped fields on makerspace-owned rows — requester/attendee names, emails and phones on
  `HardwareRequest`, `EventRegistration`, `Booking`, `MachineServiceRequest`, `MachineUsageEntry`,
  `EmailLog` — **are decrypted and emitted in plaintext**. That is deliberate, shipped and pinned by a
  byte-regression test (`tests/data_export/test_portable_external_refs.py:190` locks `requester_name`
  readable), so **do not "fix" it as a leak**. What it redacts is audit meta and custom-form answers.
  Owner decision 2026-08-22: behaviour unchanged, the label and disclosure copy now say so.
- **Verification must measure authority CONFERRED BY THE IMPORT**, not total effective authority —
  the latter is unsatisfiable for a legitimately linked target superadmin, since `rbac` grants
  superusers everything.

**The source gate uses transaction-scoped advisory locks, including through a transaction pooler;
it must NEVER wrap the application request or task connection in a transaction.** The drain guarantee
needs every tenant writer to hold a shared advisory lock that quiescence's exclusive acquisition must
wait on. Request/task boundaries therefore open a dedicated lock-only database connection, begin a
transaction there, acquire `pg_advisory_xact_lock_shared`, and keep that transaction open only for the
boundary lifetime. A direct PostgreSQL connection retains that transaction, and a transaction pooler pins
one backend until it ends, so no lock or unlock statement can land on a replacement backend. The normal
application connection remains outside `atomic()`: SMTP and other external calls still observe
`in_atomic_block == 0`, and an external failure cannot roll back an earlier attempts increment.
Before dispatch, the lock connection queries `pg_locks` on its own backend and refuses unless the exact
namespace/key lock is still granted; a runtime that cannot retain the transaction lock is never assumed safe.

Acquisition or transaction setup failure raises the typed `SourceMigrationGateUnavailable` before dispatch;
HTTP returns 503 and tasks fail, so an unknown or unsupported runtime refuses the write. Release is one
idempotent rollback/close per acquired reference, and nested boundaries retain independent shared references.
`assert_write_allowed` therefore supports three shapes: inside an existing `atomic()` it takes the shared
lock in that transaction, at a request/task boundary it uses the already-held dedicated lock transaction,
and a direct non-atomic call takes a temporary dedicated lock transaction. External I/O inside an
application lock-holding transaction stays banned; the separate lock-only transaction does not contain
application writes or external I/O.

**The gate may refuse a request; it may never CHANGE one.** `_makerspace_id()` resolved the tenant
with `get_public_makerspace()`, which raises `Http404` for an unknown, archived or non-public slug —
so a route that was going to answer 403 answered 404 instead, and the gate had silently rewritten an
authorization outcome (`test_every_refused_matrix_entry_returns_403[public-membership-request-POST]`
caught it). Every resolution helper the gate calls must be non-raising: unresolvable means "no tenant
known here", which falls through to the unscoped lock, never a rejection. Refusal requires a
*resolved* tenant — an unresolved one must not 423 either, or a single tenant's migration takes down
every unscoped POST on the deployment (login, refresh, password reset, the import control plane).
The shared lock still covers those requests, so the drain guarantee survives the fail-open refusal;
totality is then the AST coverage guard's job, not the middleware's.

**A new model needs BOTH a model classification and a user-edge decision, and the second is the one
that gets missed.** `SourceMigrationGate.actor` and then `TenantImportJob.actor` each failed
`test_complete_registry_is_valid` after being correctly registered as `OmittedModel` — the model
classification says nothing about the model's FKs to `accounts.User`, and a stray user edge would
pull that account into the PORTABLE global closure. Both are declared as excluded. This was missed
twice in consecutive parts; when adding a model, enumerate its user FKs as a separate step.

**Deployment-global uniqueness is now introspected, not hand-listed.** `projection_guards` scans
every model in `EXPORTED_MODELS` for uniqueness rules **not scoped by makerspace** — field-level
`unique=True` included, which is how `boxes.QrCode.payload` slipped through and blew up a same-
deployment round trip on `boxes_qrcode_payload_key`. All **39** discovered rules carry an explicit
disposition in `unique_values.py`. Eight are **preserve-unless-collision** (`QrCode.payload`,
`Box.code`, and the six private-bucket `object_key` columns): preservation is the default because a
regenerated QR payload silently invalidates a label physically stuck to a box, and regeneration is
per-colliding-value, never per-model, is added to `regenerated_fields` so the pre-commit uniqueness
check covers it, and is **counted in the operator report** so the regeneration is visible.

**A raw cursor returns `jsonb` as a STRING.** Django's psycopg2 backend decodes JSON at the *field*
layer, not the connection layer, so `ReferenceState`'s temp-table reads handed back `detail` as text.
Every consumer had only ever tested the record for existence, so it went unnoticed until the first
caller read into it. `get()` now parses it. Expect the same anywhere this codebase reads `jsonb`
through `connection.cursor()`.

**A same-deployment round trip can never observe key PRESERVATION, and that is the harness, not the
rule.** Source and target share one database and one bucket in tests, so every carried object key
and QR payload collides with its own source row. A preservation test must first remove the source
row and object *after* the archive is built — which is exactly what a target deployment that has
never seen the key looks like. The collision check itself consults the **object store** (`head_object`),
not the row table, because the constraint being protected is storage-key uniqueness in the target
bucket; that also catches an orphaned object squatting a key.

The same rule governs a **non-regenerable** identity, and there the harness cannot simply let the
collision happen: `unique_values` marks two policies whose "generator" only raises —
`events.EventCheckInEvent.operation_id` and `events.EventAttendanceCertificate.serial`, both PRESERVE,
both meant to STOP an import rather than remint an immutable value. A collision cannot occur between
two real deployments (`pairing` refuses a same-deployment move outright), so a test that meets one has
modelled the world wrong. `SimpleImportCase.release_non_regenerable_identities()` drops the local rows
carrying such an identity — through the `app.allow_immutable_delete` hatch, because
`EventCheckInEvent` is trigger-immutable and cannot be re-stamped — and it is driven off a
`_refuses_collision` marker so a future refuse-policy is covered without touching the harness. Call it
after the source objects are captured and before materialization.

**A DROP disposition is enforced at BOTH ends, and they are not redundant.** PORTABLE export omits a
drop-disposition row entirely (`admission.export_row_policy`) — `MembershipRequest.invite_email` is a
stranger's email address, and a row that can never become live has no business travelling to a
foreign deployment. The importer still refuses such a row, because the archive is not always one your
own export produced: a crafted or older archive is precisely what that guard exists for. Export-side
omission is PORTABLE-only, so the Space Manager's REDACTED export is unchanged.

**Closure admission, as built.** The export computes the exact global-user closure **after** the
retain/drop/stage dispositions are applied, canonicalizes it, and binds a source-superadmin approval
to its **digest** — if the closure changes, the approval is void and the export refuses rather than
disclosing someone new. An unapproved identity's PII is omitted and replaced with an opaque inert
reference; if a retained non-null relationship cannot be reconstructed without it, the export aborts.
Two adversarial tests plant an invitation and an active Member membership for an unrelated global
account and assert on the **archive bytes** that a blanket approval discloses neither.

**Do not discover a field by guessing its vocabulary.** `target_state._state_field_name()` scanned
every concrete field for one whose `choices` contained `IMPORTING`/`ACTIVE`/`ABORTED`. That existed
only while the lifecycle column was hypothetical; it crashed the moment a field with `choices=None`
appeared (`getattr(field, "choices", ())` returns `None`, not the default, when the attribute exists
and is None) and it would have bound to the wrong column the first time another field shared those
values. `Makerspace.lifecycle_state` is real — name it.

**One genuinely pre-existing flake was fixed, not papered over.** The encryption tests corrupt
ciphertext by flipping a base64url character, but non-canonical endings can decode to identical
bytes because the difference lives only in discarded padding bits — so roughly 1 in 16 corruptions
decoded cleanly and no rollback happened. The decoder now requires canonical base64url. Our own
encoder always emits canonical output, so stored envelopes are unaffected.

## Organization accounts and organization-derived authority

- **An `Organization` is a platform entity, not a module.** It is creatable before any makerspace
  exists, spans makerspaces through `OrganizationMakerspace` (`owner | manager | affiliate`, at most
  one owner per space), and is therefore **not** a `module_registry` key: registry keys are
  capabilities stored in each makerspace's `enabled_modules`, and per-space enablement of a
  cross-space entity is incoherent. Always present, inert when unused.
- **Org grants confer ACTIONS, never IDENTITY.** This is the distinction that makes the whole
  feature safe, and every part of it is load-bearing:
  - `OrganizationMembership.granted_actions` is resolved into
    `rbac.makerspaces_for_action`, `effective_actions` and `can`; those are the canonical
    effective-action paths. The auth payload and locked role-service revalidation mirror that
    same filtered resolver, while completed-job collection alone inspects a direct organization
    grant for its deliberately narrower partition. None of these turns the grant into identity.
  - `_membership_for`, `membership_role`, `is_space_manager_identity` and `_membership_is_space_manager`
    stay membership-only, so an org admin holding `manage_inventory` across the org's spaces becomes a
    Space Manager nowhere.
  - `resolve_scope` / `scope_by_makerspace` stay membership-only too. They are **action-agnostic**, so
    unioning org scope there would let a single org action open every scoped list query in that space.
    Action-gated surfaces must prefilter with `scope_by_action` instead — that is what the events and
    bookings helpers now do, and what any other surface must do before org authority can reach it.
  - Staff-list endpoints keep listing `MakerspaceMembership` only: an org grant must never appear as a
    local staff row.
- **Mirroring memberships is impossible — do not try again.** `UniqueConstraint(makerspace, user)`
  (`uniq_makerspace_user`) allows exactly one membership row per user per space, so a mirrored org row
  cannot coexist with a local one, two orgs cannot both grant one user access to one space, and
  deleting one org's grant could strip locally-granted authority.
- **Org grants never reach a hard-hidden makerspace, and both superadmin branches ignore them.**
  `OrganizationMembership` has no `makerspace` FK, so it lives in `GLOBAL_ADMIN_MODELS` and the admin
  hide-scoping never narrows it. Without the exclusion a superadmin could use the global membership
  admin to grant a third party authority inside a space that is hard-hidden *from that superadmin* and
  exercise it by proxy. A real local membership in a hidden space still confers authority; an
  organization grant never does. Excluded in SQL inside `_organization_authority_memberships`, together
  with `servable_q`, so every present and future consumer inherits it.
- **`manage_machines` cannot be granted through an organization, at the RBAC layer.**
  `ORGANIZATION_GRANTABLE_ACTIONS` is `ROLE_GRANTABLE_ACTIONS - {MANAGE_MACHINES}` and every
  organization consumer filters through it **before** `expand_implied_actions`: `can`,
  `effective_actions`, action query scopes, staff-authority discovery and auth-payload projection.
  Therefore even a raw stored `["manage_machines"]` confers neither that action nor its implied
  `manage_printing` / `collect_service_request`. The organization admin form still rejects it as a
  second validation layer with an operator-facing error. `machines.role_scope.manage_scope_for`
  remains local-membership-derived; direct organization `manage_printing` is not type-manager
  authority.
- **Action-specific organization reach preserves 404 vs 403.** Role management, machine-service
  list/detail resolution, integration health, domain verification, asset warranty host/document
  resolution, the mixed warranty report, and procurement machine-type options resolve the union of
  local visibility and their explicitly accepted action scope. An unlinked or hidden/unservable
  tenant remains 404 through `_organization_authority_memberships`; a visible local actor lacking
  the action reaches the row and receives 403. The warranty report separately checks its accepted
  union (`EDIT_INVENTORY` or machine-derived authority), so visible actors with neither do not get a
  misleading 200/empty response. Dashboard and notification inbox remain deliberately
  membership-only.
- **Role mutations revalidate organization authority under locks.** After the makerspace and local
  membership/role are locked, `role_services` locks the relevant organization link, organization,
  and organization-membership rows and recomputes the filtered effective action set. Create,
  grant validation, rename/update and delete therefore cannot pass the org-aware view and then fail
  a local-only service check, nor race a concurrent organization authority change.
- **Native device payloads stay membership-only.** `X-Makerspace-Id` selection requires
  `validate_native_makerspace_scope()` to find an active local membership, so an organization-only
  space in a device payload would be advertised to the app and rejected on every selected request.
- **Auth payload contract:** every entry carries `source=membership|organization`. An org-derived entry
  has `role`, `role_id` and `role_slug` null with `role_name` naming the organization; a makerspace
  reached both ways appears **once**, as the membership entry, with the actions unioned. `user_payload`
  is deliberately O(1) in queries — resolve org spaces in one batched query, never per makerspace.
- **`organizations` in the auth payload is console NAVIGATION, never authority** (2026-11).
  `org_payload.organization_console_entries` (one query) lists an active membership of an active
  organization only when it carries a known governance action or an organizer grant (an action
  satisfying `manage_events`); superadmins get `[]` (they use `/control/`), and device, claim and
  origin-pinned sessions get `[]` because the org endpoints are cross-tenant and a pinned staff origin
  refuses them. The staff console's `/admin/organization` page (profile, invitations, members,
  organized events) renders only for a non-empty list and outside any makerspace workspace; every
  call re-authorizes server-side. Ordinary staff must see no new navigation.
- **Purge scoping is the cross-tenant footgun.** Purging makerspace C deletes only
  `OrganizationMakerspace(makerspace=C)` and only `EventOrganizer` rows whose **event is hosted by C**.
  Never delete organizers via `organization__makerspaces=C`, and never delete the shared `Organization`
  or its memberships during a makerspace purge, however few links remain.
- **`Event.makerspace` remains BOTH venue and tenancy anchor.** Payments, PII key custody
  (`encryption/registry.py` scopes `events.EventRegistration` to `event.makerspace_id`), `host_waiver`,
  audit scope, storage quota and public venue routing all key on it. An organizer is attribution plus a
  narrow permission, never tenancy, and no organizer feature may move a number, a key, a quota or a
  route away from the venue.
- **Organization presentation is a global projection, not another tenant surface.** A public organization
  profile is opt-in (`public_profile_enabled`) and exposes only the explicit public serializer fields.
  Its event catalogue projects already-public, published, not-ended events and keeps each event's host
  makerspace visible; the host must remain servable, visible in the central directory and have the events
  module enabled. Switching either public-profile or host-module gate off hides the projection without
  deleting the organization, event or organizer bridge.
- **Organization governance is separate from makerspace RBAC.** `governance_actions` may authorize profile
  or membership administration, but never becomes a makerspace action and never changes a user's local
  role identity. Invitations store only a SHA-256 digest of a high-entropy, single-use bearer token; the raw
  token is returned once and must never enter list responses or audit metadata. Invitation creation and
  redemption both enforce non-escalation against the creator's current active authority under row locks;
  suspended memberships are never silently reactivated, and revoke/redeem races have one transactional
  winner.
- **Event organizer mutation has one service path.** `services_organizers.replace_organizers()` locks in
  `event -> makerspace` order, rechecks the events module and action-scoped event authority, requires an
  active membership in each newly assigned organization (superadmin excepted), replaces the bridge set
  atomically and emits one makerspace-scoped audit entry. It changes attribution only: the event's
  `makerspace_id`, routing, PII custody and quotas remain untouched.

## API client scopes and the protected-route registry

- **`apps/apiclients/scope_registry*.py` is the single source of truth for what an `ApiClient` may
  reach**, and it is keyed on the **fully qualified versioned `view_name`** — never the bare name.
  Five inventory endpoints are exposed under both `/api/public/` and `/api/v1/public/`, so bare names
  collide.
- **Unknown-route denial is evaluated BEFORE any wildcard.** So neither `legacy:v1` nor `public:*` nor
  `admin:*` can ever authorize a route that is not registered. A protected route with no entry denies.
- **`legacy:v1` is frozen.** It authorizes exactly the entries marked `legacy_v1=True` at cutover. A
  route added later defaults to `False`: **legacy authority never auto-extends.** It exists because an
  empty `scopes` list used to authorize everything; migration `0004` preserved those clients without
  pretending their original read/write intent could be inferred. Tenant staff now explicitly grant only
  `public:read` and `public:write`; wildcards, every `admin:*`, `reports:read`, and `legacy:v1` remain
  global-superadmin-only. `ApiClient.issue()` requires a non-empty scope list, while `ApiClient.save()`
  keeps the compatibility fallback for `/control/` model forms and `seed_demo` direct construction.
- **Target resolution is independent of scopes, and an unresolved target denies.** The old
  `_path_makerspace()` returned the same `None` for "this path names no tenant" and "the tenant lookup
  failed" — a fail-open. `resolve_target` returns `(target, resolved)` so those are distinguishable.
- **The drift guard is measured per concrete `(view_name, method)` key of the protected routes.**
  Comparing view names alone would leave an obsolete authorization key behind when a handler drops a
  method or a route moves out from behind a protected prefix; a protected route whose methods cannot be
  derived at all is reported as its own drift class rather than silently skipped.
- **A widened `HMAC_PROTECTED_PATH_PREFIXES` must fail as a misconfiguration, not as blanket 401s.**
  A Django system check reports unregistered protected routes. Register checks with the
  **`app_configs` keyword** — Django calls them by keyword, and a mismatched parameter name makes
  `manage.py check`, `migrate` and `runserver` raise `TypeError` before startup. **pytest does not run
  system checks**, so a test must call the check the way Django does.
- **The HMAC signed message must stay unambiguous about the nonce.** The message is
  `METHOD \n PATH \n TIMESTAMP [\n NONCE] \n BODY`, so the nonce part exists only when `X-Nonce` is
  sent — which made a nonced request and a nonce-less request whose body is `NONCE + "\n" + body`
  encode to **identical bytes**, letting a captured signature be replayed without ever claiming the
  nonce. A nonce-less request whose first line is itself a well-formed nonce followed by a newline is
  therefore refused. The real fix is a fixed part count (always sign an empty nonce slot); it is
  specified as **protocol v2** because it changes the message for every existing nonce-less client,
  i.e. the default deployment.
- **The nonce namespace is `(client_id, nonce)` and is claimed exactly once per request**, shared
  across secrets. Never clear nonces on rotation.

## Check-in gated requests

**The upstream roster is a PRESENCE FILTER, NOT AUTHENTICATION.** The roster (a makerspace's own
`Makerspace.checkin_api_url`, else the deployment's `CHECKIN_API_URL`) is a public
endpoint: no API key, no per-user token, no query filters. Anyone on the internet can read the
whole roster and claim any eligible identity on it. Everything below follows from that one fact,
and no change may quietly upgrade the roster into an authentication source.

- **For borrow requests the compensating control is staff acceptance in person.** The request is a
  proposal; a staffer hands the hardware over while looking at the requester.
- **For self-checkout there is no staff in the loop, and this is the sharpest edge in the design.**
  A remote attacker still cannot obtain hardware — an active tool QR must be scanned and an issue
  photo uploaded — but someone physically present can issue a tool under another checked-in
  person's name. The issue photo is the after-the-fact evidence that resolves it. This risk was
  accepted deliberately by the operator; do not "fix" it by loosening the evidence requirements,
  which are the only thing making it survivable.

**A current check-in allows a limited recent hardware request summary (owner decision, 2026-11-28).**
The owner accepts that anyone who knows the name of an eligible person on the public roster can see
that person's recent request statuses, dates and items. `POST /api/v1/public/<slug>/checkin/history`
fetches a fresh roster and re-matches the typed name to the submitted `mid` using the full submit
eligibility rules. Separate history throttles apply before the roster fetch, with burst and hourly
limits for anonymous IPs and a per-principal limit for signed callers. The history budget for the
verified `mid` in this makerspace is charged after the match.
These budgets are independent of lookup, submit and return. History resolves an existing
`CheckinIdentity` without creating a user or identity or refreshing identity metadata. A missing,
suspended or inactive identity returns the same empty groups. Restricted identities can read history.

**History requires recorded roster provenance.** `HardwareRequest.checkin_roster_binding` stores a
hash of the effective roster URL and upstream space ID from the same makerspace configuration used
at submission verification. The history view fetches upstream outside a database transaction, then
locks the makerspace row with `select_for_update` and rechecks policy and binding in the same
transaction as the history query. A policy or binding mismatch returns empty groups. The query
requires the exact makerspace, requester and `checkin_identity` and a nonblank binding matching the
roster just verified. This excludes requests later filed through a claimed personal account and
prevents an identical `mid` on a different roster from exposing older requests. Tenant import
clears the binding even if the target later reenables the same URL and space ID.

**Legacy backfill uses recorded evidence.** `hardware_requests/0027_checkin_roster_binding` binds a
legacy request to the current configured roster only if it has a check-in identity and verification
timestamp and there is no recorded roster URL or space ID change or tenant import at or after that
timestamp. Fresh backfills require a makerspace-specific URL. Other legacy bindings stay blank and
those rows are excluded. Operators can run `manage.py clear_checkin_roster_binding --makerspace <slug>`
when an earlier installation acquired suspect bindings. It clears all of that makerspace's history
bindings and preserves the requests.

**Check-in history returns up to the newest three hardware requests per status, excluding drafts.**
Each group contains only `status` and `results`. Each result contains only `status`, `created_at` and
`items`, whose only fields are `product_name`, `requested_quantity`, `accepted_quantity`,
`issued_quantity` and `returned_quantity`. Check-in history never returns `public_token`, per-status
totals, requester details, staff reasons, evidence, boxes, locations or inventory counts. Both the
check-in and signed-in recent history responses use `Cache-Control: private, no-store`. Origin
restrictions and claim-session refusal still apply.

**Per-request private links and signed-in account history are independent of presence.** Private
links continue to work after upstream checkout. Browser shortcuts are tenant-scoped capabilities
hidden until an explicit per-visit reveal. Forgetting a shortcut leaves the request and token in
place. Signed-in history requires a real active personal account and exact tenant and requester
ownership for hardware or exact `member` ownership for machine services. Legacy machine `requester`
identifies a staff creator and grants no borrower history. Account history is available without
current membership or check-in. The hardware endpoint
`GET /api/v1/public/<slug>/requests/mine?view=recent` includes per-status totals and each request's
private token for its signed-in owner. The default request list remains paginated. Public hardware
status exposes per-request requested, accepted, issued and returned quantities and omits private
inventory counts, staff reasons, contacts, evidence and locations.

**Hardware writes recheck roster eligibility under lock.** Submit, public checkout and return
fetch the roster before the transaction and revalidate the effective mode, roster binding and
eligibility against the locked makerspace before settling. A roster principal converted to a
personal account requires the matching sign-in. Public self-checkout snapshots the verified
identity and roster binding, which supports recent history and prevents return through a different
roster under the checked-in path. Legacy loans without a binding lack that check. A roster that
recycles a MID within the same roster can still reuse the local principal because upstream
provides no durable person identifier beyond that MID.

**Only a well-formed 2xx list is ever trusted, and an unreadable response is never a denial.**
Unlike the retired pre-M7 client, this endpoint returns a roster rather than a verdict, so there is
no status that means "denied". Timeout, connection error, non-2xx, non-JSON, non-list, oversized,
too many rows and all-rows-unparseable are all `CheckinUnavailable` -> **503**. Reporting any of
them as "not checked in" would tell a person standing in the building that they are not in it.
An EMPTY roster is different and must stay different: nobody checked in is a normal Tuesday.

**A duplicated `mid` drops only that person.** Two rows claiming one identity make accountability
ambiguous, and picking either would be a guess about who is responsible for a tool. Denying the
whole building over one upstream duplicate is the wrong trade.

**Only lookup may use the cache.** `fetch_roster(cached=True)` exists for the lookup UI. Every surface
that relies on current roster eligibility — submit, checkout, return and check-in history —
must call `cached=False` because a cached copy can outlive a checkout. Call `client.fetch_roster`
through the module. View modules are imported lazily, so a module-level `from ... import fetch_roster`
freezes whichever object the attribute held at that moment.

**The lookup response is not a credential.** Submit re-resolves the `mid` against a fresh roster
AND re-matches the submitted name to it. Both halves must agree, or a caller could pair someone
else's mid — freely readable from the public roster — with their own name.

**The per-person (mid) budget is charged only AFTER the fresh roster matched the name.**
`CheckinMidThrottle`/`CheckinMidUploadThrottle` are charged by `checkin.throttles.charge_verified_mid`,
called from `principal.resolve_request_principal` and `checkin_submit.verify_and_resolve` between
`verification.verify` and principal resolution -- never by a view before verification. Every mid is
readable from the public roster, so a bucket charged on an unverified mid let anyone exhaust a named
person's budget from rotating IPs. What stands in front of the upstream call is each view's per-IP /
per-account throttle (DRF `initial()`), which must stay on every check-in surface.

**Replay is checked BEFORE the upstream call.** A retry of an already-accepted submission must
still return the original request after the person has checked out or while upstream is down.
The idempotency payload fingerprint MUST include the mid: two people sharing a display name would
otherwise produce identical fingerprints and one could receive the other's public token.

**Every makerspace in `checked_in` mode is bound to an upstream `spaceId`.** A roster endpoint
(the deployment's, or one several makerspaces share) carries no tenant, so without
`Makerspace.checkin_space_id` two makerspaces on it would admit exactly the same people. Entries whose
`spaceId` does not match are discarded.

**`apps/checkin/config.py::checkin_config(makerspace)` is the ONLY resolver of the roster URL, required
purpose and provider name.** Each field is the makerspace's own value when set, else the deployment
setting — except the provider name, which a makerspace with its own URL does not inherit from
`CHECKIN_PROVIDER_NAME` (host heuristic on its own URL instead). Every surface — lookup, submit,
self-checkout, machine-job requests, the bootstrap `checkin` block, `checkin_submit.snapshot`'s
`checkin_purpose`, `request_access.set_request_access` — asks it with the makerspace in hand. Never read
`settings.CHECKIN_*` directly in a request path again: that is how one tenant would quietly be
checked against another's roster. With no per-makerspace values it resolves to exactly the settings,
which is what keeps a single-roster deployment byte-for-byte unchanged.

**A makerspace's roster URL is attacker-influenced and goes through the outbound SSRF guard, twice.**
A Space Manager types it and the server fetches it. It is validated on save (console serializer,
`set_request_access --checkin-api-url`) AND at every fetch (`transport._guarded_body`) with
`integrations.webhook_validation.resolve_webhook_target` — https only, no credentials, every DNS answer
public (loopback, private, link-local incl. `169.254.169.254`, CGNAT `100.64.0.0/10`, reserved, multicast
refused) — and the connection is pinned to the vetted address so a second DNS answer cannot rebind it.
Redirects are never followed. Do not add a validator to the model field instead: `full_clean` callers
(tenant import, admin forms) would start doing DNS. The deployment `CHECKIN_API_URL` is
operator-controlled and keeps its original `requests` transport. Tenant migration RESETs all three
roster columns (with `public_request_mode` and `checkin_space_id`), so an imported URL never reaches
the fetch path without a target Space Manager re-entering it.

**The lookup cache is keyed by the resolved URL (a SHA-256 of it).** One key for every roster would
serve one makerspace's checked-in people to another makerspace's lookup.

**No roster is a 503, not a boot failure.** `apps.checkin.apps.validate_settings` checks only the
environment (positive `CHECKIN_TIMEOUT` always; non-blank `CHECKIN_REQUIRED_PURPOSE` when
`CHECKIN_API_URL` is set) and never queries. A `checked_in` makerspace whose roster resolves to nothing,
or whose purpose resolves blank, fails closed at request time with `checkin_unavailable` and the
"not set up for this makerspace" detail.

**Restriction stops new borrowing, not giving hardware back.** A RESTRICTED check-in principal or member
may still return their OWN public self-checkout loan (and obtain the return-evidence upload URL for it):
`identity.resolve_principal(..., allow_restricted=True)` and
`require_active_member_presence(..., allow_restricted=True)` are passed only by the self-checkout return
view and the evidence-URL view for `evidence_type="return"`. Checkout, issue evidence, borrow requests
and machine jobs stay refused. SUSPENDED and inactive accounts stay refused everywhere. The return keeps
every other rule unchanged: return photo, remark, loan ownership (`RequesterBlocked`), scans and the
`public_tool.returned` audit entry. A restricted MEMBER reaches this path through a **return-only
session** (below); self-checkout CHECKOUT re-checks standing on a locked row (below).

**A RESTRICTED member signs in to a return-only session (owner decision, 2026-11).** Password login,
the browser refresh and browser (web-delivery, member-surface) social/OIDC login admit a RESTRICTED
account that holds **no staff authority anywhere** (`restricted_session.holds_staff_authority`:
superuser/`is_staff`/staff role, any active membership with actions, org authority or governance).
SUSPENDED, inactive and tenant-dump accounts, RESTRICTED staff, native device grants and phone login keep
the old refusal. The session is confined centrally in `SpaceWorksJWTAuthentication`, keyed on the
account's **current** `access_status` read from the user row on every request -- not on a token claim --
so restricting a signed-in member narrows their live session at once and restoring them widens it
again. `restricted_session.RETURN_ONLY_ROUTES` (by URL name + method) is the whole allowlist: `auth-me`,
`auth-logout`, `hardware_requests:own-requests` (its `require_history_account(..., allow_restricted=True)`),
`public-tool-evidence-url` (the view still admits only `evidence_type="return"`), `public-tool-return`,
and `presence-start`/`-current`/`-end` (a member return requires an open presence session). A read of a
view whose `permission_classes` are all `AllowAny`, any claim-matrix `AnonymousRead` route, and
`auth-login` are served **anonymously** (the bearer ignored), so public pages keep working while signed
in. Every other route answers **403 `{"detail": "Account access is restricted.", "code":
"account_restricted"}`** before the view runs. Do not add a route to the allowlist that lets the member
borrow, submit, register, pay or change identity; each listed view must still enforce ownership itself.
`user_payload` carries `access_status` and `return_only`; the SPA's member area renders the
restricted landing (`RestrictedMemberArea`) on the `account_restricted` 403.

**Self-checkout CHECKOUT re-checks standing at checkout time.** The view guard
(`require_active_member_presence`, or check-in principal resolution) reads the account row on every
request, and `self_checkout_workflow.checkout_tool` repeats it after locking evidence and the makerspace:
`self_checkout_standing.require_borrowing_standing` locks the user row `FOR NO KEY UPDATE` and applies
`presence.guard.has_account_standing` (the same predicate the desk handout's
`require_eligible_borrower` uses), raising `RequesterBlocked` (403 `requester_blocked`). The lock orders
the checkout against a concurrent restriction (a single UPDATE of that row), so a loan is never written
for an account restricted before it committed. Returns use the return-standing guard. Access restoration
locks the affected makerspaces in primary-key order before locking the user and checking staff quotas.

**Principals are per-person, never the shared anonymous sentinel.** `CheckinIdentity` maps one
upstream mid to one walk-in `User`. This is not a preference — four mechanisms break without it:
`PublicToolLoan.requester` is a PROTECT FK, so one sentinel makes "who has this tool" unanswerable;
`self_checkout_workflow` refuses a return by a non-owner, so one sentinel lets anyone return or be
blamed for anyone's tool; printer staged files are owned by `actor.pk`; and `anonymous_requester_ids()`
deliberately excludes the sentinel from top-borrowers and accountability. Because that exclusion is
derived from `Makerspace.anonymous_requester_id` alone, a per-person principal falls outside it
automatically — reports and access restriction work with no change to either.

**The raw mid is stored encrypted, not merely hashed.** A one-way hash cannot be reversed, and a
person leaves the roster the moment they check out — so name and project would recover nothing and
an unreturned tool could never be chased. `CheckinIdentity.mid` is mapped PII; `mid_exact_hash` is
only the deterministic lookup key. Two conditional unique constraints cover the two modes, because
a deployment with `PII_ENCRYPTION_ENABLED=False` has no search-key generation and must still be
able to resolve one principal per person. **The hash is generation-bound, so it travels with a
search-key rotation like `EventRegistration.email_exact_hash` does**: `mid` is registered with
`index_kind="checkin_exact"`, which is what puts `CheckinIdentity` in `reindex_scoped_pii`, in the
backfill/decrypt filter maps and in `assert_ready`'s stale-generation refusal. Skip any one of those and
activating a new generation leaves old-generation hashes behind — `_find()` misses them, the
generation-scoped unique constraint permits the insert, and one person silently becomes two principals
with their loan history split between them.

**Audit metadata carries the policy, never the identity.** `request.submitted` records
`request_access="checked_in"` and nothing else from the check-in. The audit sanitizer only
recognises email/IP shapes, so a project name would sit in an append-only log forever and a stable
per-person fingerprint would make every request that person ever submits permanently linkable. The
detail lives on the purgeable request row.

**`checkin_purpose` stores the configured canonical literal (the makerspace's resolved purpose), never
the raw upstream string.** The
gate admits exactly one purpose, so the column carries no per-person information and stays outside
the PII fence. If the gate is ever relaxed to admit several purposes, it becomes per-person data
and must be mapped then.

**`User.external_checkin_user_id` is NOT the storage for this.** It survived the M7 retirement as a
plaintext, globally-unique column exposed through `admin_api/serializers_users.py`. It has no
makerspace scope and no timestamps, and putting the upstream member id in plaintext through a staff
serializer is exactly what the PII review rejected. Leave it alone.

**The roster's empty state is a JSON `null`.** The upstream answers `null`, not `[]`, while nobody is
checked in; `client._parse` reads exactly that as an empty roster. Every other non-array body still fails
closed with 503 (`tests/checkin/test_client_parsing.py`).

**On `checked_in` the roster is every public borrower's identity -- there is no account bypass.** An
anonymous visitor and a signed-in account (staff included, whatever their membership) are all matched
against the roster for borrow requests, self-checkout and print requests; a signed-in session never files a
public borrow request under the account (owner decision 2026-10-22). The desk copy mirrors this. Membership, waiver and presence wording appears only when the
`membership` module is on. Pinned by `tests/checkin/test_public_desk_contract.py` and
`frontend/src/features/inventory/PublicRequestHeader.test.ts`.

**The lookup fails closed with the submit's own refusal (2026-11).** `CheckinLookupView` answers the
borrow submit's exact 400 (`{"module": "request_workflow is disabled ..."}`) before any upstream fetch
when no consumer of a roster identity is on -- `request_workflow`, `machine_service`, `printing` or
`inventory.self_checkout`. Any one of them keeps it available (self-checkout and machine requests use the
same identity).

**A body shaped for the OTHER account-less mode is a typed 409 `request_mode_changed`**
(`checkin_submit.mode_changed_response`, borrow submit only): on `anyone`, a `checkin_mid` with no
`contact_email`; on `checked_in`, a `contact_email` with no `checkin_mid`. It exists for a form left open
while the operator switched modes. Deliberately narrow: a body carrying its own mode's identity field is
never matched, stray fields or not, so a correct submission cannot trip it. The public form shows the
detail with a Reload button.

**Direct handouts require presence only when membership is on.** `direct_loan_workflow.require_eligible_borrower`
applies the membership + waiver + presence check with `membership` installed and an active-account check
otherwise, matching the borrow-request split.

## Container / deployment invariants

**Every custom request header the SPA sends must be in `CORS_ALLOW_HEADERS`.** The supported split
deployment (SPA on Netlify, API on its own origin) sends every request cross-origin, so a header missing
from `backend/config/settings.py` `CORS_ALLOW_HEADERS` fails the browser preflight while same-origin
installs and the test suite keep passing. `Idempotency-Key` was missing until `0.8.5-main.11` and broke
every check-in and account-less borrow submit in production. Add the header in the same change that
first sends it; the operator check is the preflight `curl` in `docs/deploy-netlify.md`.

**`scripts/update.sh` refreshes `deploy/Caddyfile*` only when the installed file is unedited.**
`scripts/refresh-proxy-config.sh` replaces a file only if its sha256 is in `SHIPPED_PROXY_CONFIG_SHA256`
(every version a release shipped); an edited file is kept and the release copy is written beside it as
`<file>.release` with a warning. A change to either Caddyfile must therefore append its new digest to that
list (`backend/tests/test_proxy_config_refresh.py` fails until it does) and still needs an "Upgrade notes"
entry in `docs/self-hosting.md`, for customised hosts and for hosts whose installed updater predates the
refresh. `scripts/install-host-bundle.sh` must never copy the Caddyfiles itself.

**Only `deploy.yml` may target the production self-hosted runner; host tooling executes deployments.**
No other `.github/workflows` file may contain `self-hosted` or `spaceworks-prod`. `deploy.yml` has only
successful Continuous Release `workflow_run` completion on `main` and manual dispatch on `main` as
deployment paths; it must never gain PR or push triggers. The repository variable
`SPACEWORKS_DEPLOY_RUNNER == 'true'` gates the job, which has `permissions: {}`, serial concurrency,
no checkout, no `uses:` steps and no execution of checked-out repository code. Its update command invokes the
already installed `scripts/update.sh --no-module-changes` (never `--force`) with
`SPACEWORKS_DEPLOY_WAIT=1`. The install path comes from the runner's own `.env`, never workflow input.
Continuous Release has promoted latest before deployment starts; `update.sh` independently selects
the eligible GitHub release.

**Deployment verification must identify the release, not just a responding site.** A permissionless
hosted preparation job resolves the published SHA from the strict Continuous Release run title
`Release main@<40 lowercase hex characters>`; `workflow_run.head_sha` can name a different default-branch
revision. Manual main dispatch uses its own exact SHA. After the installed updater, the production job
may execute fixed, read-only verification commands: read the installed version marker, obtain the backend
container through the installed Compose wrapper, inspect its OCI revision label and probe loopback
readiness with `docker exec` against that same container. External commands and HTTP calls are bounded,
redirects and environment proxies are disabled for the probe, and container identity, marker and revision
are rechecked before reporting success. This also covers the updater's already-current fast path.
The verifier never installs tooling, executes a checked-out helper, forces a deployment or rolls back.

Frontend verification runs separately on a hosted runner and checks a small `deployment.json` document
against that same released SHA, rejecting redirects, SPA HTML fallbacks, oversized responses and stale
revisions. Netlify's `COMMIT_REF` is authoritative build metadata; an explicit
`SPACEWORKS_BUILD_REVISION` must be valid and agree when both are present. Local builds with neither
record `null`, never an invented revision. The endpoint exposes only the revision and is served with
`Cache-Control: no-store`. The report job distinguishes failed, skipped and unconfigured checks: it may
say the whole deployment is verified only when both configured checks succeeded. Verification records
observations at check time; a superseded run may fail revision matching without triggering a rollback.

**Fork PR approval is a human boundary, not runner isolation.** Public-repository fork workflows can
target a repository-level production runner once approved. Require approval for all outside
collaborators (`all_external_contributors`) and review workflow changes before approving. When `gh`
is available, the installer checks the policy and refuses an unsafe result unless
`SPACEWORKS_RUNNER_ACCEPT_RISK=1`; inability to query must still warn the owner to verify it. An
organization runner group restricted to `deploy.yml@main` is the stronger boundary and needs an org admin.

`scripts/install-deploy-runner.sh` runs as the current, non-root install owner on Linux x64/arm64 with
running systemd and sudo. It verifies the pinned v2.338.0 SHA-256 before extraction and never extracts
over an existing installation. Same-repository configured runners only refresh `SPACEWORKS_INSTALL_DIR`
and restart; service installation happens only when needed. Registration/removal tokens travel through
`ACTIONS_RUNNER_INPUT_TOKEN`, never argv, files or output. Setup prints instructions after startup and
does not mint or save a token. The earlier deployment receiver never shipped, so no installed host
needs receiver cleanup.

The curl installer pins `update.sh` to its staged release (`SPACEWORKS_PINNED_RELEASE`). Independently
of the trigger, updates take host locks, back up the database selected by the ops pointer, pre-pull,
preserve and restore producer proof, refresh trusted Compose records/producer capability, retire polling
and the update tombstone, and run migrations before application startup. Host-bundle adoption follows
the database backup. Rollback restarts application services with `--no-deps`, excluding `migrate`; it
does not reverse database migrations. `.spaceworks-layer` preserves the overlay for unattended updates.

**The H1 host marker is a process boundary, and PostgreSQL grants are a separate authority
boundary.** Every application-image start must enter through
`backend/scripts/spaceworks_entrypoint.py` with one explicit role: `backend`, `worker`, `beat`, `cron`,
`migrate`, or `management`. The root-owned, fsynced marker is mounted from the separate host-state
directory read-only; it must never live at another writable alias under `BACKUP_OPS_DIR`. Missing,
unreadable, malformed, unknown-version/state, or database-identity-mismatched markers refuse startup.
Candidate preparation/health markers must classify that identity as a non-routable sibling; all other
states require the active classification. Candidate capability decisions use the live topology proof below,
not the pointer string or marker database name by themselves.
Sibling allocation is a two-stage durable transition: the supervisor first invalidates every armed nonce
and fsyncs a `candidate-preparation` **intent** marker carrying operation identity but no database name or
OID; only then may it create and independently query the sibling. It invalidates every armed nonce again
before atomically replacing intent with the **bound** marker through file fsync, same-directory rename and
parent-directory fsync. An interrupted allocation always rewrites intent and requires a new proven-empty
sibling. A pre-existing database is never adopted because its name matches, including after a crash between
the bound rename and parent-directory fsync; a supervisor-owned sibling may be destroyed and recreated only
after its durable run-owner marker matches. Intent never waits, retries or upgrades at the consume seam.
The state matrix is exact: `normal` and `acknowledged-normal` admit all roles;
`candidate-preparation` admits only `migrate`; `candidate-health` lets only `backend` proceed to the
single-use capability seam; and `quarantined-after-cutover` admits only `backend`. Role refusal happens
before the capability socket is contacted.

**The consume-only Unix socket is the sole writable launch-capability channel.** The root supervisor derives
the complete record from the fsynced candidate-health marker and appends/fsyncs it in the private host
journal: restore ID, sibling name/OID, endpoint plus queried database UUID (and
`pg_control_system().system_identifier` when permitted), outer artifact digest, capture ID, a random nonce,
the allowed role and expiry. Neither that record nor its facts enter Compose environment or command
arguments, and the private journal/signing key are never mounted in an application container. The entrypoint
denies the role first, queries the live database identity, then submits exactly one `consume` request through
the root-owned socket. The server authenticates the local uid, re-reads marker and pointer generation, matches
every fact, appends/fsyncs `consumed`, and only then signs a short Ed25519 launch grant. The entrypoint verifies
that grant with the read-only public key and immediately `exec`s. A crash anywhere after consumption spends
the nonce; replacement requires explicit `rearm` under the host operation lock. Expiry, every marker or
pointer transition/rollback, and terminal operation invalidate all armed nonces before their effect. The
host may issue a launch grant only against a BOUND marker whose database identity is verified against the
container's live query; an intent or half-bound marker is an immediate refusal and cannot consume a nonce.
The identity is never inferred from the pointer, Compose environment or any container assertion. The
socket exposes no read/list/write-filesystem operation. This replaces—do not implement alongside it—Lane D's
superseded `capability.pending → capability.consumed` file-rename protocol.

**Host effects resume from one fsynced append-only run ledger under one host lock.** The supervisor acquires
`/var/lib/spaceworks/ops/operation.lock` before preflight on every new run and resume and retains the `flock`
until exit. The descriptor is close-on-exec and is never inherited by a Docker-launched process. Every effect
has an exact `{run_id, artifact_sha256, phase, state, attempt, started_at, finished_at, detail}` `begun` record
fsynced before it runs and a `done` record fsynced after it completes; resume selects the first phase without
`done`. An interrupted `database-restore` attempt can resume only against a different, proven-empty sibling.

**Lane D target restore is one ordered, fail-closed H1-supervised operation.** Static preflight is read-only
and independently proves artifact/build/schema/PostgreSQL/encryption/tenant facts, object capacity, approval
input, exact current/source/scratch/sibling identities, privilege probes, provider isolation, the complete
writer set and pointer CAS before allocation. It then persists the offline state, excludes every image
writer, obtains and re-reads any external scheduler's zero-active fence receipt, and only then allocates a
distinct empty non-routable sibling. Restore is exactly `pg_restore --exit-on-error --no-owner --no-acl`;
the child receives a scrubbed environment and a temporary mode-`0600` pgpass file, never a password in
argv, `PGPASSWORD`, the run ledger or the raised error;
the maintenance owner and narrow runtime grants are re-established before any Django target command.
Target state uses the distinct `target_import` recovery mode—never `enter_quarantine()`, because quarantine
invalidates imported passwords. Object writes are pre-ledgered as `created_by_this_run` or
`accepted_existing`; only the former may be rolled back. Activation order is immutable: verify, pointer CAS,
set NORMAL against the explicitly queried new identity and fsync away the host gate, start every writer and
prove its marker, then fsync the final ledger record while the supervisor still owns the lock. A completed
cutover on re-entry requires both the pointer tuple and target database marker to match its ledger record.
Missing recovery singleton rows and unknown recovery modes are routing-denied, never treated as NORMAL.

**Lane E compound cutover is a separate H1-supervised operation, never the legacy in-place restore.** The
coordinator reuses the side-effect-free import preflight, then proves the host-installed protocol/signer/
migration/script/exact-writer-set capability and refuses any topology without atomic rename or store-native CAS, a durable
generation, a queried database identity, the exact writer rollout, and a safe owned-or-supplied sibling
lifecycle. An externally authoritative `DATABASE_URL` is supported only through a provider adapter whose
control plane supplies the same journalled compare-and-swap. The H1 ledger begins before every target effect.
The readable main is restored to a non-routable sibling; `database_grants` recreates the maintenance/runtime
boundary before Django; signed reservation rows, database fences, sequence/catalog proofs and persistent
not-restored component rows are installed and verified before any pointer effect. Object outcomes are chosen
and fsynced in the ledger before their bytes are written.

The cutover record retains the old and new database URLs in its private mode-`0600` host ledger, the queried
sibling identity and ownership proof, grant state, pointer generations and every object outcome. These URLs
are never copied to argv, ordinary logs, exceptions or the database. The candidate backend consumes an H1b
single-use launch grant from a **BOUND** candidate-health marker and starts without the normal `migrate`
dependency. Its readiness probe must reproduce the exact reservation/fence/not-restored declarations. Only
then may `host_pointer` perform its fsynced atomic replacement. Explicit recovery acknowledgement is durable
before the supervisor changes the marker to `normal`; that marker transition is complete before backend,
worker, beat or cloud cron normal rollout. Rollback reverses the pointer first and the pre-journalled object
effects second, retains the candidate ownership proof in both cutover and rollback records, and refuses any
requested database destruction unless the live identity and run-owner proof match. An operator-supplied or
otherwise unowned database is never dropped automatically.

**Every legacy `scripts/restore.sh` `pg_restore --no-owner --no-acl` is followed immediately by shared
role/grant reprovisioning before the next Django command.** This includes failure rollback, interrupted-run
rollback, the temporary diff database and final replacement. The grant-only bootstrap derives the target
database path inside the privileged container, carries no password in argv or `PGPASSWORD`, and suppresses
driver exception detail so a credential-bearing DSN cannot reach host logs. The existing mode-`0600` pgpass
contract remains mandatory for the Lane D subprocess adapter.

**External schedulers participate through durable provider control-plane state.** The D7 adapter invokes
idempotent `stop`, `fence`, `status`, `restart` and `readiness` operations with exact run/database/generation
tuples. Fence must prove all catalogued jobs disabled and zero active work, and resume must re-read the same
receipt. Restart/readiness must prove the new generation and database marker, exact job set/cadence, and no
old-generation dispatch. Local container state, the host marker and assumed credential propagation are not
scheduler receipts; a timeout or tuple conflict leaves the restore resumable behind its gates.

**Cloud interpolation state is initialized once, not borrowed from later shells.**
`scripts/init-cloud-environment.py init-from-current-environment` captures every variable referenced by the
Cloud Compose file from that one invocation, refuses missing required values, atomically fsyncs the private
static file plus H1 pointer, records only names/value digests, and requires `docker compose config` under a
scrubbed environment to reproduce the committed database URL. Later production Compose calls remain behind
the committed wrapper and its static/topology digest checks.

**The database pointer and generation are one authority record.** Bundled and Cloud Compose use the single
root-owned `/var/lib/spaceworks/ops/database-pointer.env`, written by file fsync, atomic same-directory rename,
then parent-directory fsync. Cloud layers it after `/etc/spaceworks/cloud.env`; bundled layers it after the
installer's static `.env`. `scripts/spaceworks-compose.sh` is the only supported production Compose launcher:
it validates owner/mode, scheduler declaration and recorded configuration digests; refuses unregistered file
or env overlays; unsets inherited `DATABASE_URL` and `SPACEWORKS_DB_POINTER_GENERATION`; and supplies static
environment first and the pointer last. External orchestrators must instead keep URL plus monotonic generation
in one versioned secret/config object and use store-native compare-and-swap on the expected version. A stale
version, non-monotonic generation, missing durability, incomplete writer rollout or unsafe sibling lifecycle
is refused.

**Database identity is queried deployment state, never inferred from the pointer.** Migration 0021 seeds the
immutable singleton in the active database. The readable-main artifact projection deliberately deletes that
row under the immutable-delete GUC, so a restored sibling must receive one new
`{database_uuid, run_id, artifact_sha256, capture_id, created_at}` row after restore and before admission.
Connection host/port/database/TLS trust identity plus the queried UUID is authoritative. PostgreSQL's system
identifier is corroboration only; inability to call `pg_control_system()` falls back to the UUID rather than
dropping server identity. A pointer comparison without the singleton is always refused.

Bundled databases use distinct maintenance and runtime identities. The application runtime role is a
non-owner without superuser, role/database creation, replication, or row-security bypass authority.
Entering candidate preparation writes the restrictive marker first, then makes that role `NOLOGIN`,
terminates its sessions, and revokes table/sequence writes; the maintenance owner remains the only writer.
Candidate health establishes read-only grants before marker admission; quarantine changes the marker first
because it does not widen the admitted role set, then restores runtime writes; worker readmission happens
only after writable grants. This ordering and the grant
boundary cover raw SQL and `docker exec` paths that never execute the image entrypoint. A topology whose
provider cannot establish and probe this split is unsupported, not degraded to an advisory process check.

**Readiness remains reachable in quarantine and is bound to the host marker.** The readiness route is in
the recovery allowlist and verifies the live database name/OID, no pending Django migration, every declared
reservation row count/digest, every declared enabled database-fence definition, and every declared
not-restored row count/digest.
The `candidate-backend` recovery profile has no normal `migrate` dependency. Empty declarations are valid
before E9 creates those database objects; E9 must populate exact declarations before candidate cutover.
An external scheduler is outside the image/marker boundary, so its topology must declare either the same
host gate or durable provider-control-plane disablement unless the marker is `normal` or
`acknowledged-normal`. The topology
validator refuses an external scheduler declaring neither; Lane D additionally refuses to run external
mode without the provider callback adapter and its durable fence/status contract.

**Ordinary image processes run unprivileged.** `backend/Dockerfile` creates uid 10001 `app`, uses `COPY --chown`
(a later `chown -R /app` would duplicate the whole tree into a second layer) and drops `USER app`
before ENTRYPOINT/CMD. The only bundled overrides are the short-lived root
`orchestration-init`/`orchestration-ready` services: they run the fixed bootstrap entrypoint to provision
database grants and the root-owned marker, expose no network service, and carry no arbitrary application
command. Do not put migrations, Django management commands, or a shell into those privileged services.
Two paths must stay writable and owned by `app`: `STATIC_ROOT`
(`/app/staticfiles`, written by the boot-time `collectstatic`) and `/var/lib/celery`. In **dev** the
`./backend` bind mount is owned by the host user, and `makemigrations` has to write into it, so
`docker-compose.dev.yml` sets `user: "${DEV_UID:-1000}:${DEV_GID:-1000}"` on `backend` only —
worker/beat stay on the image uid because they only ever write to `/var/lib/celery`.

**Celery beat must be given an explicit `--schedule`.** It otherwise drops its shelve in the CWD:
under the dev bind mount that wrote a **root-owned `celerybeat-schedule` into the repo working tree**,
and post-hardening `/app` is not writable at all. Both the base and prod compose point it at the
`celerybeat_data` named volume so last-run timestamps survive a restart (otherwise every periodic task
re-fires on boot).

**Never split a shell command across lines in a YAML folded scalar (`>`).** A more-indented line keeps
its newline instead of folding to a space, and a newline inside `sh -c` terminates the command. Splitting
gunicorn's flags one-per-line made it run bare — silently falling back to its **127.0.0.1** default while
each flag became a failing command. The killer detail: the healthcheck probes `localhost`, so the
container reported **healthy** while nginx got connection-refused and every request 502'd. Keep the whole
invocation on one line. A healthcheck that probes localhost cannot detect a localhost-only bind.

**`mc cors set` is unusable — CORS lives on the MinIO server.** Modern `mc` sends S3 XML and rejects the
JSON the compose file used to write ("decoding xml: EOF", exit 1). Because `backend` has
`depends_on: createbuckets: service_completed_successfully`, that exit-1 left backend and frontend stuck
in `Created` — **`setup.sh` could never bring the app up**. Origins are now set with
`MINIO_API_CORS_ALLOW_ORIGIN` (comma-separated) on the `minio` service, fed by `MINIO_CORS_ALLOWED_ORIGINS`;
`createbuckets` provisions buckets/policies only and runs under `set -e`. The old
`MINIO_CORS_ALLOWED_ORIGINS_JSON` is gone from compose, both installers and the docs.

**Browser-facing storage URLs must name the real host, never `localhost`.**
`AWS_S3_PUBLIC_ENDPOINT_URL` / `PUBLIC_IMAGE_BASE_URL` are baked into presigned evidence upload/view URLs
and every public image `src`. The compose default (`http://localhost:9000`) makes a deployment work only
from the server console and show broken images to everyone else, so `setup.sh` writes both
from the answered web address. The compose default is kept (not made `:?` required) so existing
deployments don't hard-break on upgrade.

**`.dockerignore` patterns are root-anchored.** A bare `__pycache__`/`*.pyc` does not match nested
directories — every `apps/*/__pycache__` was shipping inside the image. Nested patterns need `**/`.

**Production compose defaults that are not optional:** ordinary long-running services carry
`restart: unless-stopped` (via the `x-restart` anchor) or the stack does not survive a host reboot, and a
capped `json-file` `logging` block (via `x-logging`) or container logs fill the host disk. Third-party
images are pinned to a verified release tag — **verify a tag actually resolves before pinning it**
(`minio/mc` release tags do not match the epoch in the image's `release` label).

**MinIO object-storage image repositories are configurable.** `MINIO_IMAGE` / `MC_IMAGE` take
repository names only (optional registry port, no `:tag` or `@digest`); tags belong in `*_IMAGE_TAG`.
Defaults are `pgsty/silo` + `pgsty/mc` because MinIO removed its community images. Any replacement
must keep `sh` + `curl` in the server image (healthcheck), `sh` + `mc` in the client image
(`createbuckets`), and accept the `server /data --console-address` argv. This rules out distroless
variants and Chainguard images. `backend/tests/test_object_storage_images.py` guards the defaults;
adopting new Compose files on an existing host requires rerunning `bash scripts/init-host-orchestration.sh`.

**GHCR retention must protect the whole OCI graph, and must fail closed.** `docker/build-push-action`
leaves provenance attestations on by default, so every published tag is an OCI **index** whose
platform manifest and attestation manifest are separate, **untagged** GHCR package versions. A
retention rule that keeps versions by tag alone therefore deletes exactly those children and leaves
every tag dangling — `docker pull` then fails with `manifest unknown` for every tag while the tag
list still looks healthy, so the registry appears fine until someone installs. This happened: it is
why `scripts/ghcr-retention.py` exists and why the decision is digest-based. Two rules follow.
**First, a kept root protects its children**: discover them with
`docker buildx imagetools inspect --raw <image>@<digest>` and retain every digest in
`.manifests[]`. **Second, discovery failure vetoes deletion for that entire package** — treating an
inspection error as "this index has no children" reproduces the outage precisely, so the veto is not
caution, it is the invariant. The cleanup step is `continue-on-error: true`, which means a broken
implementation that silently stops deleting is invisible in CI; the fixture-driven tests in
`backend/tests/test_ghcr_retention.py` are the only thing that can catch it, and they cover both
directions — children survive, and genuinely stale versions are still deleted. `release.yml` runs
`scripts/verify-release-images.sh` after cleanup so a release that orphaned its own images fails at
the release rather than at the next person's install.

**Every public application proxy denies `/api/v1/internal/*` with 403.** `deploy/Caddyfile`, `deploy/Caddyfile.saas`
and `frontend/nginx.conf` each carry the deny; infrastructure callers (Caddy's `on_demand_tls` ask) reach the
backend on its private `backend:8000` address, never through a public site. `deploy/Caddyfile` once proxied all
of `/api/*` without it, exposing the internal routes on TLS-mode self-hosts only. A new proxy config needs the
same deny; `backend/tests/test_proxy_internal_route_deny.py` guards every `deploy/Caddyfile*` and the nginx config.

**Readiness is an internal probe; liveness is public.** `/api/v1/health/readiness/` keeps one strict
`200`/`503` contract for every caller — the Compose healthchecks, `scripts/update.sh` (including its
rollback wait), `setup.sh` and the H1 candidate backend all depend on the status code alone, always from
`localhost:8000` inside the backend container. Only a direct, unproxied caller (no `X-Forwarded-For`,
`X-Real-IP` or `Forwarded` header, loopback/private `REMOTE_ADDR`; see `operations.views_health`) receives
the failure reason and archive-custody counts. Every other caller gets `status` only and the `readiness`
throttle scope (`THROTTLE_READINESS`). The bundled Caddyfiles and the frontend nginx deny the route with
403, guarded by the same test file. `/api/v1/health/` is the cheap public liveness route and touches no
database. Never move a deployment probe onto a public URL.

**A non-DEBUG process refuses a placeholder or short `SECRET_KEY`.** System check `accounts.E001`
(`apps/accounts/checks.py`) is an Error, not Django's deploy-only W009, so `migrate` fails before a release
with a known key starts and `update.sh` rolls back. Placeholders are the repository's example values and
anything containing `change-me`/`changeme`/`replace-with`/`insecure`; the floor is 32 characters and 5
distinct characters. The dev overlay therefore runs `migrate` with `DEBUG=True`, matching `backend`.

**First-run setup ships no credential.** `setup_instance` refuses to create a superadmin without
`--password` or `SETUP_SUPERADMIN_PASSWORD`, before any write. `must_change_password` remains the gate for
temporary passwords from a staff reset or superadmin recovery.
