"""The auth payload's `organizations`: staff-console navigation for org admins and
org-only event managers, and NOTHING for anyone else.

Navigation only -- the org endpoints re-authorize -- but it decides whether ordinary staff
see a new page, so its emptiness for them is pinned here as hard as its content.
"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.accounts import rbac
from apps.accounts.models import User
from apps.accounts.serializers import user_payload
from apps.organizations.models import OrganizationMembership
from tests.organizations.test_org_authority import grant, make_organization, make_user

pytestmark = pytest.mark.django_db

GOVERN = ["manage_organization_members", "manage_organization_profile"]


def test_a_governance_admin_without_any_makerspace_gets_an_entry():
    user = make_user("orgc-admin")
    organization = make_organization("orgc-admin-org")
    grant(organization, user, [], governance_actions=GOVERN)

    payload = user_payload(user)

    assert payload["makerspaces"] == []
    assert payload["organizations"] == [{
        "id": organization.id, "name": organization.name, "slug": organization.slug,
        "governance_actions": sorted(GOVERN), "organizes_events": False,
    }]


def test_an_org_only_event_manager_is_flagged_as_organizing_events():
    user = make_user("orgc-events")
    organization = make_organization("orgc-events-org")
    grant(organization, user, [rbac.Action.MANAGE_EVENTS])

    [entry] = user_payload(user)["organizations"]
    assert entry["organizes_events"] is True
    assert entry["governance_actions"] == []


@pytest.mark.parametrize("case", ["plain_member", "suspended", "inactive_org", "unknown_governance", "superadmin", "nobody"])
def test_everyone_else_gets_no_organization_navigation(case):
    user = make_user(f"orgc-none-{case}")
    organization = make_organization(f"orgc-none-{case}-org")
    if case == "plain_member":
        grant(organization, user, [rbac.Action.VIEW_INVENTORY])
    elif case == "suspended":
        grant(organization, user, [], governance_actions=GOVERN, status=OrganizationMembership.Status.SUSPENDED)
    elif case == "inactive_org":
        organization.is_active = False
        organization.save(update_fields=["is_active"])
        grant(organization, user, [], governance_actions=GOVERN)
    elif case == "unknown_governance":
        grant(organization, user, [], governance_actions=["rule_the_world"])
    elif case == "superadmin":
        user.role = User.Role.SUPERADMIN
        user.save(update_fields=["role"])
        grant(organization, user, [], governance_actions=GOVERN)

    assert user_payload(user)["organizations"] == []


def test_the_projection_costs_one_query_however_many_organizations():
    one = make_user("orgc-q-one")
    grant(make_organization("orgc-q-a"), one, [], governance_actions=GOVERN)
    many = make_user("orgc-q-many")
    for index in range(4):
        grant(make_organization(f"orgc-q-m{index}"), many, [], governance_actions=GOVERN)

    with CaptureQueriesContext(connection) as baseline:
        user_payload(one)
    with CaptureQueriesContext(connection) as scaled:
        assert len(user_payload(many)["organizations"]) == 4
    assert len(scaled) == len(baseline)


def test_auth_me_carries_the_field():
    user = make_user("orgc-me")
    grant(make_organization("orgc-me-org"), user, [], governance_actions=GOVERN)
    client = APIClient()
    client.force_authenticate(user)
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert [entry["slug"] for entry in response.data["organizations"]] == ["orgc-me-org"]
