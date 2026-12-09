"""Checked-in walk-ins can own public self-checkout evidence and loans."""

from datetime import datetime, timedelta, timezone

import pytest
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.accounts.transition_services import transition_walk_in_to_account
from apps.boxes.models import QrCode, QrScanEvent
from apps.checkin.client import CheckinEntry
from apps.checkin.models import CheckinIdentity
from apps.checkin.settings_service import update_settings
from apps.checkin.throttles import CheckinMidThrottle
from apps.evidence.models import EvidencePhoto
from apps.evidence.storage import EvidenceValidationResult
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.inventory.models import InventoryProduct
from apps.makerspaces.models import Makerspace, MakerspaceMembership
from apps.makerspaces.request_access import MODE_CHECKED_IN


pytestmark = pytest.mark.django_db


def _space(slug):
    return Makerspace.objects.create(
        name=slug,
        slug=slug,
        enabled_modules=[],
        enabled_features=["inventory.self_checkout"],
        public_request_mode=MODE_CHECKED_IN,
        checkin_space_id=1,
    )


def _entry(mid=443, name="Ada Example"):
    now = datetime.now(timezone.utc)
    return CheckinEntry(
        mid=mid,
        name=name,
        avatar="",
        purpose="Working on a project",
        project_name="Metrocard",
        check_in_time=now - timedelta(hours=1),
        check_out_time=now + timedelta(hours=1),
        space_id=1,
    )


def _tool(space):
    product = InventoryProduct.objects.create(
        makerspace=space,
        name="USB Logic Analyzer",
        total_quantity=1,
        available_quantity=1,
        is_public=True,
        public_self_checkout_enabled=True,
    )
    qr = QrCode.objects.create(
        makerspace=space,
        target_type=QrCode.TargetType.PRODUCT,
        target_id=product.pk,
    )
    return product, qr


def _identity_payload(mid, name, **values):
    return {"checkin_mid": mid, "name": name, **values}


def _evidence(client, space, mid, name, evidence_type):
    return client.post(
        reverse("hardware_requests:public-tool-evidence-url", args=[space.slug]),
        _identity_payload(
            mid,
            name,
            evidence_type=evidence_type,
            content_type="image/png",
        ),
        format="json",
    )


def _stub_storage(monkeypatch):
    monkeypatch.setattr(
        "apps.hardware_requests.self_checkout_views.presigned_upload",
        lambda object_key, content_type: {
            "url": "https://storage.test/upload",
            "fields": {"key": object_key},
        },
    )
    monkeypatch.setattr(
        "apps.evidence.storage.finalize_upload",
        lambda evidence, max_bytes: EvidenceValidationResult(
            size=123, content_type="image/png"
        ),
    )


@pytest.mark.parametrize(
    "view_name",
    [
        "hardware_requests:public-tool-evidence-url",
        "hardware_requests:public-tool-checkout",
        "hardware_requests:public-tool-return",
    ],
)
@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_non_checkin_policies_keep_the_unauthenticated_401(view_name):
    space = Makerspace.objects.create(
        name=f"{view_name}-auth",
        slug=view_name.rsplit(":", 1)[-1],
        enabled_modules=[],
        enabled_features=["inventory.self_checkout"],
    )

    response = APIClient().post(
        reverse(view_name, args=[space.slug]), {}, format="json"
    )

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Authentication credentials were not provided."
    }


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_checked_in_walk_in_can_check_out_and_return(monkeypatch):
    space = _space("checkin-self-checkout")
    product, qr = _tool(space)
    client = APIClient(REMOTE_ADDR="10.20.30.40")
    order = []

    def allow_mid_request(throttle, request, view):
        order.append(("throttle", request.checkin_mid, request.checkin_makerspace_id))
        return True

    def fetch_roster(makerspace=None, *, cached):
        order.append(("upstream", cached))
        return [_entry()]

    monkeypatch.setattr(CheckinMidThrottle, "allow_request", allow_mid_request)
    monkeypatch.setattr("apps.checkin.client.fetch_roster", fetch_roster)
    _stub_storage(monkeypatch)

    issue_upload = _evidence(
        client, space, 443, "ada   example", EvidencePhoto.EvidenceType.ISSUE
    )
    assert issue_upload.status_code == 201, issue_upload.content

    checkout = client.post(
        reverse("hardware_requests:public-tool-checkout", args=[space.slug]),
        _identity_payload(
            443,
            "Ada Example",
            payload=qr.payload,
            evidence_id=issue_upload.data["evidence_id"],
        ),
        format="json",
    )
    assert checkout.status_code == 201, checkout.content

    return_upload = _evidence(
        client, space, 443, "Ada Example", EvidencePhoto.EvidenceType.RETURN
    )
    assert return_upload.status_code == 201, return_upload.content
    returned = client.post(
        reverse("hardware_requests:public-tool-return", args=[space.slug]),
        _identity_payload(
            443,
            "Ada Example",
            payload=qr.payload,
            evidence_id=return_upload.data["evidence_id"],
            remark="Returned in good condition.",
        ),
        format="json",
    )

    assert returned.status_code == 200, returned.content
    identity = CheckinIdentity.objects.get(makerspace=space)
    loan = PublicToolLoan.objects.get(makerspace=space)
    assert loan.requester_id == identity.user_id
    assert loan.request.issue_evidence.uploaded_by_id == identity.user_id
    assert loan.return_evidence.uploaded_by_id == identity.user_id
    assert loan.status == PublicToolLoan.Status.RETURNED
    assert not MakerspaceMembership.objects.filter(user_id=identity.user_id).exists()
    product.refresh_from_db()
    assert product.available_quantity == 1
    assert product.issued_quantity == 0
    # The per-person budget is charged only after the fresh roster verified the name.
    assert order == [
        ("upstream", False),
        ("throttle", 443, space.pk),
    ] * 4


