"""The member history must hand out a non-Stripe charge's live payment link.

`create_checkout_url` stores a Razorpay link only in the generic `checkout_url` column
(a Razorpay row never fills `stripe_checkout_url`). The history serializer read only the
Stripe column, so a pending Razorpay charge with a live link showed no "Pay now" and the
member area offered "Generate payment link" instead.
"""

import pytest

from apps.payments.models import Payment
from tests.payments.test_new_subjects import subjects
from tests.return_helpers import authenticated_client, make_member, make_space


pytestmark = pytest.mark.django_db

RAZORPAY_LINK = "https://rzp.test/plink_member"
STRIPE_LINK = "https://checkout.stripe.test/cs_member"


def _payment(makerspace, member, subject, **fields):
    return Payment.objects.create(
        makerspace=makerspace,
        subject_type=Payment.SubjectType.BOOKING,
        subject_id=subject.pk,
        member=member,
        amount="8.00",
        currency="inr",
        created_by=member,
        **fields,
    )


def _history(member, makerspace):
    response = authenticated_client(member).get(
        f"/api/v1/member/makerspaces/{makerspace.pk}/payments"
    )
    assert response.status_code == 200
    return {row["id"]: row for row in response.data}


def test_pending_razorpay_charge_exposes_its_generic_checkout_url():
    makerspace = make_space("member-generic-checkout")
    member = make_member("member-generic-checkout-user", makerspace)
    booking = subjects(makerspace, member)[Payment.SubjectType.BOOKING]
    payment = _payment(
        makerspace,
        member,
        booking,
        provider=Payment.Provider.RAZORPAY,
        external_order_id="plink_member",
        checkout_url=RAZORPAY_LINK,
    )

    assert _history(member, makerspace)[payment.pk]["checkout_url"] == RAZORPAY_LINK


def test_stripe_rows_and_terminal_rows_keep_their_existing_behaviour():
    makerspace = make_space("member-stripe-checkout")
    member = make_member("member-stripe-checkout-user", makerspace)
    booking = subjects(makerspace, member)[Payment.SubjectType.BOOKING]
    payment = _payment(
        makerspace,
        member,
        booking,
        stripe_checkout_url=STRIPE_LINK,
        checkout_url=STRIPE_LINK,
    )
    assert _history(member, makerspace)[payment.pk]["checkout_url"] == STRIPE_LINK

    Payment.objects.filter(pk=payment.pk).update(status=Payment.Status.WAIVED)
    assert _history(member, makerspace)[payment.pk]["checkout_url"] == ""
