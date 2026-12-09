"""Final phase of check-upgrade-from-main.sh, run with the CURRENT code."""
import json, os, runpy
h = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "common.py"))
from apps.makerspaces.models import Makerspace
from apps.operations.views_dashboard_counts import build_dashboard

with open(os.environ["UPGRADE_SNAPSHOT_FILE"], encoding="utf-8") as snapshot:
    before = json.load(snapshot)
after = h["snapshot"]()
failures = list(h["invariant_violations"]())
for section in ("spaces", "products", "requests", "assets", "payments"):
    if before[section] != after[section]:
        if isinstance(before[section], dict):
            keys = sorted(set(before[section]) | set(after[section]), key=str)
            diff = {k: (before[section].get(k), after[section].get(k)) for k in keys
                    if before[section].get(k) != after[section].get(k)}
        else:
            diff = (before[section], after[section])
        failures.append(f"{section} changed by the upgrade: {diff}")
for slug, (modules, mode, binding, public) in h["SPACES"].items():
    row = after["spaces"].get(slug, {})
    expected = {"modules": sorted(modules), "mode": mode, "checkin_space_id": binding, "public_inventory": public}
    if {k: row.get(k) for k in expected} != expected:
        failures.append(f"{slug} is not the live row after the upgrade: {row}")
if after["spaces"].get("tinkerspace-kochi", {}).get("policy") != "checked_in":
    failures.append("Kochi no longer runs the checked_in policy")
if after["payments"]:
    failures.append(f"the upgrade created {after['payments']} Payment row(s)")
if h["cnc_name"]() != "CNC Router":
    failures.append(f"cnc_router is named {h['cnc_name']()!r}, expected 'CNC Router'")
kochi = Makerspace.objects.get(slug="tinkerspace-kochi")
dashboard = build_dashboard(kochi)
if dashboard.get("pending_requests") != 0:
    failures.append(f"dashboard pending_requests={dashboard.get('pending_requests')}, expected 0")
if "pending_payments" in dashboard:
    failures.append("dashboard shows pending_payments on payments-off Kochi")
if failures:
    raise SystemExit("\n".join(failures))
h["verify_backfill_cases"](kochi)
print(f"OK: {len(after['products'])} products satisfy the invariant; {len(after['requests'])} requests, "
      f"{len(after['assets'])} units, 3 spaces' modules/policy unchanged; no payments; CNC Router unchanged.")
