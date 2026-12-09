import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from tests.test_issue import (
    authenticated_client,
    make_issue_evidence,
    make_member,
    make_product,
    make_space,
    make_user,
)
from tests.test_public_self_checkout import eligible_member

pytestmark = pytest.mark.django_db


def test_signed_in_submit_replay_is_principal_tenant_and_body_bound():
    first = make_space("signed-replay")
    second = make_space("signed-replay-other")
    for space in (first, second):
        space.enabled_modules = [module for module in space.enabled_modules if module != "membership"]
        space.save(update_fields=["enabled_modules"])
    product = make_product(first)
    other_product = make_product(second)
    member = authenticated_client(make_user("signed-replay-member"))
    other = authenticated_client(make_user("signed-replay-other-member"))

    def submit(client, space, product, purpose="Build a Jig"):
        return client.post(
            reverse("hardware_requests:request-submit", args=[space.slug]),
            {"requested_for": purpose, "items": [{"product_id": product.pk, "quantity": 1}]},
            HTTP_IDEMPOTENCY_KEY="submit-1", format="json",
        )

    created = submit(member, first, product)
    again = submit(member, first, product)
    conflict = submit(member, first, product, "Build a jig")
    another_user = submit(other, first, product)
    another_tenant = submit(member, second, other_product)

    assert created.status_code == again.status_code == 201
    assert again.data["public_token"] == created.data["public_token"]
    assert conflict.status_code == 409
    assert another_user.status_code == another_tenant.status_code == 201
    assert len({created.data["public_token"], another_user.data["public_token"], another_tenant.data["public_token"]}) == 3
    assert HardwareRequest.objects.count() == AuditLog.objects.filter(action="request.submitted").count() == 3


def test_direct_issue_key_replays_even_with_a_new_photo():
    space = make_space("direct-idempotency")
    space.enabled_features = ["inventory.self_checkout"]
    space.save(update_fields=["enabled_features"])
    actor = make_member("direct-idempotency-desk", space)
    borrower = eligible_member(space)
    product = make_product(space)
    endpoint = reverse("hardware_requests:direct-loans", args=[space.pk])
    client = authenticated_client(actor)
    body = {
        "borrower_id": borrower.pk, "evidence_id": make_issue_evidence(space, actor).pk,
        "items": [{"product_id": product.pk, "quantity": 1}],
    }

    first = client.post(endpoint, body, format="json", HTTP_IDEMPOTENCY_KEY="direct-issue")
    assert first.status_code == 201, first.data
    body["evidence_id"] = make_issue_evidence(space, actor).pk
    retry = client.post(endpoint, body, format="json", HTTP_IDEMPOTENCY_KEY="direct-issue")
    assert retry.status_code == 201 and retry.data["id"] == first.data["id"]
    body["items"][0]["quantity"] = 2
    assert client.post(endpoint, body, format="json", HTTP_IDEMPOTENCY_KEY="direct-issue").status_code == 409
    assert PublicToolLoan.objects.filter(makerspace=space).count() == 1
    event = AuditLog.objects.get(action="admin_direct.checked_out", target_id=str(product.pk))
    assert event.meta["stock"]["before"]["issued_quantity"] == 0
    assert event.meta["stock"]["after"]["issued_quantity"] == 1
