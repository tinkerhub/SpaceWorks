"""A member withdrawing their own future booking.

Separate from the staff transitions in `services_bookings`: staff may cancel only a
CONFIRMED booking, while a member may also withdraw a PENDING request before anyone has
decided it. Both end CANCELLED and both release the money the same way
(`service_payments.cancel_for_booking`: pending charge cancelled, settled charge marked
refund-owed -- never a gateway refund).

There is no separate cancellation cut-off rule in the booking rules (they bound *creating*
a booking: lead time, advance window, duration), so the only time limit is the booking's
own start: once it has started it can no longer be withdrawn by the member.
"""

from django.db import transaction
from django.utils import timezone

from apps.bookings import notifications
from apps.bookings.exceptions import BookingInvalidTransition
from apps.bookings.models import Booking
from apps.bookings.services_bookings import _audit, _locked_booking, _refresh
from apps.makerspaces.guards import require_module_locked

MEMBER_CANCELLABLE = (Booking.Status.PENDING, Booking.Status.CONFIRMED)


@transaction.atomic
def member_cancel_booking(booking, *, member):
    space, locked = _locked_booking(booking)
    require_module_locked(space.makerspace, 'bookings')
    if locked.member_id != member.pk:
        # The view already scoped by ownership; this is the locked re-check.
        raise BookingInvalidTransition('This booking is not yours.')
    if locked.status not in MEMBER_CANCELLABLE:
        raise BookingInvalidTransition(
            f'Cannot transition booking from {locked.status} to cancelled.'
        )
    if locked.starts_at <= timezone.now():
        raise BookingInvalidTransition('Bookings that have started cannot be cancelled.')
    old_status = locked.status
    locked.status = Booking.Status.CANCELLED
    locked.save(update_fields=['status'])
    _audit(
        space, member, 'booking.cancelled', locked,
        {
            'booking_id': locked.pk,
            'old_status': old_status,
            'new_status': Booking.Status.CANCELLED,
            'cancelled_by': 'member',
        },
    )
    notifications.notify_booking_status(locked, 'cancelled')
    from apps.bookings.service_payments import cancel_for_booking

    cancel_for_booking(locked, member)
    return _refresh(locked)
