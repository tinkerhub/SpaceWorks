"""Shared by both phases of check-upgrade-from-main.sh: the live shape, snapshot, invariant.

Run with the phase's `backend/` as the working directory; that tree's `apps` is imported.
"""
import json, os, sys
_here = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [os.getcwd()] + [p for p in sys.path if os.path.abspath(p or ".") != _here]
import django
django.setup()
from collections import Counter
from apps.hardware_requests.models import HardwareRequest
from apps.inventory.models import InventoryAsset, InventoryProduct, TrackingMode
from apps.machines.models import MachineType
from apps.makerspaces.models import Makerspace
from apps.makerspaces.request_access import effective_policy
from apps.payments.models import Payment

BUCKETS = ("available_quantity", "reserved_quantity", "issued_quantity",
           "damaged_quantity", "lost_quantity", "needs_fix_quantity")
KOCHI = frozenset({
    "asset_units", "bulk_import", "containers", "email", "evidence_uploads", "guest_handover",
    "machine_service", "machines", "maintenance", "notifications", "printing", "procurement",
    "public_inventory", "qr_management", "qr_print_batches", "reports", "request_workflow",
    "scanner", "staff_admin", "stock_transfers", "stocktake", "telegram",
})
# slug -> (modules, stored mode, check-in binding, public inventory): the live rows.
SPACES = {
    "tinkerspace-kochi": (KOCHI, "checked_in", 1, True),
    "tinkerspace-calicut": ((KOCHI - {"maintenance"}) | {"payments"}, "disabled", None, True),
    "tinkerspace-test": (KOCHI, "disabled", None, False),
}


def cnc_name():
    return MachineType.objects.get(makerspace__isnull=True, slug="cnc_router").name


def snapshot():
    return {
        "spaces": {
            s.slug: {"modules": sorted(s.enabled_modules or []), "stored_as": type(s.enabled_modules).__name__,
                     "mode": s.public_request_mode, "policy": effective_policy(s),
                     "checkin_space_id": s.checkin_space_id, "public_inventory": s.public_inventory_enabled}
            for s in Makerspace.objects.order_by("slug")
        },
        "products": {
            str(p.pk): {**{f: getattr(p, f) for f in ("total_quantity", *BUCKETS)},
                        "tracking_mode": p.tracking_mode, "is_archived": p.is_archived}
            for p in InventoryProduct.objects.order_by("pk")
        },
        "requests": {str(r.pk): r.status for r in HardwareRequest.objects.order_by("pk")},
        "assets": {str(a.pk): a.status for a in InventoryAsset.objects.order_by("pk")},
        "payments": Payment.objects.count(),
    }


def invariant_violations():
    S, bad = InventoryAsset.Status, []
    for p in InventoryProduct.objects.order_by("pk"):
        counts = {f: getattr(p, f) for f in ("total_quantity", *BUCKETS)}
        problems = []
        if any(v < 0 for v in counts.values()):
            problems.append("negative bucket")
        if counts["total_quantity"] != sum(counts[f] for f in BUCKETS):
            problems.append("total != sum(buckets)")
        if p.tracking_mode == TrackingMode.INDIVIDUAL:
            live = InventoryAsset.objects.filter(product_id=p.pk).exclude(status=S.RETIRED)
            st = Counter(live.values_list("status", flat=True))
            pairs = (("total_quantity", live.count()), ("issued_quantity", st[S.ISSUED]),
                     ("damaged_quantity", st[S.DAMAGED]), ("lost_quantity", st[S.LOST]),
                     ("needs_fix_quantity", st[S.MAINTENANCE]))
            problems += [f"{f}={counts[f]} but {n} unit rows" for f, n in pairs if counts[f] != n]
            if counts["available_quantity"] + counts["reserved_quantity"] != st[S.AVAILABLE] + st[S.RESERVED]:
                problems.append("available+reserved != available/reserved unit rows")
        if problems:
            bad.append(f"product {p.pk} {p.name!r}: {'; '.join(problems)} {counts}")
    return bad
