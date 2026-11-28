"""The check-in gate on TinkerSpace Kochi's live profile (`checked_in`, upstream space 1).

The roster is the borrower identity for every public surface: an ACCOUNT-LESS contact form
(the `anyone` shape) is refused, someone not checked in -- or checked in at another
upstream space -- is refused, an unreachable roster is a 503 and never a denial, and a
checked-in walk-in can self-checkout a QR tool and return it with evidence, with no
account, membership or presence session. The roster is faked as `tests/checkin/` does.
"""

from unittest.mock import patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.boxes.models import QrCode
from apps.checkin.client import CheckinUnavailable
from apps.checkin.models import CheckinIdentity
from apps.evidence.models import EvidencePhoto
from apps.hardware_requests.models import HardwareRequest, PublicToolLoan
from apps.makerspaces.models import MakerspaceMembership
from apps.presence.models import PresenceSession
from tests.deployment_profiles.tinkerspace import (
    MID,
    check,
    checkin_lookup,
    roster,
    roster_entry,
    submit_anonymous,
    submit_checked_in,
)
from tests.inventory_edit_flows.helpers import quantity_product

pytestmark = pytest.mark.django_db


def test_account_less_contact_posts_are_refused_without_reading_the_roster(tinkerspace):
    space = tinkerspace
    product = quantity_product(space, name="Multimeter", total=2)

    with roster() as fetch:
        response = submit_anonymous(space, [(product, 1)])

    # The `anyone` form's shape: a typed "reload" refusal, never filed under any identity.
    assert response.status_code == 409, response.data
    assert response.data["code"] == "request_mode_changed"
    fetch.assert_not_called()
    assert not HardwareRequest.objects.filter(makerspace=space).exists()
    check(product, total=2, available=2, reserved=0)


def test_only_people_checked_in_at_this_space_can_request(tinkerspace):
    space = tinkerspace
    product = quantity_product(space, name="Bench vice", total=2)

    with roster(roster_entry(space_id=2)):
        elsewhere = checkin_lookup(space, "Asha Menon")
        foreign = submit_checked_in(space, [(product, 1)])
    with roster(roster_entry()):
        nobody = checkin_lookup(space, "Nobody Here")
        forged = submit_checked_in(space, [(product, 1)], mid=MID + 1)
        borrowed_mid = submit_checked_in(space, [(product, 1)], name="Someone Else")
    with roster(roster_entry(project="")):
        no_project = submit_checked_in(space, [(product, 1)])
    with patch("apps.checkin.client.fetch_roster", side_effect=CheckinUnavailable()):
        outage = submit_checked_in(space, [(product, 1)])

    assert (elsewhere.status_code, elsewhere.json()) == (200, [])
    assert (nobody.status_code, nobody.json()) == (200, [])
    for refused in (foreign, forged, borrowed_mid, no_project):
        assert refused.status_code == 403, refused.data
    assert forged.data["code"] == borrowed_mid.data["code"] == "not_checked_in"
    assert no_project.data["code"] == "project_required"
    assert (outage.status_code, outage.data["code"]) == (503, "checkin_unavailable")
    assert not HardwareRequest.objects.filter(makerspace=space).exists()
    check(product, total=2, available=2, reserved=0)


def _evidence(client, space, evidence_type, name="Asha Menon"):
    return client.post(
        reverse("hardware_requests:public-tool-evidence-url", args=[space.slug]),
        {"checkin_mid": MID, "name": name, "evidence_type": evidence_type, "content_type": "image/png"},
        format="json",
    )


def test_checked_in_walk_in_self_checks_out_and_returns_a_qr_tool(tinkerspace, monkeypatch):
    space = tinkerspace
    monkeypatch.setattr(
        "apps.hardware_requests.self_checkout_views.presigned_upload",
        lambda object_key, content_type: {"url": "https://storage.test/upload", "fields": {"key": object_key}},
    )
    product = quantity_product(space, name="Glue gun", total=2, public_self_checkout_enabled=True)
    qr = QrCode.objects.create(makerspace=space, target_type=QrCode.TargetType.PRODUCT, target_id=product.pk)
    client = APIClient(REMOTE_ADDR="198.51.100.50")
    checkout_url = reverse("hardware_requests:public-tool-checkout", args=[space.slug])
    return_url = reverse("hardware_requests:public-tool-return", args=[space.slug])

    # No roster identity at all: refused before anything is lent.
    bare = client.post(checkout_url, {"payload": qr.payload}, format="json")
    assert bare.status_code == 400, bare.data
    assert not PublicToolLoan.objects.exists()

    with roster():
        photo = _evidence(client, space, EvidencePhoto.EvidenceType.ISSUE, name="asha menon")
        assert photo.status_code == 201, photo.data
        lent = client.post(checkout_url, {"checkin_mid": MID, "name": "Asha Menon", "payload": qr.payload,
                                          "evidence_id": photo.data["evidence_id"]}, format="json")
        assert lent.status_code == 201, lent.data
        check(product, total=2, available=1, issued=1)

        photo = _evidence(client, space, EvidencePhoto.EvidenceType.RETURN)
        assert photo.status_code == 201, photo.data
        back = client.post(return_url, {"checkin_mid": MID, "name": "Asha Menon", "payload": qr.payload,
                                        "evidence_id": photo.data["evidence_id"],
                                        "remark": "Returned in good condition."}, format="json")
    assert back.status_code == 200, back.data
    check(product, total=2, available=2, issued=0)

    identity = CheckinIdentity.objects.get(makerspace=space)
    loan = PublicToolLoan.objects.get(makerspace=space)
    assert (loan.requester_id, loan.status) == (identity.user_id, PublicToolLoan.Status.RETURNED)
    assert not MakerspaceMembership.objects.filter(user_id=identity.user_id).exists()
    assert not PresenceSession.objects.exists()
