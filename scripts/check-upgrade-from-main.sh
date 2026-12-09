#!/usr/bin/env bash
# check-upgrade-from-main.sh -- prove the CURRENT checkout upgrades a database written by
# the live `origin/main` deployment, shaped like the live TinkerSpace server, without
# touching stock, request state, module sets or money.
#
# What it does (the same order the host updater uses: old code wrote the data, new code
# migrates it):
#   1. `git worktree add` a detached checkout of MAIN_REF (default origin/main) at
#      <repo>/.upgrade-check-main/ -- ignored by .gitignore, removed on exit unless --keep.
#   2. Drops and re-creates the scratch database UPGRADE_DB (default `upgrade_check`) on
#      the Postgres the runner container reaches. Never the dev DB, never `cand`.
#   3. With MAIN's code: `migrate`, then seeds the live shape -- `tinkerspace-kochi`
#      (`checked_in` bound to upstream space 1, the 22 live modules, public inventory on),
#      `tinkerspace-calicut` (account required, Kochi's set minus maintenance plus
#      payments), the hidden `tinkerspace-test` (Kochi's set, public inventory off,
#      account required); UPGRADE_PRODUCTS (default 900) Kochi products of which 2 are
#      archived and 1 is individually tracked with one available unit; three accepted,
#      one cancelled and one rejected check-in request on non-archived quantity items;
#      no payments; the built-in machine type `cnc_router` named "CNC Router" as main's
#      migration 0027 leaves it. Records a snapshot of all of it.
#      (scripts/upgrade_check/seed.py; snapshot + invariant in common.py, smoke in verify.py.)
#   4. With the CURRENT checkout: `migrate`.
#   5. With MAIN's code and the migrated database: check column defaults and deferred
#      constraints by writing through MAIN's ORM.
#      The synthetic writes are discarded so the upgrade snapshot remains comparable.
#   6. With the CURRENT checkout: `check`, `makemigrations --check --dry-run`,
#      no unapplied migrations, then a Django shell smoke: the stock invariant for EVERY
#      product (total == sum of buckets, nothing negative, unit rows back the individual
#      counts), the snapshot unchanged (products, requests, units, each space's modules,
#      policy and binding), no Payment row created, `cnc_router` still named "CNC Router".
#   7. Commit candidate-written compatibility scenarios in the scratch DB. Run MAIN's
#      services against them, retain their writes, then migrate again and verify with
#      CURRENT. Cases cover procurement, direct-loan units, refunds, list-selected
#      containers and event station credentials.
# (Not pytest: pytest builds its own database; this exercises main-written data.)
#
# Requirements: bash (Git Bash on Windows is fine), git, docker, and the running dev
# runner container RUNNER (default `swfix-runner`, image `spaceworks-backend`) with this
# repo bind-mounted at CONTAINER_REPO (default /workspace) and Postgres reachable as
# DB_HOST (default `db`) with the owner role `makerspace:makerspace` (it needs CREATEDB).
# Both code versions run in that one container, so main's code runs on the CURRENT
# image's dependencies; an import error in phase 3 naming a package means main and the
# image disagree on requirements, not that the upgrade fails. Needs ~1 GB free RAM.
#
# Usage:  scripts/check-upgrade-from-main.sh [--keep] [--fetch]
#   --keep    keep the worktree (the database is always kept until the next run)
#   --fetch   `git fetch origin main` first (default: use the local origin/main ref)
# Env:    MAIN_REF RUNNER CONTAINER_REPO DB_HOST UPGRADE_DB UPGRADE_PRODUCTS
#         SKIP_MAKEMIGRATIONS_CHECK=1  (another agent's uncommitted model edit in flight)
# Exit:   0 upgrade is clean; non-zero with the failing phase named on stderr.
set -euo pipefail
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
# Docker needs container paths left alone, but Git for Windows needs its usual MSYS path
# conversion to find the repository, so git runs with the two switches removed.
git() { env -u MSYS_NO_PATHCONV -u MSYS2_ARG_CONV_EXCL git "$@"; }

KEEP=0
FETCH=0
for arg in "$@"; do
  case "$arg" in
    --keep) KEEP=1 ;;
    --fetch) FETCH=1 ;;
    -h|--help) sed -n '2,/^set -euo pipefail/{ /^set -euo pipefail/d; p; }' "$0"; exit 0 ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MAIN_REF="${MAIN_REF:-origin/main}"