@override_settings(API_CLIENT_AUTH_REQUIRED=False)
def test_different_checked_in_person_cannot_return_the_first_persons_tool(monkeypatch):
    space = _space("checkin-self-return-owner")
    _, qr = _tool(space)
    client = APIClient(REMOTE_ADDR="10.20.30.41")
    monkeypatch.setattr(
        "apps.checkin.client.fetch_roster",
        lambda makerspace=None, *, cached: [_entry(), _entry(mid=884, name="Bee Sample")],
    )
    _stub_storage(monkeypatch)

    issue_upload = _evidence(
        client, space, 443, "Ada Example", EvidencePhoto.EvidenceType.ISSUE
    )
    checkout = client.post(
        reverse("hardware_requests:public-tool-checkout", args=[space.slug]),
        _identity_payload(
            443,
            "Ada Example",
            payload=qr.payload,
            evidence_id=issue_upload.data["evidence_id"],
        ),
        format="json",
    )
    assert checkout.status_code == 201, checkout.content

    return_upload = _evidence(
        client, space, 884, "Bee Sample", EvidencePhoto.EvidenceType.RETURN
    )
    response = client.post(
        reverse("hardware_requests:public-tool-return", args=[space.slug]),
        _identity_payload(
            884,
            "Bee Sample",
            payload=qr.payload,
            evidence_id=return_upload.data["evidence_id"],
            remark="Trying another person's return.",
        ),
        format="json",
    )

    assert response.status_code == 403
    assert response.data["code"] == "requester_blocked"
    identities = {
        identity.mid: identity
        for identity in CheckinIdentity.objects.select_related("user").filter(
            makerspace=space
        )
    }
    loan = PublicToolLoan.objects.get(makerspace=space)
    assert loan.requester_id == identities["443"].user_id
    assert loan.requester_id != identities["884"].user_id
    assert loan.status == PublicToolLoan.Status.CHECKED_OUT
    assert loan.return_evidence_id is None
    assert not QrScanEvent.objects.filter(context=QrScanEvent.Context.RETURN).exists()


@override_settings(API_CLIENT_AUTH_REQUIRED=False, CHECKIN_API_URL="https://roster.example.test/active")
@pytest.mark.parametrize(
    "change, refusal",
    [("roster", "checkin_access_restricted"), ("converted", "checkin_account_required")],
)
@pytest.mark.parametrize("legacy_loan", [True, False], ids=["1.0.0-loan", "bound-loan"])
def test_checked_in_return_preserves_legacy_loans_and_checks_recorded_roster(monkeypatch, change, refusal, legacy_loan):
    space = _space("history-self-checkout")
    space.enabled_modules = ["request_workflow", "public_inventory", "evidence_uploads"]
    space.save(update_fields=["enabled_modules"])
    product, qr = _tool(space)
    client = APIClient(REMOTE_ADDR="10.20.31.40")
    monkeypatch.setattr("apps.checkin.client.fetch_roster", lambda maker, *, cached: [_entry()])
    _stub_storage(monkeypatch)

    upload = _evidence(client, space, 443, "Ada Example", "issue")
    assert upload.status_code == 201, upload.data
    issued = client.post(
        reverse("hardware_requests:public-tool-checkout", args=[space.slug]),
        _identity_payload(443, "Ada Example", payload=qr.payload, evidence_id=upload.data["evidence_id"]),
        format="json",
    )
    assert issued.status_code == 201, issued.data
    history = client.post(
        reverse("checkin:history", args=[space.slug]), _identity_payload(443, "Ada Example"),
        format="json",
    )
    assert history.status_code == 200, history.data
    assert [group["status"] for group in history.data["groups"]] == ["issued"]
    assert history.data["groups"][0]["results"][0]["items"][0]["issued_quantity"] == 1

    loan = PublicToolLoan.objects.get(makerspace=space)
    identity = CheckinIdentity.objects.get(makerspace=space)
    if legacy_loan:
        HardwareRequest.objects.filter(pk=loan.request_id).update(
            checkin_identity=None, checkin_roster_binding="", checkin_verified_at=None,
        )
    if change == "roster":
        update_settings(space, {"checkin_api_url": "https://other.example.test/active"}, actor=None)
    else:
        transition_walk_in_to_account(identity.user, actor=None)

    new_issue = _evidence(client, space, 443, "Ada Example", "issue")
    assert new_issue.status_code == 403 and new_issue.data["code"] == refusal
    receipt = _evidence(client, space, 443, "Ada Example", "return")
    assert receipt.status_code == 201, receipt.data
    returned = client.post(
        reverse("hardware_requests:public-tool-return", args=[space.slug]),
        _identity_payload(
            443, "Ada Example", payload=qr.payload, evidence_id=receipt.data["evidence_id"],
            remark="Returned the original tool.",
        ),
        format="json",
    )
    if change == "roster" and not legacy_loan:
        assert returned.status_code == 403, returned.data
        assert returned.data["code"] == "requester_blocked"
        loan.refresh_from_db()
        product.refresh_from_db()
        assert loan.status == PublicToolLoan.Status.CHECKED_OUT
        assert loan.return_evidence_id is None
        assert (product.available_quantity, product.issued_quantity) == (0, 1)
        return
    assert returned.status_code == 200, returned.data
    assert returned.data["public_token"] == issued.data["public_token"]
    assert returned.data["status"] == "returned"
    loan.refresh_from_db()
    assert loan.return_evidence.uploaded_by_id == identity.user_id
    product.refresh_from_db()
    assert (product.available_quantity, product.issued_quantity) == (1, 0)
