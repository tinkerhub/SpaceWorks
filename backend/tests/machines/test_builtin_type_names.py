"""Built-in machine type names stay as seeded, not re-derived from their slugs."""

import pytest

from apps.machines.models import MachineType

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(("slug", "name"), [("cnc_router", "CNC Router"), ("cnc_mill", "CNC Mill"), ("3d_printer", "3D Printer")])
def test_builtin_acronyms_keep_their_casing(slug, name):
    assert MachineType.objects.get(makerspace__isnull=True, slug=slug).name == name
