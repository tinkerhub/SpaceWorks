"""A return-only role can list the loans it may take back, and nothing more."""
import pytest

from apps.accounts import rbac
from apps.hardware_requests.models import HardwareRequest
from tests.handout_roles import make_handout_member
from tests.test_request_workflow import (
    accepted_requests_url, authenticated_client, history_url, make_hardware_request,
    make_product, make_space,
)

pytestmark = pytest.mark.django_db

RETURN_ONLY = (rbac.Action.VIEW_INVENTORY, rbac.Action.RETURN_REQUEST, rbac.Action.UPLOAD_EVIDENCE)


def _active_loans(space, guest=False):
    prefix = "guest-admin" if guest else "admin"
    return f"/api/v1/{prefix}/makerspace/{space.pk}/active-loans"


@pytest.mark.parametrize("guest", [False, True])
def test_return_only_role_lists_active_loans_but_not_the_handover_queue(guest):
    space = make_space("return-only")
    product = make_product(space)
    loan = make_hardware_request(space, product, status=HardwareRequest.Status.ISSUED)
    make_hardware_request(space, product, status=HardwareRequest.Status.ACCEPTED)
    client = authenticated_client(make_handout_member("returner", space, slug="returns", actions=RETURN_ONLY))

    response = client.get(_active_loans(space, guest))

    assert response.status_code == 200, response.content
    assert [row["id"] for row in response.data["results"]] == [loan.pk]
    assert client.get(accepted_requests_url(space)).status_code == 403
    assert client.get(history_url(space)).status_code == 403


def test_active_loans_stay_closed_without_issue_or_return_and_across_tenants():
    space = make_space("loans-home")
    other = make_space("loans-other")
    make_hardware_request(other, make_product(other), status=HardwareRequest.Status.ISSUED)
    viewer = make_handout_member("viewer", space, slug="viewer", actions=(rbac.Action.VIEW_INVENTORY,))
    returner = make_handout_member("home-returner", space, slug="returns", actions=RETURN_ONLY)

    assert authenticated_client(viewer).get(_active_loans(space)).status_code == 403
    assert authenticated_client(returner).get(_active_loans(other)).status_code == 404
