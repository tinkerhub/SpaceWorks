"""Shared setup for the inventory edit-flow suite.

Every handover in these flows uploads evidence. Finalizing an upload talks to object
storage, so it is replaced with a successful validation (the pattern test_issue.py and
test_admin_direct_loans.py use); the public self-checkout routes also need API-client
auth off, exactly like test_public_self_checkout.py.
"""

from unittest.mock import Mock

import pytest

from apps.evidence.storage import EvidenceValidationResult


@pytest.fixture(autouse=True)
def evidence_storage_and_public_routes(monkeypatch, settings):
    settings.STORAGE_PRESIGN_METHOD = "post"
    settings.API_CLIENT_AUTH_REQUIRED = False
    monkeypatch.setattr(
        "apps.evidence.storage.finalize_upload",
        Mock(side_effect=lambda evidence, max_bytes: EvidenceValidationResult(size=123, content_type="image/png")),
    )
    monkeypatch.setattr("apps.evidence.storage.delete_object", Mock())
