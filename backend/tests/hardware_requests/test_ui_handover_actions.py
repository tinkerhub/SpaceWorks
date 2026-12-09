import pytest
from django.urls import reverse

from apps.accounts import rbac
from apps.boxes.models import QrScanEvent
from apps.hardware_requests.models import PublicToolLoan
from apps.inventory.models import TrackingMode
from tests.handout_roles import make_handout_member
from tests.test_admin_direct_loans import make_admin
from tests.presence.test_presence_m3 import member
from tests.test_issue import authenticated_client, make_accepted_request, make_box, make_product, make_space
from tests.test_serialized_handout import make_asset, make_asset_qr


pytestmark = pytest.mark.django_db


def test_issue_asset_preview_uses_accepted_request_scope_without_inventory_access():
    space = make_space("asset-preview")
    other = make_space("asset-preview-other")
    actor = make_handout_member("asset-previewer", space, actions=[rbac.Action.ISSUE_REQUEST])
    product = make_product(space, tracking_mode=TrackingMode.INDIVIDUAL)
    request = make_accepted_request(space, product, 1)
    foreign_request = make_accepted_request(other, make_product(other), 1)
    asset = make_asset(space, product)
    qr = make_asset_qr(space, asset)
    unrelated = make_product(space, name="Other tracked tool", tracking_mode=TrackingMode.INDIVIDUAL)
    unrelated_qr = make_asset_qr(space, make_asset(space, unrelated))
    client = authenticated_client(actor)
    endpoint = reverse("qr-resolve")
    assert client.post(endpoint, {"payload": qr.payload}, format="json").status_code == 404

    body = {"payload": qr.payload, "issue_request_id": request.pk}
    preview = client.post(endpoint, body, format="json")
    assert preview.status_code == 200, preview.data
    assert preview.data["target"] == {
        "type": "asset", "product_id": product.pk, "product": product.name, "asset_tag": asset.asset_tag,
    }
    assert preview.data["allowed_actions"] == []
    assert not QrScanEvent.objects.exists()
    assert client.post(endpoint, {**body, "issue_request_id": foreign_request.pk}, format="json").status_code == 404
    assert client.post(endpoint, {**body, "payload": unrelated_qr.payload}, format="json").status_code == 404


def test_assignment_picker_flags_an_outstanding_direct_container_without_borrower_details():
    space = make_space("assignment-active-loan")
    actor = make_handout_member("assignment-operator", space, actions=[rbac.Action.ASSIGN_BOX])
    box = make_box(space)
    request = make_accepted_request(space, make_product(space), 1)
    loan = PublicToolLoan.objects.create(
        makerspace=space, requester=request.requester, request=request, container=box,
        source=PublicToolLoan.Source.ADMIN_DIRECT, target_type="box", target_id=box.pk,
    )
    endpoint = reverse("qr-containers")
    client = authenticated_client(actor)
    options = {"makerspace_id": space.pk, "payload": box.code}
    row, = client.get(endpoint, options).data["results"]
    assert row == {"id": box.pk, "label": box.label, "held_by_request_id": None, "has_active_tool_loan": True}
    PublicToolLoan.objects.filter(pk=loan.pk).update(status=PublicToolLoan.Status.RETURNED)
    row, = client.get(endpoint, options).data["results"]
    assert row["has_active_tool_loan"] is False


def test_direct_loan_member_search_and_lookup_preserve_scope_and_default_pagination():
    space = make_space("direct-member-search")
    space.enabled_features = ["inventory.self_checkout"]
    space.save(update_fields=["enabled_features"])
    other = make_space("foreign-borrower")
    actor = make_admin(space)
    found, _ = member(space, "zoe-target")
    found.display_name = "Zoe Target"
    found.save(update_fields=["display_name"])
    foreign, _ = member(other, "foreign-target")
    for index in range(25):
        member(space, f"member-{index:02}")
    client = authenticated_client(actor)
    endpoint = reverse("hardware_requests:direct-loan-members", args=[space.pk])

    initial = client.get(endpoint)
    assert initial.status_code == 200, initial.data
    assert len(initial.data["results"]) == 24
    assert found.pk not in {row["user_id"] for row in initial.data["results"]}
    for query in ({"search": "zoe tar"}, {"user_id": found.pk}):
        results = client.get(endpoint, query).data["results"]
        assert [row["user_id"] for row in results] == [found.pk]
    assert client.get(endpoint, {"user_id": foreign.pk}).data["results"] == []
    assert client.get(endpoint, {"user_id": "invalid"}).status_code == 400


def test_scanner_contents_action_follows_the_container_module():
    from apps.boxes.models import QrCode

    space = make_space("scanner-no-containers")
    actor = make_admin(space)
    box = make_box(space)
    QrCode.objects.create(makerspace=space, target_type="box", target_id=box.pk, payload=box.code)
    client = authenticated_client(actor)
    endpoint = reverse("qr-resolve")
    payload = {"payload": box.code}

    assert "contents" in client.post(endpoint, payload, format="json").data["allowed_actions"]
    space.enabled_modules = [module for module in space.enabled_modules if module != "containers"]
    space.save(update_fields=["enabled_modules"])
    resolved = client.post(endpoint, payload, format="json")
    assert resolved.status_code == 200, resolved.data
    assert "contents" not in resolved.data["allowed_actions"]
