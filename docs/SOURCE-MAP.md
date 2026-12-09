# SpaceWorks source map

> **This is the file-layout half of `CLAUDE.md` / `AGENTS.md`.** It was split out when that file crossed
> the harness's memory-file size limit; nothing was dropped in the move. It has no `AGENTS.md`-style twin —
> both names of that document point at this one path, so edit it in place.
>
> Paths drift. If this disagrees with the tree, the tree wins — fix this file in the same commit.

## Current source map (real paths)

- `.github/workflows/deploy.yml` — the only workflow allowed to target the production self-hosted runner;
  follows successful Continuous Release on `main`, or manual dispatch on `main`, without checking out code.
- `scripts/install-deploy-runner.sh` — pinned, checksum-verified Actions runner installer/remover for
  the current install owner on Linux/systemd; deployments run through installed `scripts/update.sh`.
  `scripts/setup-deploy-runner.sh` prints registration instructions after guided setup starts the stack.
  `retire-update-polling.sh` removes legacy polling; `retire-update-tombstone.sh` removes only the
  deleted `updates` token from `TOMBSTONED_APPS`. `env-file.sh` and `host-image.sh` resolve settings/repository.
- `docker-compose.prod.yml`, `docker/compose.tls.yml`, `docker/compose.saas.yml` — bundled production
  stack and TLS/SaaS overlays; deployment triggers run on the host through the Actions runner.
  `scripts/spaceworks-compose.sh` reads `.spaceworks-layer` for the persistent overlay selection.

- `backend/config/` — Django project (`settings.py`, `urls.py`, wsgi/asgi). All API routes under `/api/`.
  `config/admin_access.py` holds the `/control/` gating, CSP middleware, and the hidden-scope drift-guard
  registries (`NESTED_MAKERSPACE_LOOKUPS`, `GLOBAL_ADMIN_MODELS`). `config/admin_audit.py` is the
  `AdminAuditMixin` that writes `control.object_*` audit rows (changed field names, never values) for raw
  `/control/` edits; `config/admin_source_gate.py` gates `/control/` writes, custom views included.
  `config/unfold.py` is the Unfold theme/branding; `config/unfold_navigation.py` is the task-grouped
  `/control/` sidebar — one entry per registered admin, enforced by `tests/test_admin_navigation.py`.
- `backend/apps/accounts/` — custom `User` model (`AUTH_USER_MODEL`), browser JWT auth, attested device
  grants/rotating refresh families, Google/Apple social identities + nonce/JWKS verification, and the
  Auth & RBAC module: thin `rbac.py` import surface/coordinator over `rbac_actions.py`,
  `rbac_memberships.py`, `rbac_organizations.py`, and `rbac_superadmin.py` (`can(...)`, action-based
  `actions_for_membership`/`makerspaces_for_action`/`scope_by_action`, makerspace scoping, superadmin
  hide/archive exclusion). `checks.py` holds system check `accounts.E001` (placeholder/short
  `SECRET_KEY` with `DEBUG=False`).
  `claim_transition_gate.py` admits the identity's complete membership makerspace set in order
  before identity row locks and refuses scope growth. Native password and bound OIDC adapters
  retain that admission through their transition commits.
  `services_staff_context.py` adds minimal trusted-browser staff discovery to validated
  password/social issuance and authenticated `/auth/me`; member/native/claim issuers omit it.
