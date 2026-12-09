from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from apps.audit.services import record
from tests.return_helpers import make_space


@pytest.mark.django_db
def test_historical_unattested_rows_fail_only_an_explicit_strict_verification_range(settings):
    settings.AUDIT_MAC_MASTER_KEY = ""
    space = make_space("audit-verification-range")
    event = record(None, "audit.verification_test", makerspace=space)
    interval = {"start_id": event.pk, "end_id": event.pk, "stdout": StringIO()}

    call_command("verify_audit_macs", **interval)
    with pytest.raises(CommandError, match="1 unattested row"):
        call_command("verify_audit_macs", require_attested=True, **interval)
