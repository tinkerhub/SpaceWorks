import re

import pytest
from django.db import connection
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.claim_route_types import LocallyFiltered, ReadOnly
from apps.accounts.claim_routes import CLAIM_ROUTES
from apps.accounts.models import User
from apps.bookings.models import BookableSpace
from apps.makerspaces import profile_services
from apps.makerspaces.models import Makerspace, MakerspaceMembership, MakerspaceRole
from apps.presence.services import start_session

pytestmark = pytest.mark.django_db


READ_ONLY_CASES = (
    ("presence-current", "GET", "presence"),
    ("presence-current", "HEAD", "presence"),
    ("hardware_requests:public-tool-return-access", "GET", "tool-return-access"),
    ("hardware_requests:public-tool-return-access", "HEAD", "tool-return-access"),
    ("public-booking-eligibility", "GET", "booking-eligibility"),
    ("public-booking-eligibility", "HEAD", "booking-eligibility"),
    ("public-machine-service-request-eligibility", "GET", "machine-eligibility"),
    ("public-machine-service-request-eligibility", "HEAD", "machine-eligibility"),
    ("member-waiver", "GET", "waiver"),
    ("member-waiver", "HEAD", "waiver"),
    ("member-activity", "GET", "activity"),
    ("member-activity", "HEAD", "activity"),
    ("member-payment-history", "GET", "payments"),
    ("member-payment-history", "HEAD", "payments"),
    ("member-profile", "GET", "profile"),
    ("member-profile", "HEAD", "profile"),
    ("member-directory", "GET", "directory"),
    ("member-directory", "HEAD", "directory"),
    ("member-directory-detail", "GET", "directory-detail"),
    ("member-directory-detail", "HEAD", "directory-detail"),
)


def make_member():
    space = Makerspace.objects.create(name="Claim read space", slug="claim-read")
    user = User.objects.create_user(
        username="claim-read-member",
        email="claim-read@example.test",
        access_status=User.AccessStatus.ACTIVE,
    )
    membership = MakerspaceMembership.objects.create(
        user=user,
        makerspace=space,
        role=MakerspaceMembership.Role.CUSTOM,
        assigned_role=MakerspaceRole.objects.get(makerspace=space, slug="member"),
        status="active",
    )
    client = APIClient()
    client.force_authenticate(user=user)
    return client, space, membership


def case_url(case, space, membership):
    if case == "presence":
        return f"/api/v1/public/{space.slug}/presence-sessions/current"
    if case == "tool-return-access":
        return reverse("hardware_requests:public-tool-return-access", args=[space.slug])
    if case == "booking-eligibility":
        room = BookableSpace.objects.create(makerspace=space, name="Room", is_public=True)
        return reverse("public-booking-eligibility", args=[space.slug, room.public_token])
    if case == "machine-eligibility":
        return reverse("public-machine-service-request-eligibility", args=[space.slug])
    base = f"/api/v1/member/makerspaces/{space.pk}"
    return {
        "waiver": f"{base}/waiver",
        "activity": f"{base}/activity",
        "payments": f"{base}/payments",
        "profile": f"{base}/profile",
        "directory": f"{base}/directory",
        "directory-detail": f"{base}/directory/{membership.pk}",
    }[case]


@pytest.mark.parametrize("view_name,method,case", READ_ONLY_CASES)
def test_every_read_only_policy_executes_without_database_writes(
    view_name, method, case
):
    client, space, membership = make_member()
    if case == "directory-detail":
        profile_services.save_profile(membership, {"is_visible": True})
    if case in {"booking-eligibility", "machine-eligibility"}:
        start_session(membership.user, space, 60)
    url = case_url(case, space, membership)
    writes = []

    def capture(execute, sql, params, many, context):
        if re.match(r"^\s*(INSERT|UPDATE|DELETE)\b", sql, re.IGNORECASE):
            writes.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(capture):
        response = client.generic(method, url)

    assert response.status_code == 200, getattr(response, "data", None)
    assert writes == []


def test_read_only_cases_cover_the_complete_matrix():
    expected = {
        key
        for key, policy in CLAIM_ROUTES.items()
        if isinstance(policy, (ReadOnly, LocallyFiltered))
    }
    assert {(name, method) for name, method, _case in READ_ONLY_CASES} == expected