- `backend/apps/makerspaces/` — `Makerspace` model (tenant root; unique `slug`; `frontend_domain`, module
  flags, `resource_limit_overrides`, `archived_at`, `superadmin_access_enabled`), bootstrap views, dynamic
  CORS, module guards, `module_registry.py` (canonical module definitions — all module lists derive from
  it), `platform.py` (origin helpers), `limits.py` (fair-use quotas), `lifecycle.py` (archive/purge barrel
  over `lifecycle_archive.py`, `lifecycle_purge.py` and `lifecycle_storage.py`).
  `membership_rejoin.py` owns invitation acceptance (`require_invitation_claimed`), staff-revoked rejoin
  and join-while-invited refusal; `views_member_verifications.py` is the delegated verifier queue.
  `purge_intent.py`/`purge_locks.py` own irreversible intent and the dedicated source/host boundary;
  `purge_object_closure.py`/`purge_storage.py` own exact namespace and version cleanup.
  `models_purge_receipt.py`, `purge_receipts.py` and `admin_purge_receipts.py` retain immutable
  deployment-only locators and explicitly authorized retry after graph removal (never scheduled).
  `models_module_purge_receipt.py` and `module_purge_{graph,sites,namespaces,accounting,references}.py`
  freeze module cleanup authority; `module_purge_receipts.py` owns byte-first intent/retry and atomic
  graph settlement. `admin_module_purge_receipts.py` exposes its explicit CSRF-protected retry.
  Unreleased procurement quota settlement freezes only proven local receipt charges, revalidates
  their immutable audit events after strict byte cleanup, and commits each release with the graph
  checkpoint; legacy receipts keep their previous snapshot shape and receive no invented credit.
  `origin_scope.py` (browser origin→tenant guard; the route registry is `origin_scope_routes.py` +
  `origin_scope_model_lookups.py` — `origin_scope_routes.py` also holds the body-scoped QR sets,
  `BODY_TARGET_ROUTES` (body `makerspace_id`) and `QR_PAYLOAD_ROUTES` (the payload's `QrCode` row)), `guards.py` (`require_module*`; `require_module_locked_for_all` for a
  mutation spanning makerspaces), `provisioning.py`/`hosting.py`, `secrets.py`. The
  `Makerspace` row itself lives in `models_makerspace.py` with two behaviour-only mixins carrying **no field
  definitions** (so neither needs a migration): `models_makerspace_secrets.py` (encrypted integration
  credentials) and `models_makerspace_lifecycle.py` (`save()`/`clean()` — the one chokepoint that reconciles
  `public_request_mode` against the `membership` module). Both mixins and `models_makerspace.py` take their
  shared helpers from the neutral `models_common.py` (key/code generators, `normalize_frontend_domain`,
  `presence_presets`) rather than from the `models.py` barrel, so each submodule stays safe to import first;
  the barrel re-exports them because migrations serialize field defaults as `apps.makerspaces.models.<name>`.
- `backend/apps/organizations/` — `Organization` (platform entity, creatable before any makerspace, NOT a
  module_registry key), its opt-in public profile and cross-makerspace event catalogue,
  `OrganizationMakerspace` (the many-to-many link, at most one `owner` per space),
  `OrganizationMembership` (org-level makerspace grants plus separate organization-governance actions),
  and digest-only single-use `OrganizationInvitation` grants. Organization profile/member governance
  lives in `governance.py` + `services_profiles.py`/`services_invitations.py`; makerspace authority is
  resolved through `accounts/rbac.py` with its organization layer in `accounts/rbac_organizations.py`,
  never mirrored into `MakerspaceMembership`; `accounts/org_payload.py` projects it into the auth payload.
  `models.py` is the schema source of truth; `governance.py` owns the fixed organization-only action
  vocabulary, `access.py` the visible/locked authorization queries, and the two `services_*` modules the
  transactional audited profile and invitation mutations. `public_catalog.py` is the canonical public
  organization-event queryset; `urls_public.py` withdraws that separable events route when `apps.events`
  is tombstoned, while `urls_admin.py` and the corresponding `views_*`/`serializers_*` expose governance.
- `backend/apps/apiclients/` — `ApiClient` (client_id + Fernet-encrypted HMAC secret), `ApiKeyRequest`, and
  `scope_registry.py`/`scope_registry_routes.py` — the single source of truth for which protected route each
  scope authorizes, keyed on the versioned `view_name`. `checks.py` is the deployment-time guard that a
  widened `HMAC_PROTECTED_PATH_PREFIXES` has no unregistered routes. Verification itself lives in
  `apps/inventory/middleware.py`. `origin_validation.py` is the shared exact-origin boundary, and
  `ApiClientImportApproval` plus the import-provenance/delivery fields are Lane D's append-only,
  artifact-bound API-client reset record. `telemetry.py` uses unique Redis draining buckets, retries
  detached observations after failure, and persists only monotonic last-seen values; this best-effort
  signal is separate from the durable audit trail.
- `backend/apps/audit/` — append-only `AuditLog` + `audit.record(...)` (Postgres-trigger immutable), with
  signing/batch models in `models_signing.py`, verification phases behind the `integrity.py` barrel, and
  object-store/HTTP collector protocols behind the `anchors.py` barrel.
- `backend/apps/evidence/` — immutable evidence photos, S3 storage helpers, signed upload/view URLs gated by
  per-makerspace `UPLOAD_EVIDENCE` + active status.
  `retention_models.py` owns the optional per-makerspace `EvidenceRetentionPolicy` override and per-photo
  `EvidenceObjectRetentionState`, re-exported by
  `models.py`; both use normal primary keys plus unique one-to-ones so they can travel through tenant
  migration. `retention_policy.py` is the single source of truth for the effective window and candidate/
  preview query. `services_retention.py` owns the bounded idempotent sweep: it observes deployment recovery
  and each tenant source gate, removes both final and staging bytes, credits confirmed storage and audits a
  terminal expired state without mutating the `EvidencePhoto` row. `sweep_evidence_retention()` is the
  single sweep entry point, `tasks.py` is its Celery/scheduled-task adapter, and `views_retention.py` exposes
  the policy and preview API. `report_expiry.py` shares terminal expiry aggregation between compliance
  reports and rollup snapshots; old rollup reads overlay retained expiry without rewriting history.
- `backend/apps/checkin/` — the upstream check-in roster: `config.py` (`checkin_config(makerspace)`,
  the ONLY resolver of roster URL/purpose/provider: the makerspace's own value, else the deployment
  setting), `transport.py` (body fetch: the deployment URL via `requests`, a makerspace URL through the
  `integrations.webhook_validation` SSRF guard on a pinned connection), `client.py` (per-URL cached
  `fetch_roster` and fail-closed parse), `settings_service.py` (the console Check-in card's read,
  write and test-connection; mode changes go through `request_access.set_request_access`; HTTP surface
  in `admin_api/views_checkin_settings.py`, UI in `features/staff/MakerspaceCheckinSettings.tsx`),
  `matching.py` (normalised-exact name matching), `eligibility.py` (the purpose/project
  gate), `identity.py` + `models.py` (`CheckinIdentity`, one walk-in principal per upstream mid),
  `verification.py` (fresh verification and roster binding), `views.py` (public name lookup),
  `history_views.py` (public recent hardware history, with a locked policy and roster-binding recheck
  and read-only identity resolution),
  `errors.py` (the shared `denied()`/503 shapes both `verification` and `identity` raise),
  `throttles.py` (lookup, mid-keyed and dedicated history budgets).
  **Reinstated** after the M7 retirement; see **Check-in gated requests** in `docs/INVARIANTS.md`.
- `backend/apps/boxes/` — `contents.py` shares tenant-scoped container traversal and unsupported nested/
  individual-stock eligibility between lending and scanner previews; containers remain optional.
  `QrCode`/`Box` payloads, immutable `BoxScan`/`QrScanEvent`, `qr_render.py`
  (namespaced standalone SVG shared by QR-print + batch ZIP), QR rebind. `api_views_qr.py` holds the
  create/resolve/scan routes, whose tenant-origin target comes from the body (see `origin_scope_routes.py`).
  `qr_admission.py` shares sorted source-write/transaction admission and fresh actor/QR identity checks;
  `admin_qr_lifecycle.py` owns `QrLifecycleMixin` effective native selections, actions and commit-spanning
  admission, plus `QrRebindAdminForm` target validation. `admin_lifecycle.py` owns `BoxLifecycleMixin`
  source/Maker admission around native change forms and actual deletion collectors.
  `admin_forms.py` owns `BoxAdminForm` fresh-row, tenant and parent validation before native saves.
  Camera scanner at `frontend/src/components/ui/QrScanner.tsx` (native `BarcodeDetector` + `zxing-wasm` fallback).
- `backend/apps/admin_api/` — staff REST surface: makerspaces, inventory CRUD + per-makerspace category CRUD
  (`EDIT_INVENTORY`), bulk import (`bulk_import_rows.py` owns per-row validation, including the create-row
  refusals preview and apply share), staff/membership + role management, user restrict/restore, API-client
  issuance (`api_client_views.py`) and access requests (`api_key_request_views.py`), audit reads, warranty,
  email-log, notification-recipient, FabLab report views.
- `backend/apps/operations/` — open operations/reporting: health (public liveness, internal-only readiness detail in
  `views_health.py`), stock transfers (intra + true
  cross-makerspace), stocktake, adjustments, ledger, `report_registry.py` + `report_scope.py` + `reports_*`
  (`report_applicability.py` decides whether a report applies to a space's module set)
  builders, CSV/XLSX exports, container APIs, QR print batches (`qr_zip.py`), dashboard, accountability.
  `QrPrintBatchItemSerializer` keeps historical item snapshots while returning null for a live QR now
  owned by another makerspace. `qr_zip.py` exports only current batch-local QR labels; partial batches
  omit moved codes and empty output returns validation failure, adapted to messages by native admin.
  `views.py`/`services.py` are thin re-export barrels over `views_*`/`services_*`; `serializers.py`
  re-exports the stocktake serializers from `serializers_stocktake.py`. `stocktake_authority.py` is the one
  approve/apply rule (any `manage_makerspace` holder, the one who completed the count included), enforced
  inside the locked services so `/control/`
  obeys it too and surfaced to the console as the serializer's `can_approve`/`can_apply`.
  `services_stocktake_workflow._locked_session` is the one stocktake lock helper (makerspace row and its
  `stocktake` module gate first, then the session); `services_qr_assets.generate_assets_with_qr` re-checks
  `asset_units` the same way, so both gates also bind `/control/`.
- `backend/apps/accounts/request_history.py` — shared real-account and browser-origin admission for
  private request lists. `hardware_requests/own_request_history.py` and
  `machines/own_request_history.py` own paginated public-allowlist projections. Hardware also serves
  `?view=recent` with owned private tokens and per-status counts. Machine ownership
  uses `member`, never legacy staff `requester`. `machines/service_notifications.py` owns generic
  machine channel fan-out; printer routing stays exclusive in `service_emails.py`.
- `backend/apps/integrations/` — Telegram/email/Slack/Mattermost/native-push delivery, encrypted FCM/APNs
  credentials + device registrations, `dispatch_email` choke point + `EmailLog` outbox + Celery task,
  webhook (auth via `X-Telegram-Bot-Api-Secret-Token` vs `TELEGRAM_WEBHOOK_SECRET`, fail-closed),
  `PlatformEmailSettings`, `DailyEmailCounter`, staff-notification recipient matrix. `telegram_errors.py` maps
  Bot API failures to readable reasons; `integration_settings_validation.py` validates tokens/chat ids and
  refuses secret saves without `API_CLIENT_ENC_KEY` (503). The per-makerspace email test-send is
  `admin_api/views_email_test.py`.
- `backend/apps/updates/` — retired: only the `PlatformUpdateSettings` model and its migration
  remain, for one release (rollback and compound-backup table classification). No surfaces.
- `backend/apps/backup/` — deployment backup + restore (Phase 5A/Lane E). `outer_manifest.py` owns the
  signed readable manifest, `artifact_ledger.py` + `models_artifact_ledger.py` own durable component and
  recipient custody, `activation.py` owns the access-switch/activation transition, and
  `artifact_protocol.py`/`promotion.py`/`reconciliation.py` own staged upload and the single availability
  transaction. `services.py` is the stable barrel over archive/access/lease/run lifecycle modules;
  `models_runs.py` + `runs.py` own scheduled-run cohort and coverage proofs, while `services_runs.py`
  orchestrates their serialized builds. `archive_metadata.py` owns stable build/settings manifest facts;
  `backup_control_preflight.py` remains the E9b restore validator behind the `restore_preflight.py`
  compatibility surface. Archive builder, `restore_diff`, the global quarantine
  `middleware.py` + `route_policy.py`, `recovery.py`, `object_restore.py`,
  `operation_lock.py`, and the privileged host scripts (`scripts/restore.sh`, `scripts/import-backup.sh`)
  keep recovery orchestration on the host. Project JWT classes (`accounts/tokens.py`, `token_guard.py`) stamp
  `auth_generation`. `custody.py` is the makerspace-first/recipient-PK serialization boundary;
  `tenant_exit_custody.py` derives Lane D's independent tenant-only floor, while
  `tenant_exit_custody_alarms.py` reuses the decision-19b recipient selectors and parameterized durable
  dispatcher for its retryable outbox. The `host_*` modules own H1's marker, consume-only capability socket,
  signed grant, run ledger, supervisor and atomic pointer; `database_grants.py` is its independent
  PostgreSQL role boundary. `cloud_environment.py` captures host-rendered Cloud Compose interpolation into
  durable static configuration without consulting later ambient shells; only the root-only
  `scripts/init-cloud-environment.py` renderer invokes Compose. `errors.py` owns `BackupBuildError`
  (settings-free so the root producer-capability installer can import it), and `recipient_selection.py`
  re-exports it. `producer_capability.py` owns host-installed producer-proof admission;
  `migration_fingerprint.py` owns its settings-free installed migration-package fingerprint.
  `runtime_image_identity.py` owns settings-free FULL OCI admission; `full_capture.py` freezes that
  digest before source identity/dump capture, and `archive_payload.py` consumes the frozen value.
  Host-only `scripts/provision-runtime-image.py` inspects the selected backend's actual RepoDigest
  and atomically updates private dotenv bytes. `scripts/setup-host-orchestration.sh` shares provisioning
  and trusted Compose record refresh between setup/init and updater rollback without reissuing proofs.
- `backend/apps/data_export/` — Space-Manager data export (Phase 4). Per-fidelity (`REDACTED`/`PORTABLE`)
  disposition registry over models, fields, datasets, traversals and the global-user reference closure, with
  **drift guards that refuse an unclassified model or field**. Its `guards._equal(subject, declared,
  actual)` is called with the *scanned* set passed as `declared`, so `extra=` in a failure means **scanned
  but not registered** — read the signature before deciding which side to fix. `references.py` re-exports
  `JSON_FIELDS` from `references_json_fields.py`; a new JSON column missing from that set is invisible to
  the export and tenant-migration passes. `lifecycle.py` owns job claim/finalize/failure, deadline
  recovery and byte-first expiry cleanup; `object_lock.py` serializes archive upload/deletion through
  a dedicated lock-only PostgreSQL connection, outside application row-lock transactions.
- `backend/apps/tenant_migration/` — per-makerspace migration, managed → self-host (Phase 5B), in
  `SEPARABLE_APPS`. `source_gate.py` + `gate_locks.py`/`gate_runtime.py`/`gate_policy.py`/`middleware.py`/
  `task_gate.py` (the write-drain lock protocol and its AST coverage guards in `source_gate_guards.py`);
  `source_gate_api_owned_http_guards.py` verifies the eight QR API owners, runtime validation and
  retained writer boundary; `source_gate_api_owned_bindings.py` checks their URLs, barrels, consumed
  POST bindings and tenant-admission chain against the supplied source tree;
  `gate_locks.py`/`gate_runtime.py` also retain the operator-only exclusive boundary for
  `makerspaces/management/commands/recompute_storage.py`, whose final counter SET and commit use that
  same backend after fresh admission; `source_gate_module_guards.py` guards this command explicitly;
  `archive_envelope.py` + `object_export.py` (streamed into `age`); `admission.py` (the source-superadmin
  closure approval); `materialization.py` + `raw_repository.py` + `row_planning.py`/`row_dispositions.py`
  (one-shot insertion); `target_projection.py` + `unique_values.py` + `closure_references.py`;
  `tenant_dump_model_catalog.py` + `tenant_dump_field_snapshot.py` +
  `tenant_dump_authority.py`/`tenant_dump_catalog.py` (Lane D's deny-by-default source catalog), and
  `tenant_dump_source_projection.py` (single-makerspace raw rows plus decision-22 grant closure);
  `tenant_dump_builder.py` (Lane D's migrated scratch → verified custom-dump orchestrator), with
  `tenant_dump_database.py`, `tenant_dump_graph.py`, `tenant_dump_raw.py`, `tenant_dump_sql.py` and
  `tenant_dump_verification.py` owning run-scoped databases, actual-row FK ordering/nullable cycles,
  reviewed raw columns, fence/closure SQL and restored-candidate verification respectively;
  `tenant_dump_sequences.py` owns Lane D's exact empty/non-empty sequence state;
  `tenant_dump_machine_types.py` resolves only fingerprint-identical global built-ins, while
  `tenant_dump_objects.py` packages immutable staged object bytes without live-storage reads;
  `tenant_dump_capture.py` + `tenant_dump_capture_database.py` freeze the full exported-snapshot database
  and exact object bytes before `source_gate_release.py` performs the fenced `copy_capture` release;
  `tenant_dump_staging.py` + `tenant_dump_database_cleanup.py` own marker-guarded crash cleanup;
  `tenant_dump_cleanup.py` retries refused unpublished-object deletion from its durable capture-row key;
  `tenant_dump_derivation.py` derives and seals output only from that capture;
  `tenant_dump_pii.py` binds raw mapped-column mode findings and ciphertext AAD identities;
  `tenant_dump_key_inventory.py` freezes and exact-set checks source-broker key facts, while
  `tenant_dump_dek_protocol.py`/`tenant_dump_dek_helper.py`/`tenant_dump_deks.py` keep plaintext DEKs inside
  the bounded child operation and emit only the tenant-recipient ciphertext;
  `tenant_dump_recipients.py` keeps `outer_recipients` and `tenant_dek_recipients` distinct, and
  `tenant_dump_envelope.py` owns the declared key-member presence/absence ledger plus streaming outer seal;
  `tenant_dump_target.py` binds D5's pre-destructive identity proof to reconstruction, with
  `tenant_dump_target_identities.py` enforcing read-only mode-0600 tenant mounts,
  `tenant_dump_target_protocol.py`/`tenant_dump_target_helper.py`/`tenant_dump_target_deks.py` owning the
  key-free parent plus bounded target decrypt/rewrap child, and `tenant_dump_target_readiness.py` rebuilding
  target search derivations and authenticated readiness; `tenant_dump_target_custody.py` re-proves carried
  recipient public metadata and independently derives Part A versus Lane D custody and decision-19b routing;
  `tenant_dump_manifest.py` and `tenant_dump_lineage.py` bind D4 custody facts and parent/policy digests;
  `tenant_dump_publication.py` owns recipient revalidation, refusal cleanup and the atomic
  pending-to-published/download transition; `tenant_dump_audit_anchors.py` supplies the fail-closed
  external-anchor absence proof;
  `tenant_restore_orchestrator.py` is the D7 §5.4 ordered target-restore spine over H1;
  `tenant_restore_{artifact_admission,inner_admission,client_admission}.py` authenticate the selected
  artifact/projection and exact optional client reset. `tenant_restore_dump_snapshot.py` binds the
  authenticated dump digest to the private file actually consumed by the restore adapter;
  `tenant_restore_activation.py` owns crash-safe pointer/marker re-entry and writer restart, with
  `tenant_restore_preflight.py`, `tenant_restore_database*.py`, `tenant_restore_sibling.py`,
  `tenant_restore_pgpass.py`, `tenant_restore_pointer.py` and `tenant_restore_scheduler.py` owning
  topology/privilege/lifecycle/credential-minimization/CAS/callback refusal boundaries;
  `tenant_restore_target_state.py`, `tenant_restore_objects.py`, `tenant_restore_api_clients.py`,
  `tenant_restore_superadmin.py` and `host_credential_delivery.py` own target-import gating, pre-ledgered
  object effects, approved authority reset and durable one-time credential delivery;
  `verification.py` (pre-commit), audit-reference domains behind the `audit_references.py` barrel, and
  `target_cutover.py` (pre-activation + `IMPORTING → ACTIVE`);
  `receipts.py`/`receipt_crypto.py`/`cutover.py` (signed single-use handoff); `views_*.py` (superadmin REST).
- `backend/apps/inventory/` — `item_codes.py` (**the only place** item codes are formed and letters
  issued: `<prefix>-<category code>-<letter>`, letters from `Category.code_sequence` under a row lock,
  never reused; the prefix rule is `apps/makerspaces/item_code_prefix.py`), `categories.py` (the ten
  standard categories, mirrored in `frontend/src/features/staff/panels/categoryStandard.ts`),
  `InventoryProduct`/`InventoryAsset`, `availability.py` (**the only place**
  available/reserved/issued/damaged/lost counts change: `reserve_for_request`, `issue_items`/`return_items`,
  `issue_available`/`return_to_available`, `consume_available`; row-locked, never-below-zero,
  `InsufficientStock`), `public_availability.py`, allowlist-only public serializers/views,
  `public_image_storage.py`, `seed_demo`. `availability_tracking.change_tracking_mode` is the **only** way
  `tracking_mode` changes (empty product only; `TrackingModeChangeRefused` -> 409 `tracking_mode_locked`),
  used by product PATCH, bulk-import update and asset generation; `AVAILABILITY_OWNED_FIELDS` are read-only
  on the `/control/` change form. `public_image_attach.finalize_product_image` is the one inventory image
  attach pipeline (ownership, key-in-use, finalize, Pillow sniff) for the image endpoint and bulk import.
- `backend/apps/hardware_requests/` — Hardware Request Workflow: `HardwareRequest`/`HardwareRequestItem`,
  `HardwareRequestItemAsset` through-model, immutable `ReturnEvent`/`RequesterAccountability`,
  `PublicToolLoan`, `PublicProblemReport`. `workflow.py` is the **single source of truth** for state
  transitions (atomic + row-locked + audited; also `assign_box`/`issue_request`/`return_items`);
  `cancellation_workflow.py` owns staff `accepted → cancelled` through the workflow barrel, with the
  PII fence before the request lock and box detachment through `handover_workflow` before product locks.
  `box_holding.py` is the one-request-per-box rule's source of truth (which statuses hold a box, and the
  holder lookup `assign_box` refuses on and the container list reports as `held_by_request_id`).
  `inventory/availability_reservations.py` proves exact pooled attribution and releases only that request's
  accepted reservation; ambiguity refuses without repairs. The protected reason is separate from audit
  presence metadata; existing closed actor/time derive the cancellation timeline.
  `public_return_validation.py` validates public return admission and the complete unresolved backing
  ledger before stock settlement; reviewed returns reject requests backed by public/direct loans.
  `permissions.py`, `exceptions.py` (workflow→HTTP map + `ErrorSerializer._EXCEPTION_MAP`),
  `notifications.py` (Telegram seam), public submit/verify/status views, `send_return_reminders` command.
  `handover_issue_helpers.py` validates actual issue quantities, releases and broken dispositions;
  `handover_boxes.py` owns assignment revisions and the locked container check. Both reviewed issue
  URLs route through `handover_workflow.py`. `self_checkout_admission.py` contains locked policy and
  roster checks, with check-in principal resolution in `checkin/principal.py`.
  `request_submission.py` owns locked admission and replay for reviewed submissions.
  `return_workflow.py` and `return_helpers.py` validate container and asset return capture sources.
  Inventory operations in `operations/views_problem_reports.py` expose open reports and settlement
  under `EDIT_INVENTORY`. Reporting analytics keep their own gates.
  `recent_by_status.py` selects the newest requests per status for check-in and signed-in history,
  with optional totals. `migrations/0027_checkin_roster_binding.py` adds and backfills recorded
  roster bindings, and `management/commands/clear_checkin_roster_binding.py` clears bindings for a
  makerspace after an unaudited deployment roster change.
  `serializers.py` is a thin re-export **barrel** over `serializers_public.py` (the public submit/status
  surface) and `serializers_admin.py` (staff review/issue/return) — add a public-facing field to the former
  only, since everything in it is reachable without staff authority.
- `backend/apps/payments/` — immutable multi-subject Payment authority, per-space raw credentials + managed
  Stripe Connect resolution, checkout/webhook settlement, reconciliation, native PaymentSheet intents.
  `currency_rules.py` holds explicit published provider currency data and ledger-compatible unit rules;
  `amounts.py` converts and validates exact minor units and fees against immutable Payment snapshots.
  `offline_payments.py` is the ONLY way to raise a charge with no online provider configured (counter
  settlement): `services.create_payment` resolves a payment source and raises `PaymentsUnavailable` when
  there is none, so it cannot serve that case. Both re-check the `payments` module under the makerspace
  lock first (`availability.new_charges_allowed_locked`). Everything still lands on one `Payment` row — the legacy
  `MachineServiceRequest.payment_*` columns stay read-only historic.
  `refunds.py` is the ONLY money step for a cancelled booking/registration (cancel a pending charge, or
  mark a paid one refund-owed) and the "Mark refunded" bookkeeping; it never calls a provider.
- `backend/apps/printing/` — **TOMBSTONED** (Project B): only an `AppConfig` and an empty `models.py`, kept
  in `INSTALLED_APPS` so its historical migrations remain installed. 3D printing is now a `MachineType`
  inside `apps/machines/` — look there, not here.
- `backend/apps/roadmap/` — **TOMBSTONED**: `RoadmapItem` retained for migration history only. No URLs,
  serializers, admin surface or frontend; `tests/roadmap/test_removed_surfaces.py` asserts they stay removed.
- `backend/apps/machines/` — machine registry and service workflows. Machine-role authorization keeps a
  thin `role_scope.py` import surface over `role_scope_resolution.py` (including the identity-sensitive
  `EXEMPT`/`NOTHING` sentinels), `role_scope_grants.py`, and `role_scope_queries.py`; scope mutations remain
  in `role_scope_services.py`. `service_public_queue.py` owns explicit idempotent public-printer
  queue setup; `admin_api/views_machine_printer_queue.py` exposes its scoped GET/POST for deliberate
  creation/reactivation. `public_service_catalog.py` owns shared published-type and compatible public
  pool eligibility. `public_service_queue.py` owns deterministic first-authorized-POST setup and
  attachment queue pinning; inactive-only setup returns 409. `public_service_intake.py` routes typed
  proposals through the existing workflow and file finalizer, leaving machine assignment to staff,
  and returns PII-free token lifecycle status. `public_service_legacy.py` retains machine-id intake
  with the printer module gate. All submissions share `service_workflow_helpers.py`'s locking order:
  PII fence, makerspace `NO KEY UPDATE`, then queue or machine (and legacy bucket), with ownership
  rechecked under locks. `public_service_serializers.py` and `views_public_service_types.py` expose
  the safe paginated catalog/upload/status contracts; `views_public_service.py` accepts either
  type or legacy machine id. Public machine summaries expose type id for grouping, never machine id.
  `type_settings.py` is the only place a type's metering unit,
  booking flag and consumables flag are read: it resolves a global built-in's per-makerspace overrides
  (nullable columns on `MakerspaceMachineTypePricing`), and `type_settings_service.py` writes them.
  `usage_totals.py` owns recorded machine-hour projections for the registry, public machine pages and
  general operations reports. It combines terminal service actual minutes and independent manual
  hours without counting a service-linked ledger entry twice; callers retain their existing scope.
- `backend/apps/events/` — the separable events module. `models.py` is the stable explicit re-export barrel
  over `models_event.py`, `models_registration.py`, `models_attendance.py`, `models_feedback.py`,
  `models_certificates.py`, `models_series.py`, `models_calendar.py`, `models_collaborators.py` and
  `organizer_models.py`; those focused files are the schema sources for events/occurrences, approval and
  waitlist registrations, immutable check-in history and PIN credentials, feedback, certificate artifacts,
  recurring series, member feed credentials, makerspace collaboration and organization attribution.
  `services.py` remains the audited transactional boundary for one-off event and registration mutations,
  delegating lifecycle and registration-state transitions to `services_lifecycle.py`,
  `services_registration.py` and `services_registration_state.py`. The other `services_*` modules own the
  corresponding series/recurrence/collaboration, calendar/feed, badge, check-in/offline-sync/station,
  feedback/certificate, image and organizer workflows; `certificate_cleanup.py` removes only
  never-activated revoked artifacts under the tenant write boundary. Certificate state transitions are
  enforced both by model validation and the database trigger in migration0022; `urls_admin.py`, `urls_member.py`, `urls_public.py`
  and `urls_station.py` divide the staff, authenticated-member, public and anonymous-station surfaces.
- `backend/apps/procurement/admin_forms.py` — `ToBuyItemAdminForm` applies canonical machine-type
  access and provenance validation to native creation/edits without changing the item's existing tenant/kind.
- `backend/apps/warranty/admin_forms.py` — `WarrantyAdminForm` validates native creation against the
  admitted tenant and locked concrete host; `admitted_add_tenant`, `lock_makerspace`, `lock_host` and
  `check_admission` share fresh actor, hidden-space, module and source-write checks with native updates.
- `backend/apps/warranty/`, `apps/maintenance/`, `apps/events/`, `apps/bookings/`, `apps/forms_schema/`,
  `apps/encryption/`, `apps/procurement/`, `apps/notifications/`, `apps/operations/report_registry.py` — the
  remaining FabLab + governance modules.
- `frontend/src/features/staff/panels/machine/ConsumablePoolList.tsx` renders stock controls;
  `MachineTypeConsumables.tsx` reuses the canonical pool query in authorized machine drawers.
  `PublicPrinterQueueSetup.tsx` exposes explicit queue enablement on the printer type's console.
  `staff/machineTypeRoutes.ts` distinguishes ID-authoritative equipment and `/queue` routes;
  `shell/useMachineTypeNavLinks.ts` shares the scoped type cache for equipment/requests navigation.
  `MachinesPanel.tsx` preserves service drafts while selecting one console for Requests (or the
  printer's manual-only equipment view when `printing` is off);
  `MachineTypePage.tsx` renders equipment/stock. `ServiceQueue.tsx` owns refresh presentation and
  active-idle start selection. `ServiceRequestDetails.tsx` renders job context and owns guarded,
  on-demand private file reads through the existing staff URL endpoint.
- `backend/apps/inventory/availability_manual_adjustments.py` — locked manual-quantity guard;
  `availability.py` explicitly re-exports it alongside asset-backed quantity primitives.
- `backend/apps/object_publication.py` — bounded single-read snapshots and conditional final PUT,
  shared by the seven non-evidence upload flows. `object_storage_lifecycle.py` owns dedicated
  tenant storage advisory exclusion through metadata commit and synchronous cleanup.
  `object_storage_references.py` refuses cleanup of any current canonical/coordination reference;
  `object_storage_admin.py` acquires ownership before inherited Django admin transactions.
- `backend/apps/document_storage_charge.py` / `document_storage_quota.py` (unreleased) — immutable
  local provenance for actual finite managed warranty/receipt charges and serialized one-shot release.
  Document delete signals require a successful nonempty data-version deletion snapshot and no live
  reference before release. Failed/empty/marker-only deletion and legacy, foreign or source-prefixed
  provenance grant no invented credit. `recompute_storage` preserves valid live proof amounts;
  legacy/unproven rows retain HEAD-only accounting. Module procurement purge freezes managed proven
  obligations and settles them with its graph checkpoint; context drift refuses unpaid settlement.
  No automatic callback retry queue or new command; operators reconcile ordinary deletion failures
  with the existing command, after resolving any unfinished purge. Self-host/unlimited and billing are unchanged.
- `backend/tests/` — pytest behavior tests (external behavior, not implementation).
- `frontend/src/features/inventory/` — public catalog/detail/self-checkout + `ProductCard`/
  `AvailabilityBadge`. `PublicBorrowRequest`/`PublicBorrowRequestForm` own the scoped request draft,
  body-bound retry key and completion. `CheckinRequestHistory.tsx` fetches recent requests on demand
  after name confirmation and discards the summary when the visit context changes.
  `usePublicToolOperation` shares checkout/return admission;
  `PublicSelfCheckoutView` owns a scoped scan/evidence view. `PublicEvidenceUpload` fences all upload
  stages and callbacks by the current identity/action. `frontend/src/features/staff/` — staff console panels (`panels/UsersInvitations.tsx` for staff invitations
  when membership is off, `MakerspaceEmailTestSettings.tsx`, `panels/machine/useConsoleModule.ts` for module
  state on machine screens; public desk tabs in `features/inventory/RequestDeskTabs.tsx`); grouped nav via
  `staffAccess.ts` `TAB_GROUPS`, which does sidebar grouping AND permission derivation (**not**
  `StaffApp.tsx`; module gating and routing are the separate `staffTabs.ts`); capabilities from
  action-based `staffAccess.ts`; payment reconciliation and platform credential panels.
  `useStaffSession.ts` verifies identity separately from allowed-makerspace loading;
  `StaffPlatformPage.tsx` opens global `/admin/platform` using trusted staff context,
  with shared `PlatformSettingsPanels.tsx` and API-authorized `MakerspaceChoices.tsx`.
  `features/staff/settings/settingsRegistry.tsx` is the single list of makerspace Settings cards and links
  (group, search keywords, gate); `MakerspaceSettingsPanel.tsx` only renders it as group tabs plus search,
  with `?group=`/`?section=` in the URL. A new settings card is added there, gated exactly as it renders.
  `frontend/src/features/auth/` + `members/MemberAuthPanel.tsx` — provider-config-driven social/member auth.
  `frontend/src/features/account/ChangePasswordForm.tsx` — the one self-service change-password form, shared
  by the staff `ChangePasswordGate`, the staff `AccountDialog` (opened from the username in `StaffHeader`)
  and the member area's `MemberAccountSection`; it stores the re-issued access token the endpoint returns.
  Role-assignment ceiling for role selects: `staff/panels/rolesApi.ts` `assignableRolesFor`.
  `frontend/src/features/requests/` owns account and saved-capability history, with bounded verified
  browser storage, explicit shared-browser reveal and request-specific quantities.
  `RecentRequestGroups.tsx` renders check-in and signed-in hardware summaries. `OwnRequests.tsx`
  offers the full paginated hardware list, and `SavedRequests.tsx` groups saved links after reveal.
  `members/MemberAreaTabs.tsx` mounts Requests only while selected;
  member accounts can remain off for the dedicated public page. `apiSession.ts` publishes a
  nonsecret observable revision so logout immediately removes stale private views.
  `frontend/src/features/machineService/` owns the shared public type selector, job form, uploads
  and token status; `printing/PublicPrintRequestPage.tsx` keeps `/print` links working through that
  same page. Printer fields and file widgets remain shared in `features/printing/`.
  `frontend/src/features/printing|bookings|forms|...` — feature slices. `frontend/src/lib/`,
  `components/ui/`, `types/`, `generated/api.ts`. `lib/api.ts` is a thin **re-export barrel** (explicit
  named re-exports, never `export *`) over `apiConfig` / `apiTypes` / `apiErrors` / `apiSession` /
  `apiRequests`; ~164 files import from `lib/api`, so add a symbol to a submodule AND the barrel. The
  in-memory access token, runtime publishable key, tenant key cache and auth-expired listeners live in
  `apiSession.ts` alone — duplicating that state across submodules would silently break auth.
  Session generations fence old request/refresh completions; the shared JSON/blob transports own
  bounded recovery and tenant key selection. `IntegrationHealthDestinations.tsx` renders typed room
  diagnostics inside the staff integration-health panel.
- `frontend/src/index.css` is the theme entry point: it imports the Space Works Design System submodule
  (`frontend/vendor/spaceworks-design-system`, v2.6.0) — `tokens/tokens.css` for the `--color-*` palette,
  fonts and motion tokens (the backend contrast guard reads that file), plus the DS collapse, skeleton and
  sidebar-indicator motion templates — then the app's own layers: `styles/roles.css` the `--sw-*` app roles,
  `styles/type.css` the type scale, `styles/components.css` the shared `desk-*` / `chip` / `status-box` /
  `blueprint-*` classes, `styles/controls.css` form controls, `styles/chrome.css` overlay geometry and
  `styles/motion.css` overlay/menu/page motion. `components/SpaceWorksLogo.tsx` imports the DS logo SVGs
  from the submodule. Summary in `/DESIGN.md`. `components/ui/` holds the Radix + lucide
  primitives (all exported from `components/ui/index.ts`); `lib/cn.ts` is the class-merge helper; the
  toast provider is mounted in `main.tsx`. Dialogs (`Modal`/`Dialog`, `ConfirmDialog`, `DetailDrawer`,
  scanners) stay on the `dialogFocus` stack rather than Radix Dialog, so there is one stacking system.
  Design provenance is recorded in `docs/design-provenance.md`.
- `frontend/src/features/events/` — the standalone anonymous PIN-station route. Its
  `EventCheckInStationPage.tsx` exchanges the event-scoped PIN, then reuses the offline roster/sync API,
  IndexedDB state and operator UI owned by `features/staff/eventCheckInOfflineApi.ts`,
  `eventCheckInOfflineStore.ts` and `OfflineCheckInOperator.tsx`.
- `frontend/src/features/organizations/` — public organization presentation and invitation redemption:
  `PublicOrganizationPage.tsx` renders the public profile and paginated cross-makerspace event catalogue,
  `OrganizationInvitationRedeemPage.tsx` binds a single-use invitation after member sign-in, and
  `publicOrganizationsApi.ts` owns their TanStack Query keys and public API calls. It also holds the
  staff console's cross-makerspace **Organization** page (`StaffOrganizationPage.tsx` at
  `/admin/organization`, offered only when the auth payload's `organizations` is non-empty) with its
  profile, invitations, members and organized-events cards and `organizationConsoleApi.ts` (keys under
  `["organizations"]`). The event-organizer picker stays under `frontend/src/features/staff/`.
