import pytest
from django.urls import reverse

from tests.return_helpers import authenticated_client, make_member, make_space
from tests.test_warranty import make_asset, make_machine


@pytest.mark.django_db
@pytest.mark.parametrize(("kind", "make_host"), [("asset", make_asset), ("machine", make_machine)])
def test_absent_warranty_has_an_explicit_json_null_body(kind, make_host):
    space = make_space(f"null-{kind}-warranty")
    actor = make_member(f"null-{kind}-manager", space)
    host = make_host(space)
    response = authenticated_client(actor).get(reverse(f"admin-{kind}-warranty", kwargs={"pk": host.pk}))

    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/json")
    assert response.content == b"null"
    assert response.json() is None