RUNNER="${RUNNER:-swfix-runner}"
CONTAINER_REPO="${CONTAINER_REPO:-/workspace}"
DB_HOST="${DB_HOST:-db}"
UPGRADE_DB="${UPGRADE_DB:-upgrade_check}"
UPGRADE_PRODUCTS="${UPGRADE_PRODUCTS:-900}"
WT_HOST="$REPO_ROOT/.upgrade-check-main"
WT_CONTAINER="$CONTAINER_REPO/.upgrade-check-main"
# The Python helpers live beside this script and are used from the CURRENT checkout in all
# phases, so the snapshot main records and the one the upgraded code reads are computed
# by the same lines (each puts its working directory -- that phase's backend -- first).
HELPERS_CONTAINER="$CONTAINER_REPO/scripts/upgrade_check"
OWNER_URL="postgres://makerspace:makerspace@$DB_HOST:5432"
DB_URL="$OWNER_URL/$UPGRADE_DB"

phase() { printf '\n==> %s\n' "$*"; }
fail() { printf 'UPGRADE CHECK FAILED: %s\n' "$*" >&2; exit 1; }

case "$UPGRADE_DB" in
  makerspace_manager|cand|postgres|template0|template1|test_*) fail "refusing to drop database '$UPGRADE_DB'" ;;
esac
[[ "$UPGRADE_DB" =~ ^[a-z_][a-z0-9_]*$ ]] || fail "UPGRADE_DB must be a plain lower-case identifier"
[[ "$UPGRADE_PRODUCTS" =~ ^[0-9]+$ && "$UPGRADE_PRODUCTS" -ge 10 ]] || fail "UPGRADE_PRODUCTS must be a number >= 10"

cleanup() {
  if [[ "$KEEP" == 0 ]]; then
    git -C "$REPO_ROOT" worktree remove --force "$WT_HOST" >/dev/null 2>&1 || rm -rf "$WT_HOST"
    git -C "$REPO_ROOT" worktree prune >/dev/null 2>&1 || true
  fi
}

phase "Preflight"
[[ "$(docker inspect -f '{{.State.Running}}' "$RUNNER" 2>/dev/null)" == "true" ]] \
  || fail "container '$RUNNER' is not running"
if [[ "$FETCH" == 1 ]]; then git -C "$REPO_ROOT" fetch origin main; fi
MAIN_SHA="$(git -C "$REPO_ROOT" rev-parse --verify "$MAIN_REF^{commit}")" || fail "cannot resolve $MAIN_REF"
echo "main ref:  $MAIN_REF = $MAIN_SHA"
echo "current:   $(git -C "$REPO_ROOT" rev-parse HEAD) + working tree ($(git -C "$REPO_ROOT" status --porcelain | wc -l | tr -d ' ') changed paths)"

phase "Worktree of $MAIN_REF at $WT_HOST"
git -C "$REPO_ROOT" worktree remove --force "$WT_HOST" >/dev/null 2>&1 || rm -rf "$WT_HOST"
git -C "$REPO_ROOT" worktree prune
git -C "$REPO_ROOT" worktree add --detach "$WT_HOST" "$MAIN_SHA" >/dev/null
trap cleanup EXIT
docker exec "$RUNNER" test -f "$WT_CONTAINER/backend/manage.py" \
  || fail "$RUNNER does not see $WT_CONTAINER (is the repo bind-mounted at $CONTAINER_REPO?)"
docker exec "$RUNNER" test -f "$HELPERS_CONTAINER/seed.py" || fail "$RUNNER does not see $HELPERS_CONTAINER"

# One key for all phases: rows main encrypts must stay readable by the current code.
ENC_KEY="$(docker exec "$RUNNER" python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"

