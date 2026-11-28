"""Fixtures for the deployment-profile guards.

Evidence finalisation talks to object storage, so it is replaced with a successful
validation exactly as `tests/inventory_edit_flows/conftest.py` does; public routes run
with API-client auth off, as the other public-route suites do. The deployment carries a
check-in roster URL (Kochi's `checked_in` policy cannot be selected without one); the
roster itself is faked per test with `tinkerspace.roster`. Throttle counters and the
lookup's roster cache live in the shared cache, so it is cleared around every test, as
`tests/checkin/` does.
"""

from unittest.mock import Mock

import pytest
from django.core.cache import cache

from apps.evidence.storage import EvidenceValidationResult
from tests.deployment_profiles.tinkerspace import ROSTER_URL, build_tinkerspace
from tests.deployment_profiles.tinkerspace_calicut import build_calicut


@pytest.fixture(autouse=True)
def evidence_storage_and_public_routes(monkeypatch, settings):
    settings.STORAGE_PRESIGN_METHOD = "post"
    settings.API_CLIENT_AUTH_REQUIRED = False
    settings.CHECKIN_API_URL = ROSTER_URL
    monkeypatch.setattr(
        "apps.evidence.storage.finalize_upload",
        Mock(side_effect=lambda evidence, max_bytes: EvidenceValidationResult(size=123, content_type="image/png")),
    )
    monkeypatch.setattr("apps.evidence.storage.delete_object", Mock())
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def tinkerspace(db):
    return build_tinkerspace()


@pytest.fixture
def calicut(db):
    return build_calicut()
