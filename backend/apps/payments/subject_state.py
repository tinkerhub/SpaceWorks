"""Read subject state without acquiring locks after the payment lock.

Cancellation updates its subject before releasing the payment. If settlement wins the
payment lock first, cancellation sees and marks the paid row. If cancellation wins,
checkout and settlement see the committed subject status while holding the payment lock.
Missing subjects can be the result of a module purge, which retains payable debts.
"""

from collections import defaultdict

from django.db.models import Q

from apps.payments.models import Payment


def _closed_subject_queryset(subject_type):
    if subject_type == Payment.SubjectType.MACHINE_SERVICE_REQUEST:
        from apps.machines.models import MachineServiceRequest

        return MachineServiceRequest.objects.filter(
            status=MachineServiceRequest.Status.CANCELLED,
        ), "makerspace_id"
    if subject_type == Payment.SubjectType.BOOKING:
        from apps.bookings.models import Booking

        return Booking.objects.filter(
            status__in=(Booking.Status.CANCELLED, Booking.Status.REJECTED),
        ), "space__makerspace_id"
    if subject_type == Payment.SubjectType.EVENT_REGISTRATION:
        from apps.events.models import Event, EventRegistration

        return EventRegistration.objects.filter(
            Q(event__status=Event.Status.CANCELLED)
            | Q(status__in=(EventRegistration.Status.CANCELLED, EventRegistration.Status.REJECTED))
        ), "event__makerspace_id"
    if subject_type == Payment.SubjectType.MAKERSPACE_MEMBERSHIP:
        from apps.makerspaces.models import MakerspaceMembership

        return MakerspaceMembership.objects.filter(status="revoked"), "makerspace_id"
    return None, None


def subject_closed(payment):
    rows, makerspace_field = _closed_subject_queryset(payment.subject_type)
    return rows is not None and rows.filter(
        pk=payment.subject_id, **{makerspace_field: payment.makerspace_id},
    ).exists()


def saved_pending_checkout_url(payment):
    if payment.status == Payment.Status.PENDING:
        return payment.checkout_url or payment.stripe_checkout_url
    return ""


def resolve_closed_checkout_subjects(payments):
    """Batch closure checks for payment rows that have a saved URL to display."""
    subjects_by_type = defaultdict(set)
    for payment in payments:
        if saved_pending_checkout_url(payment):
            subjects_by_type[payment.subject_type].add((payment.subject_id, payment.makerspace_id))

    closed = set()
    for subject_type, subjects in subjects_by_type.items():
        rows, makerspace_field = _closed_subject_queryset(subject_type)
        if rows is None:
            continue
        ids, makerspace_ids = zip(*subjects)
        matches = rows.filter(
            pk__in=ids, **{f"{makerspace_field}__in": makerspace_ids},
        ).values_list("pk", makerspace_field)
        closed.update(
            (subject_type, pk, makerspace_id)
            for pk, makerspace_id in matches
            if (pk, makerspace_id) in subjects
        )
    return closed
