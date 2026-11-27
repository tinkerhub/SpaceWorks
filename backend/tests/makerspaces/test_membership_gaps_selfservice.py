"""2026-11 membership gaps: self-service gating (5) and the delegated verify queue (6).

5. A member's presence check-in and waiver read/accept belong to the `membership` module,
   with one consumer outside it: self-checkout (`inventory.self_checkout`) still requires
   a session and an accepted waiver on a space whose community module is off. So they
   close only when NEITHER is on -- never breaking self-checkout.
6. A member trusted with `can_verify` has a scoped list + verify action, audited.
"""

import pytest
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.makerspaces.models import MakerspaceMembership, MakerspaceWaiver
from apps.presence import services as presence
from tests.makerspaces.test_membership_j2 import client_for, manager, membership, space, user
from tests.module_helpers import disable_module

pytestmark = pytest.mark.django_db


def _membership_off(slug, *, self_checkout):
    makerspace = space(slug)
    disable_module(makerspace, "membership")
    makerspace.refresh_from_db()
    features = set(makerspace.enabled_features or [])
    if self_checkout:
        features.add("inventory.self_checkout")
    else:
        features.discard("inventory.self_checkout")
    makerspace.enabled_features = sorted(features)
    makerspace.save(update_fields=["enabled_features", "updated_at"])
    return makerspace


def _self_service(client, makerspace):
    return {
        "presence_start": client.post(f"/api/v1/public/{makerspace.slug}/presence-sessions", {"duration_minutes": 60}, format="json"),
        "presence_current": client.get(f"/api/v1/public/{makerspace.slug}/presence-sessions/current"),
        "waiver": client.get(reverse("member-waiver", kwargs={"makerspace_id": makerspace.id})),
        "waiver_accept": client.post(reverse("member-waiver-accept", kwargs={"makerspace_id": makerspace.id})),
    }


# --- 5. module gate -----------------------------------------------------------


def test_presence_and_waiver_close_with_membership_and_self_checkout_both_off():
    makerspace = _membership_off("selfsvc-closed", self_checkout=False)
    person = user("selfsvc-closed-member")
    membership(person, makerspace, status="active")
    MakerspaceWaiver.objects.create(makerspace=makerspace, version="v1", body="Goggles.", is_active=True)

    responses = _self_service(client_for(person), makerspace)

    for name, response in responses.items():
        assert response.status_code == 400, name
        assert "module" in response.data, name
    assert not MakerspaceMembership.objects.get(makerspace=makerspace, user=person).accepted_waiver_id


def test_self_checkout_keeps_presence_and_waiver_reachable_with_membership_off():
    # The account-less/inventory-only profile: membership off, self-checkout on. Every
    # surface self-checkout relies on must behave exactly as before.
    makerspace = _membership_off("selfsvc-checkout", self_checkout=True)
    person = user("selfsvc-checkout-member")
    membership(person, makerspace, status="active")
    MakerspaceWaiver.objects.create(makerspace=makerspace, version="v1", body="Goggles.", is_active=True)

    responses = _self_service(client_for(person), makerspace)

    assert responses["presence_start"].status_code == 201
    assert responses["presence_current"].status_code == 200
    assert responses["waiver"].status_code == 200
    assert responses["waiver_accept"].status_code == 200


def test_ending_a_session_stays_possible_after_the_module_goes_off():
    makerspace = space("selfsvc-end")
    person = user("selfsvc-end-member")
    membership(person, makerspace, status="active")
    presence.start_session(person, makerspace, 60)
    disable_module(makerspace, "membership")
    makerspace.refresh_from_db()
    makerspace.enabled_features = [key for key in makerspace.enabled_features if key != "inventory.self_checkout"]
    makerspace.save(update_fields=["enabled_features", "updated_at"])

    ended = client_for(person).post(f"/api/v1/public/{makerspace.slug}/presence-sessions/current/end")

    assert ended.status_code == 200
    assert ended.data == {"active": False, "session": None}


def test_membership_on_is_unchanged():
    makerspace = space("selfsvc-on")
    person = user("selfsvc-on-member")
    membership(person, makerspace, status="active")
    responses = _self_service(client_for(person), makerspace)
    assert responses["presence_start"].status_code == 201
    assert responses["waiver"].status_code == 200


# --- 6. delegated verification queue -------------------------------------------


def _verify_space(slug):
    makerspace = space(slug)
    verifier = user(f"{slug}-verifier")
    membership(verifier, makerspace, status="active", can_verify=True)
    pending = user(f"{slug}-pending")
    pending_row = membership(pending, makerspace, status="active")
    return makerspace, verifier, pending_row


def test_delegated_verifier_lists_and_verifies_unverified_members_with_audit():
    makerspace, verifier, pending_row = _verify_space("verify-queue")
    client = client_for(verifier)
    url = reverse("member-verifications", kwargs={"makerspace_id": makerspace.id})

    listed = client.get(url)
    assert listed.status_code == 200
    rows = listed.data["results"]
    assert [row["membership_id"] for row in rows] == [pending_row.pk]  # never their own row
    assert set(rows[0]) == {"membership_id", "username", "display_name", "activated_at"}  # no contact PII

    verified = client.post(reverse("member-verification-verify", kwargs={
        "makerspace_id": makerspace.id, "membership_id": pending_row.pk,
    }))
    assert verified.status_code == 200
    pending_row.refresh_from_db()
    assert pending_row.verified_by_id == verifier.pk
    assert AuditLog.objects.filter(action="membership.verified", target_id=str(pending_row.pk), actor=verifier).exists()
    assert client.get(url).data["results"] == []


def test_member_without_the_capability_gets_no_queue():
    makerspace, _verifier, pending_row = _verify_space("verify-denied")
    plain = user("verify-denied-plain")
    membership(plain, makerspace, status="active")
    client = client_for(plain)

    assert client.get(reverse("member-verifications", kwargs={"makerspace_id": makerspace.id})).status_code == 403
    assert client.post(reverse("member-verification-verify", kwargs={
        "makerspace_id": makerspace.id, "membership_id": pending_row.pk,
    })).status_code == 403


def test_a_verifier_in_one_space_cannot_reach_another():
    _makerspace, verifier, _row = _verify_space("verify-home")
    other, _other_verifier, other_row = _verify_space("verify-other")
    client = client_for(verifier)

    assert client.get(reverse("member-verifications", kwargs={"makerspace_id": other.id})).status_code == 403
    assert client.post(reverse("member-verification-verify", kwargs={
        "makerspace_id": other.id, "membership_id": other_row.pk,
    })).status_code == 403
    other_row.refresh_from_db()
    assert other_row.verified_at is None


def test_the_queue_is_gated_by_the_membership_module():
    makerspace, verifier, _row = _verify_space("verify-off")
    disable_module(makerspace, "membership")
    response = client_for(verifier).get(reverse("member-verifications", kwargs={"makerspace_id": makerspace.id}))
    assert response.status_code == 400 and "module" in response.data


def test_a_manager_can_use_the_same_queue():
    makerspace, _verifier, pending_row = _verify_space("verify-manager")
    boss = manager(makerspace, "verify-manager-boss")
    listed = client_for(boss).get(reverse("member-verifications", kwargs={"makerspace_id": makerspace.id}))
    assert pending_row.pk in [row["membership_id"] for row in listed.data["results"]]
