"""Bookings' member-facing surface, mounted under `/api/v1/member/`.

Its own urlconf so `config.urls.separable` withdraws it with a bookings tombstone, exactly
as `events/urls_member.py` does for events.
"""

from django.urls import path

from apps.bookings.views_member_bookings import MemberBookingCancelView

urlpatterns = [
    path(
        "makerspaces/<int:makerspace_id>/bookings/<int:pk>/cancel/",
        MemberBookingCancelView.as_view(),
        name="member-booking-cancel",
    ),
]
