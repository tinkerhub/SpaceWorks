import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import override_settings

from apps.hardware_requests.models import HardwareRequest
from apps.audit.models import AuditLog
from apps.makerspaces.models import Makerspace


pytestmark = pytest.mark.django_db


def make_request():
    space = Makerspace.objects.create(name="Backfill Space", slug="backfill-space")
    user = get_user_model().objects.create_user(username="backfill-user")
    return space, HardwareRequest.objects.create(makerspace=space, requester=user, requester_username="backfill-user", requester_name="Backfill Name", requester_contact_email="backfill@example.test", requester_contact_phone="123")


def test_dry_run_is_key_free_and_mutation_requires_the_flag():
    space, row = make_request()
    call_command("backfill_scoped_pii", makerspace=space.pk, model="hardware_requests.HardwareRequest", dry_run=True)
    row.refresh_from_db()
    assert row.requester_name == "Backfill Name"
    with pytest.raises(Exception):
        call_command("backfill_scoped_pii", makerspace=space.pk, model="hardware_requests.HardwareRequest")


def test_backfill_encrypts_only_registered_fields():
    from tests.encryption.conftest import enabled_encryption

    space, row = make_request()
    with enabled_encryption():
        call_command("backfill_scoped_pii", makerspace=space.pk, model="hardware_requests.HardwareRequest", batch_size=1)
        row.refresh_from_db()
        assert row.requester_name == "Backfill Name"
        assert row.requested_for == ""
        event = AuditLog.objects.get(action="pii.backfill_batch", makerspace=space)
        assert event.meta["checkpoint"] == row.pk
        assert event.meta["rows"] == 1
        assert "Backfill Name" not in str(event.meta)


def test_verify_refuses_an_envelope_whose_dek_is_disabled():
    from apps.encryption.services import disable_dek
    from tests.encryption.conftest import enabled_encryption

    space, _row = make_request()
    with enabled_encryption():
        label = "hardware_requests.HardwareRequest"
        call_command("backfill_scoped_pii", makerspace=space.pk, model=label)
        disable_dek(space.pk)
        with pytest.raises(CommandError, match="verification failed"):
            call_command("backfill_scoped_pii", makerspace=space.pk, model=label, verify_only=True)


@pytest.mark.parametrize("label", [
    "events.EventFeedbackResponse", "events.EventAttendanceCertificate",
])
def test_event_snapshot_verification_uses_the_registry_relationship(label):
    space, _row = make_request()
    call_command("backfill_scoped_pii", makerspace=space.pk, model=label, verify_only=True)
