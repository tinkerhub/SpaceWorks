import json

from django.utils.crypto import salted_hmac

from apps.hardware_requests.models import PublicToolLoan
from apps.hardware_requests.workflow_errors import AnonymousRequestIdempotencyConflict


def direct_issue_key(actor, raw_key):
    if not raw_key:
        return ""
    return salted_hmac(
        "spaceworks.hardware_request.direct-key", f"{actor.pk}:{raw_key}", algorithm="sha256",
    ).hexdigest()


def direct_issue_payload(borrower, remark, qr_payloads, items, container_id):
    data = {
        "borrower_id": borrower.pk, "remark": remark.strip(), "container_id": container_id,
        "qr_payloads": sorted(qr_payloads),
        "items": sorted((item["product_id"], item["quantity"]) for item in items),
    }
    return salted_hmac(
        "spaceworks.hardware_request.direct-payload",
        json.dumps(data, sort_keys=True, separators=(",", ":")), algorithm="sha256",
    ).hexdigest()


def direct_issue_replay(makerspace, actor, key, payload):
    if not key:
        return None
    loan = PublicToolLoan.objects.select_related("request").filter(
        makerspace=makerspace, source=PublicToolLoan.Source.ADMIN_DIRECT, request__issued_by=actor,
        request__anonymous_idempotency_key_fingerprint=key,
    ).first()
    if loan is not None and loan.request.anonymous_payload_fingerprint != payload:
        raise AnonymousRequestIdempotencyConflict("This idempotency key was already used for a different handout.")
    return loan


def direct_return_operation(raw_key, notes, qr_payload, resolutions, allow_partial):
    if not raw_key:
        return {}
    key = salted_hmac("spaceworks.hardware_request.direct-return-key", raw_key, algorithm="sha256").hexdigest()
    lines = [
        {**row, "assets": sorted(row.get("assets", []), key=lambda unit: unit["asset_id"])}
        for row in sorted(resolutions, key=lambda row: row["item_id"])
    ]
    data = json.dumps(
        {"notes": notes, "qr_payload": qr_payload, "lines": lines, "allow_partial": allow_partial},
        sort_keys=True, separators=(",", ":"),
    )
    payload = salted_hmac("spaceworks.hardware_request.direct-return-payload", data, algorithm="sha256").hexdigest()
    return {"operation_key_digest": key, "operation_payload_digest": payload}


def direct_return_replayed(loan, actor, operation):
    if not operation:
        return False
    from apps.audit.models import AuditLog

    event = AuditLog.objects.filter(
        makerspace_id=loan.makerspace_id, actor=actor, target_type="hardware_requests.hardwarerequest",
        target_id=str(loan.request_id), meta__operation_key_digest=operation["operation_key_digest"],
        action__in=("request.partially_returned", "request.returned", "request.closed_with_issue"),
    ).order_by("pk").first()
    if event is None:
        return False
    if event.meta.get("operation_payload_digest") != operation["operation_payload_digest"]:
        raise AnonymousRequestIdempotencyConflict("This idempotency key was already used for a different return.")
    return True
