"""A return-only role can list the direct handouts it may take back, and nothing more.

Mirrors `test_return_only_active_loans`: returning a handout needs RETURN_REQUEST
(`CanReturnDirectLoan`), so listing them must accept it too. Issuing on the same route
still needs ISSUE_DIRECT_LOAN, and the read stays scoped to the role's makerspace.
"""
import pytest

from apps.accounts import rbac
from apps.hardware_requests.models import PublicToolLoan
from tests.handout_roles import make_handout_member
from tests.test_admin_direct_loans import (
    authed, direct_payload, direct_url, issue_direct_product_loan, make_admin, make_product,
    make_space,
)

pytestmark = pytest.mark.django_db

RETURN_ONLY = (rbac.Action.RETURN_REQUEST, rbac.Action.UPLOAD_EVIDENCE)


def test_return_only_role_lists_direct_handouts_but_cannot_issue_one():
    space = make_space("direct-return-only")
    _client, loan, product = issue_direct_product_loan(space, make_admin(space))
    client = authed(make_handout_member("direct-returner", space, slug="returns", actions=RETURN_ONLY))

    listed = client.get(direct_url(space))
    assert listed.status_code == 200, listed.content
    assert [row["id"] for row in listed.data["results"]] == [loan.pk]

    issued = client.post(
        direct_url(space),
        direct_payload(items=[{"product_id": product.id, "quantity": 1}]),
        format="json",
    )
    assert issued.status_code == 403
    assert PublicToolLoan.objects.count() == 1


def test_direct_handouts_stay_closed_without_issue_or_return_and_across_tenants():
    space = make_space("direct-home")
    other = make_space("direct-other")
    issue_direct_product_loan(other, make_admin(other), product=make_product(other))
    viewer = make_handout_member("direct-viewer", space, slug="viewer", actions=(rbac.Action.VIEW_INVENTORY,))
    returner = make_handout_member("direct-home-returner", space, slug="returns", actions=RETURN_ONLY)

    assert authed(viewer).get(direct_url(space)).status_code == 403
    assert authed(returner).get(direct_url(other)).status_code == 403
