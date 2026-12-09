"""Shared by the phases of check-upgrade-from-main.sh: the live shape, snapshot, invariant.

Run with the phase's `backend/` as the working directory; that tree's `apps` is imported.
"""
import json, os, sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4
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


def submit_main_checkin_request(space, mid, product, quantity):
    """Exercise the 1.0.0 check-in submission path without calling the roster."""
    from apps.checkin.client import CheckinEntry
    from apps.checkin.identity import resolve_principal
    from apps.hardware_requests import checkin_submit, workflow

    now = datetime.now(timezone.utc)
    entry = CheckinEntry(
        mid=mid, name=f"Borrower {mid}", avatar="", purpose="Working on a project",
        project_name="Live project", check_in_time=now - timedelta(hours=1),
        check_out_time=None, space_id=space.checkin_space_id,
    )
    identity = resolve_principal(space, entry)
    return workflow.submit_request(
        space, [{"product": product, "quantity": quantity}], "Upgrade check",
        requester_principal=identity.user, contact_snapshot=checkin_submit.snapshot(entry, identity),
        audit_actor=identity.user, idempotency_key_fingerprint=uuid4().hex,
        payload_fingerprint=uuid4().hex,
    )


def seed_backfill_cases(space, other_space, operator, product):
    from django.utils import timezone as django_timezone

    from apps.audit.models import AuditLog
    from apps.boxes.models import Box, QrCode, QrScanEvent
    from apps.procurement.models import ToBuyItem

    for label in ("Stable legacy box", "Relabeled legacy box"):
        box = Box.objects.create(makerspace=space, label=label)
        qr = QrCode.objects.create(
            makerspace=space, target_type=QrCode.TargetType.BOX, target_id=box.pk,
        )
        QrScanEvent.objects.create(
            makerspace=space, qr_code=qr, actor=operator, context=QrScanEvent.Context.ISSUE,
        )
        if label == "Relabeled legacy box":
            replacement = Box.objects.create(makerspace=space, label="Replacement legacy box")
            QrCode.objects.filter(pk=qr.pk).update(target_id=replacement.pk)
            QrScanEvent.objects.create(
                makerspace=space, qr_code=qr, actor=operator, context=QrScanEvent.Context.REASSIGNMENT,
            )

    posted = ToBuyItem.objects.create(
        makerspace=space, kind=ToBuyItem.Kind.HARDWARE, name="Legacy posted purchase",
        status=ToBuyItem.Status.RECEIVED, quantity=6, resulting_product=product,
        moved_to_inventory_at=django_timezone.now(),
    )
    for tenant, meta in (
        (other_space, {"quantity": 6}),
        (space, ["malformed legacy metadata"]),
        (space, {"quantity": 2}),
        (space, {"quantity": 5}),
    ):
        AuditLog.objects.create(
            makerspace=tenant, action="procurement.moved_to_inventory",
            target_type=posted._meta.label_lower, target_id=str(posted.pk), meta=meta,
        )


def verify_backfill_cases(space):
    from django.db import connection

    from apps.boxes.models import Box, QrCode, QrScanEvent
    from apps.procurement.models import ToBuyItem

    # Main's Kochi requests rely on the deployment-wide roster URL, which has no
    # per-tenant change history. Their provenance must remain blank.
    assert not (HardwareRequest.objects.filter(makerspace=space, checkin_identity__isnull=False)
                .exclude(checkin_roster_binding="").exists())

    stable_box = Box.objects.get(makerspace=space, label="Stable legacy box")
    replacement = Box.objects.get(makerspace=space, label="Replacement legacy box")
    for box, expected in (
        (stable_box, (QrCode.TargetType.BOX, stable_box.pk, "unspecified")),
        (replacement, (None, None, "unspecified")),
    ):
        issue_scan = QrScanEvent.objects.get(
            makerspace=space, qr_code__target_type=QrCode.TargetType.BOX,
            qr_code__target_id=box.pk, context=QrScanEvent.Context.ISSUE,
        )
        actual = (issue_scan.target_type_at_scan, issue_scan.target_id_at_scan, issue_scan.capture_source)
        assert actual == expected, (box.label, expected, actual)

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT tgname, tgenabled FROM pg_trigger
            WHERE tgrelid = 'boxes_qrscanevent'::regclass
              AND tgname IN ('boxes_qrscanevent_no_update', 'boxes_qrscanevent_no_delete')
            """
        )
        assert dict(cursor.fetchall()) == {
            "boxes_qrscanevent_no_update": "O", "boxes_qrscanevent_no_delete": "O",
        }

    posted = ToBuyItem.objects.get(makerspace=space, name="Legacy posted purchase")
    assert posted.inventory_received_quantity == 2, posted.inventory_received_quantity
    assert posted.quantity == 6 and posted.moved_to_inventory_at is not None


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
