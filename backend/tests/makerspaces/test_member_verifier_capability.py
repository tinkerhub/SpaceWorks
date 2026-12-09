import pytest
from django.urls import reverse

from tests.makerspaces.test_membership_module_gating import client_for, manager, space

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("membership_enabled", [True, False])
def test_manager_verification_capability_is_distinct_from_personal_delegation(membership_enabled):
    lab = space("manager-verification", membership_enabled=membership_enabled)
    client = client_for(manager(lab, "manager-verifier"))
    response = client.get(reverse("my-memberships"))

    assert response.status_code == 200
    row = response.data["memberships"][0]
    assert row["can_verify"] is False
    assert row["can_verify_members"] is membership_enabled
