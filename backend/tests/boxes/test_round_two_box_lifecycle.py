import pytest
from rest_framework.test import APIClient
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.boxes.models import Box, QrCode
from apps.boxes.services import create_box_with_qr
from apps.hardware_requests.models import PublicToolLoan
from tests.test_issue import make_accepted_request, make_box, make_product, make_space

pytestmark = pytest.mark.django_db


def test_box_creation_audits_qr_parent_and_activation():
    space = make_space("box-create-audit")
    parent = make_box(space)
    user = User.objects.create_superuser(username="box-admin-create", password="box-admin-password")
    box = create_box_with_qr(user, Box(makerspace=space, parent=parent, label="Child", location="Shelf"))
    qr = QrCode.objects.get(makerspace=space, target_type="box", target_id=box.pk)

    entry = AuditLog.objects.get(action="qr.box_created", target_id=str(box.pk))
    assert entry.makerspace_id == space.pk and entry.actor_id == user.pk
    assert entry.meta["after"] == {
        "qr_id": qr.pk, "qr_status": "active", "parent_id": parent.pk,
        "is_active": True, "has_location": True,
    }


def test_native_single_and_bulk_refuse_active_container_hold():
    space = make_space("box-delete-hold")
    box = make_box(space)
    free = make_box(space, label="Free")
    request = make_accepted_request(space, make_product(space), 1)
    PublicToolLoan.objects.create(
        makerspace=space, source=PublicToolLoan.Source.ADMIN_DIRECT, container=box,
        requester=request.requester, request=request, target_type="direct", target_id=request.pk,
        target_label=box.label,
    )
    action = RequestFactory().post("/control/boxes/box/")
    action.user = User.objects.create_superuser(username="box-admin-delete", password="box-admin-password")
    editor = admin.site._registry[Box]

    with pytest.raises(PermissionDenied, match="active handout or accepted request"):
        editor.delete_model(action, box)
    with pytest.raises(PermissionDenied, match="active handout or accepted request"):
        editor.delete_queryset(action, Box.objects.filter(pk__in=[box.pk, free.pk]))

    assert Box.objects.filter(pk__in=[box.pk, free.pk]).count() == 2


@pytest.mark.parametrize("containers_on", [False, True])
def test_resolve_advertises_contents_only_with_the_container_module(containers_on):
    space = make_space(f"box-resolve-{containers_on}")
    space.enabled_modules = ["staff_admin", "scanner", "qr_management"] + (
        ["containers"] if containers_on else []
    )
    space.save(update_fields=["enabled_modules"])
    actor = User.objects.create_superuser(username="resolve-box", password="box-admin-password")
    box = create_box_with_qr(actor, Box(makerspace=space, label="Tool box"))
    qr = QrCode.objects.get(makerspace=space, target_type="box", target_id=box.pk)
    api_client = APIClient()
    api_client.force_authenticate(actor)

    response = api_client.post("/api/v1/admin/qr/resolve", {"payload": qr.payload}, format="json")

    assert response.status_code == 200, response.data
    assert response.data["target"]["id"] == box.pk
    assert ("contents" in response.data["allowed_actions"]) is containers_on
    assert ("move_container" in response.data["allowed_actions"]) is containers_on
