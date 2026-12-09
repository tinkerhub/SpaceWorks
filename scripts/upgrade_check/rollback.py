"""Write through MAIN's ORM against the migrated schema, as after an image rollback."""

import os
import runpy

from django.db import connection, transaction

h = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "common.py"))
from apps.accounts.models import User
from apps.boxes.models import Box, BoxScan, QrCode, QrScanEvent
from apps.hardware_requests.models import HardwareRequest, HardwareRequestItem
from apps.inventory.models import InventoryProduct
from apps.machines.models import Machine, MachineServiceRequest, MachineType, ServiceBucket
from apps.maintenance.models import MaintenanceLog, MaintenanceLogDocument
from apps.makerspaces.models import Makerspace
from apps.procurement.models import ToBuyItem


def assert_database_defaults(record, **expected):
    # Old models cannot select the added columns. Read them directly to verify
    # PostgreSQL supplied their intended values when the old INSERT omitted them.
    quote = connection.ops.quote_name
    table = quote(record._meta.db_table)
    columns = ", ".join(quote(name) for name in expected)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {columns} FROM {table} WHERE id = %s", (record.pk,))
        actual = cursor.fetchone()
    assert actual == tuple(expected.values()), (record._meta.label, expected, actual)


with transaction.atomic():
    kochi = Makerspace.objects.get(slug="tinkerspace-kochi")
    operator = User.objects.get(username="upgrade-operator")
    product = InventoryProduct.objects.get(makerspace=kochi, name="Kochi part 0006")
    request = h["submit_main_checkin_request"](kochi, 2000, product, 2)
    request.refresh_from_db()
    assert request.status == HardwareRequest.Status.PENDING_APPROVAL, request.status
    assert request.checkin_identity_id is not None and request.checkin_verified_at is not None
    item = HardwareRequestItem.objects.get(request=request, product=product)
    assert item.requested_quantity == 2, item.requested_quantity
    assert_database_defaults(request, checkin_roster_binding="")
    assert_database_defaults(request.checkin_identity, roster_binding="")

    box = Box.objects.create(makerspace=kochi, label="Rollback box")
    qr = QrCode.objects.create(
        makerspace=kochi, target_type=QrCode.TargetType.BOX, target_id=box.pk, created_by=operator,
    )
    box_scan = BoxScan.objects.create(
        makerspace=kochi, box=box, request=request, actor=operator, context=BoxScan.Context.ISSUE,
    )
    qr_scan = QrScanEvent.objects.create(
        makerspace=kochi, qr_code=qr, request=request, actor=operator, context=QrScanEvent.Context.ISSUE,
    )
    assert_database_defaults(box_scan, capture_source="unspecified")
    assert_database_defaults(qr_scan, capture_source="unspecified", target_type_at_scan=None, target_id_at_scan=None)

    machine = Machine.objects.create(
        makerspace=kochi, machine_type=MachineType.objects.get(makerspace=None, slug="cnc_router"),
        name="Rollback router", created_by=operator,
    )
    bucket = ServiceBucket.objects.create(machine=machine, name="Rollback queue")
    service = MachineServiceRequest.objects.create(
        bucket=bucket, requester=operator, title="Rollback machine service",
    )
    assert_database_defaults(service, idempotency_input_digest="", idempotency_scope_digest=None)
    log = MaintenanceLog.objects.create(
        machine=machine, performed_by=operator, summary="Rollback maintenance", cost=10,
    )
    document = MaintenanceLogDocument.objects.create(
        log=log, object_key="upgrade-check/rollback-document", size_bytes=1, uploaded_by=operator,
    )
    assert_database_defaults(log, cost_currency="")
    assert_database_defaults(document, delete_requested=False)

    purchase = ToBuyItem.objects.create(
        makerspace=kochi, kind=ToBuyItem.Kind.HARDWARE, name="Rollback purchase", created_by=operator,
    )
    assert_database_defaults(purchase, inventory_received_quantity=0)

    # Enforce deferred FK checks before discarding the synthetic writes. The
    # current-code smoke can then compare the migrated DB to the exact seed.
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    transaction.set_rollback(True)

print("OK: MAIN wrote a check-in identity, request and item, box and scans, machine service, "
      "maintenance log and document, and procurement item against the upgraded schema.")
