from datetime import timedelta
from decimal import Decimal
from importlib.util import find_spec

from django.core.exceptions import FieldDoesNotExist
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.audit.models import AuditLog
from apps.events.models import Event, EventCheckInStationCredential, EventRegistration
from apps.events import services_station
from apps.makerspaces.module_install import install_module
from apps.payments.models import Payment
from apps.payments import reconciliation
from apps.payments import refunds as refund_service


def _late_route(space, pk):
    return reverse(
        "payment-reconciliation-mark-late-refunded",
        kwargs={"makerspace_id": space.pk, "payment_id": pk},
    )


def _refund_count(payment):
    return AuditLog.objects.filter(
        makerspace_id=payment.makerspace_id, action="payment.refunded",
        target_type=payment._meta.label_lower, target_id=str(payment.pk),
    ).count()


def refunds(phase, space, actor, record):
    if phase == "seed":
        try:
            Payment._meta.get_field("late_refund_due_at")
        except FieldDoesNotExist:
            print("SKIP refunds: candidate Payment.late_refund_due_at is absent.")
            return None
        debts = {}
        now = timezone.now()
        event = Event.objects.create(
            makerspace=space, title="Refund rollback rehearsal",
            starts_at=now + timedelta(days=1), ends_at=now + timedelta(days=1, hours=1),
            created_by=actor,
        )
        for label, status in (
            ("both", Payment.Status.PAID_OFFLINE), ("late_only", Payment.Status.CANCELED),
        ):
            registration = EventRegistration.objects.create(
                event=event, name=f"Upgrade rehearsal {label}",
                email=f"{label}@upgrade.example.invalid", phone="1",
            )
            payment = Payment.objects.create(
                makerspace=space, created_by=actor, status=status,
                subject_type=Payment.SubjectType.EVENT_REGISTRATION, subject_id=registration.pk,
                subject_label=event.title, amount=Decimal("10.00"), currency="inr",
            )
            if label == "both":
                payment = refund_service.mark_refund_due(payment, actor=actor, reason="Upgrade rehearsal")
            assert refund_service.mark_late_refund_due(
                payment, capture_id=f"upgrade-{label}-capture", event_id=f"upgrade-{label}-event",
            )
            debts[label] = payment.pk
        return debts

    regular_and_late = Payment.objects.get(pk=record["both"])
    late_only = Payment.objects.get(pk=record["late_only"])
    regular_kwargs = {"actor": actor, "makerspace_id": space.pk, "payment_id": regular_and_late.pk}
    late_only_kwargs = {**regular_kwargs, "payment_id": late_only.pk}
    if phase == "main":
        owed = reconciliation.list_payments(actor=actor, makerspace_id=space.pk, refund_owed=True)
        assert owed.filter(pk=regular_and_late.pk).exists()
        assert not owed.filter(pk=late_only.pk).exists()
        # The old refund action cannot settle this capture. Its reconciliation
        # evidence still travels in the audit ledger that 1.0.0 can read.
        assert AuditLog.objects.filter(
            makerspace=space, action="payment.late_refund_due",
            target_type=late_only._meta.label_lower, target_id=str(late_only.pk),
        ).exists()
        try:
            _late_route(space, late_only.pk)
        except NoReverseMatch:
            pass
        else:
            raise AssertionError("Expected the legacy URL table to lack the late-refund action")
        try:
            refund_service.mark_refunded(**late_only_kwargs)
        except refund_service.RefundNotDue:
            pass
        else:
            raise AssertionError("1.0.0 closed a legacy refund on a late-only payment")
        first = refund_service.mark_refunded(**regular_kwargs)
        assert first.refunded_at is not None
        assert refund_service.mark_refunded(**regular_kwargs).refunded_at == first.refunded_at
        assert _refund_count(regular_and_late) == 1 and _refund_count(late_only) == 0
        assert not owed.filter(pk=regular_and_late.pk).exists()
        record["regular_refunded_at"] = first.refunded_at.isoformat()
        return

    owed = reconciliation.list_payments(
        actor=actor, makerspace_id=space.pk, refund_owed=True, include_late_refunds=True,
    )
    assert regular_and_late.refunded_at.isoformat() == record["regular_refunded_at"]
    assert late_only.refund_due_at is None and late_only.refunded_at is None
    assert owed.filter(pk=regular_and_late.pk).exists() and owed.filter(pk=late_only.pk).exists()
    again = refund_service.mark_refunded(**regular_kwargs)
    assert again.late_refunded_at is None, "A regular refund retry closed the late receipt"
    assert _refund_count(regular_and_late) == 1
    assert late_only.late_refund_due_at is not None and late_only.late_refunded_at is None
    _late_route(space, late_only.pk)
    for kwargs in (regular_kwargs, late_only_kwargs):
        refunded = refund_service.mark_late_refunded(**kwargs)
        repeated = refund_service.mark_late_refunded(**kwargs)
        assert refunded.late_refunded_at is not None
        assert repeated.late_refunded_at == refunded.late_refunded_at
        assert not owed.filter(pk=refunded.pk).exists()
    assert _refund_count(regular_and_late) == 2 and _refund_count(late_only) == 1


def station(phase, space, actor, record):
    if phase == "seed":
        if find_spec("apps.events.station_revocation") is None:
            print("SKIP station: candidate lacks the station revocation service.")
            return None
        from apps.events import station_revocation

        install_module(space, "events", actor=actor)
        space.refresh_from_db()
        space.enabled_features = sorted(set(space.enabled_features) | {"events.offline_checkin"})
        space.save(update_fields=["enabled_features"])
        now = timezone.now()
        event = Event.objects.create(
            makerspace=space, title="Rollback station event", status=Event.Status.PUBLISHED,
            starts_at=now - timedelta(minutes=5), ends_at=now + timedelta(hours=2),
        )
        credential, pin = services_station.rotate(event, actor=actor)
        _, _, session_id, cookie, _ = services_station.start_session(credential.public_token, pin=pin)
        assert services_station.resolve_session(credential.public_token, cookie)[2] == session_id
        old_version = credential.version
        station_revocation.revoke_session(event, session_id, old_version)
        return {
            "event": event.pk, "token": str(credential.public_token),
            "revoked_cookie": cookie, "revoked_version": old_version, "pin": pin,
        }

    credential = EventCheckInStationCredential.objects.get(event_id=record["event"])
    assert credential.version > record["revoked_version"], "Revocation did not invalidate the 1.0.0 cookie"
    try:
        services_station.resolve_session(record["token"], record["revoked_cookie"])
    except PermissionDenied:
        pass
    else:
        raise AssertionError(f"{phase} accepted the revoked cookie")
    if phase == "main":
        # Positive control on the same station. The version fence should leave PIN
        # exchange usable while the copied cookie remains unusable.
        _, _, _, fresh_cookie, _ = services_station.start_session(record["token"], pin=record["pin"])
        assert services_station.resolve_session(record["token"], fresh_cookie)[0].pk == record["event"]
        record["main_cookie"] = fresh_cookie
    else:
        assert services_station.resolve_session(record["token"], record["main_cookie"])[0].pk == record["event"]