# CHECKIN_API_URL: like the live host, the deployment names the roster (Kochi's
# `checked_in` cannot be selected without one). Nothing here ever fetches it.
run_in() {  # run_in <container dir> <command...>
  local dir="$1"; shift
  docker exec -w "$dir" \
    -e DATABASE_URL="$DB_URL" -e API_CLIENT_ENC_KEY="$ENC_KEY" \
    -e DJANGO_SETTINGS_MODULE=config.settings -e PYTHONDONTWRITEBYTECODE=1 \
    -e CELERY_TASK_ALWAYS_EAGER=true -e CHECKIN_API_URL=https://checkin.example.invalid/api/roster \
    -e UPGRADE_PRODUCTS="$UPGRADE_PRODUCTS" -e UPGRADE_SNAPSHOT_FILE="$WT_CONTAINER/upgrade-snapshot.json" \
    "$RUNNER" "$@"
}

# --- phases ---------------------------------------------------------------------------
phase "Fresh database '$UPGRADE_DB'"
docker exec "$RUNNER" psql "$OWNER_URL/postgres" -v ON_ERROR_STOP=1 -q \
  -c "DROP DATABASE IF EXISTS \"$UPGRADE_DB\" WITH (FORCE)" -c "CREATE DATABASE \"$UPGRADE_DB\"" \
  || fail "could not (re)create $UPGRADE_DB as the owner role"

phase "MAIN ($MAIN_SHA): migrate"
run_in "$WT_CONTAINER/backend" python manage.py migrate --noinput >/dev/null || fail "main's migrate"
phase "MAIN: seed the live TinkerSpace shape (Kochi, Calicut, test)"
SEED_OUT="$(run_in "$WT_CONTAINER/backend" python "$HELPERS_CONTAINER/seed.py")" || { echo "$SEED_OUT" >&2; fail "seeding with main's code"; }
grep -v '^SNAPSHOT=' <<<"$SEED_OUT" || true
# The snapshot covers every product, far past the Windows command-line limit, so it travels
# as a file inside the (git-ignored, removed-on-exit) worktree rather than an env var.
sed -n 's/^SNAPSHOT=//p' <<<"$SEED_OUT" > "$WT_HOST/upgrade-snapshot.json"
[[ -s "$WT_HOST/upgrade-snapshot.json" ]] || fail "seed produced no snapshot"

phase "CURRENT: migrate (the upgrade)"
run_in "$CONTAINER_REPO/backend" python manage.py migrate --noinput || fail "current migrate on main's data"
phase "MAIN: rehearse rollback writes against the upgraded schema"
run_in "$WT_CONTAINER/backend" python "$HELPERS_CONTAINER/rollback.py" || fail "main's ORM writes after the upgrade"
phase "CURRENT: check / pending migrations"
run_in "$CONTAINER_REPO/backend" python manage.py check || fail "manage.py check"
MIGRATION_PLAN="$(run_in "$CONTAINER_REPO/backend" python manage.py showmigrations --plan)" \
  || fail "showmigrations --plan"
if grep -F '[ ]' <<<"$MIGRATION_PLAN"; then
  fail "migrations left unapplied"
fi
if [[ "${SKIP_MAKEMIGRATIONS_CHECK:-0}" != 1 ]]; then
  run_in "$CONTAINER_REPO/backend" python manage.py makemigrations --check --dry-run \
    || fail "model changes without a migration (set SKIP_MAKEMIGRATIONS_CHECK=1 to skip)"
fi
phase "CURRENT: invariant + snapshot + live-shape smoke"
run_in "$CONTAINER_REPO/backend" python "$HELPERS_CONTAINER/verify.py" || fail "post-upgrade smoke"

phase "CURRENT: write retained rollback scenarios"
run_in "$CONTAINER_REPO/backend" python "$HELPERS_CONTAINER/roundtrip.py" seed || fail "writing candidate rollback scenarios"
phase "MAIN: read and act on candidate rows with the upgraded schema"
run_in "$WT_CONTAINER/backend" python "$HELPERS_CONTAINER/roundtrip.py" main || fail "1.0.0 handling of candidate-written rows"
phase "CURRENT: re-upgrade with MAIN's writes retained"
run_in "$CONTAINER_REPO/backend" python manage.py migrate --noinput || fail "current migrate after 1.0.0 handled candidate rows"
run_in "$CONTAINER_REPO/backend" python "$HELPERS_CONTAINER/roundtrip.py" reupgrade || fail "post-rollback reconciliation"

phase "Upgrade from $MAIN_REF is clean (database '$UPGRADE_DB' kept for inspection)"
