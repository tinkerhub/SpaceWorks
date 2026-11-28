"""Bulk import UPDATE writes only mapped columns; ambiguous names are per-row errors."""
import pytest

from apps.inventory.models import InventoryProduct, PublicAvailabilityMode
from tests.return_helpers import authenticated_client, make_box, make_member, make_product, make_space

pytestmark = pytest.mark.django_db


def _post(admin, makerspace, kind, rows):
    return authenticated_client(admin).post(
        f"/api/v1/admin/makerspace/{makerspace.id}/inventory/import/{kind}",
        {"rows": rows},
        format="json",
    )


def test_update_with_only_name_and_quantity_keeps_every_unmapped_setting():
    makerspace = make_space("bulk-update-keeps")
    admin = make_member("bulk-update-keeps-admin", makerspace)
    box = make_box(makerspace)
    product = make_product(
        makerspace,
        name="Hidden Drill",
        is_public=False,
        public_self_checkout_enabled=True,
        show_public_count=True,
        public_availability_mode=PublicAvailabilityMode.EXACT_COUNT,
        box=box,
    )
    rows = [{"name": "Hidden Drill", "total_quantity": "1", "available_quantity": "1"}]

    preview = _post(admin, makerspace, "preview", rows)
    applied = _post(admin, makerspace, "apply", rows)

    assert preview.status_code == 200
    data = preview.data["rows"][0]["data"]
    assert preview.data["rows"][0]["action"] == "update"
    for field in ("is_public", "public_self_checkout_enabled", "show_public_count", "box_id"):
        assert field not in data
    assert applied.data["updated"] == 1
    product.refresh_from_db()
    assert product.is_public is False
    assert product.public_self_checkout_enabled is True
    assert product.show_public_count is True
    assert product.public_availability_mode == PublicAvailabilityMode.EXACT_COUNT
    assert product.box_id == box.id


def test_update_writes_mapped_settings_and_a_blank_mapped_box_clears_it():
    makerspace = make_space("bulk-update-mapped")
    admin = make_member("bulk-update-mapped-admin", makerspace)
    product = make_product(makerspace, name="Saw", is_public=True, box=make_box(makerspace))

    response = _post(admin, makerspace, "apply", [
        {"name": "Saw", "total_quantity": "1", "available_quantity": "1", "is_public": "no", "box_code": ""},
    ])

    assert response.data["updated"] == 1
    product.refresh_from_db()
    assert product.is_public is False
    assert product.box_id is None


def test_create_still_gets_the_defaults():
    makerspace = make_space("bulk-create-defaults")
    admin = make_member("bulk-create-defaults-admin", makerspace)

    preview = _post(admin, makerspace, "preview", [{"name": "New Lamp", "total_quantity": "2", "available_quantity": "2"}])

    data = preview.data["rows"][0]["data"]
    assert preview.data["rows"][0]["action"] == "create"
    assert data["is_public"] is True
    assert data["public_availability_mode"] == PublicAvailabilityMode.STATUS_ONLY
    assert data["box_id"] is None


def test_update_warns_that_quantities_are_ignored():
    makerspace = make_space("bulk-update-qty-warn")
    admin = make_member("bulk-update-qty-warn-admin", makerspace)
    product = make_product(makerspace, name="Meter", total_quantity=5, available_quantity=5)

    response = _post(admin, makerspace, "apply", [{"name": "Meter", "total_quantity": "9", "available_quantity": "9"}])

    assert response.data["updated"] == 1
    assert "adjust-quantities" in response.data["warnings"][0]["warnings"]["quantities"]
    product.refresh_from_db()
    assert product.total_quantity == 5


def test_existing_duplicate_names_are_a_row_error_not_a_500():
    makerspace = make_space("bulk-dup-existing")
    admin = make_member("bulk-dup-existing-admin", makerspace)
    make_product(makerspace, name="Cable")
    make_product(makerspace, name="Cable")
    rows = [
        {"name": "Cable", "total_quantity": "1", "available_quantity": "1"},
        {"name": "Clamp", "total_quantity": "1", "available_quantity": "1"},
    ]

    preview = _post(admin, makerspace, "preview", rows)
    applied = authenticated_client(admin).post(
        f"/api/v1/admin/makerspace/{makerspace.id}/inventory/import/apply",
        {"rows": rows},
        format="json",
    )

    assert preview.status_code == 200
    assert preview.data["errors"][0]["row"] == 2
    assert "2 items share this name" in preview.data["errors"][0]["errors"]["name"]
    assert applied.status_code == 200
    assert applied.data["applied"] is False


def test_duplicate_name_within_the_file_is_flagged_at_preview():
    makerspace = make_space("bulk-dup-file")
    admin = make_member("bulk-dup-file-admin", makerspace)

    preview = _post(admin, makerspace, "preview", [
        {"name": "Vise", "total_quantity": "1", "available_quantity": "1"},
        {"name": "Vise", "total_quantity": "2", "available_quantity": "2"},
    ])

    assert [row["action"] for row in preview.data["rows"]] == ["create", "error"]
    assert "Row 2 already uses this name" in preview.data["errors"][0]["errors"]["name"]


def test_matching_an_archived_item_is_called_out():
    makerspace = make_space("bulk-archived-match")
    admin = make_member("bulk-archived-match-admin", makerspace)
    make_product(makerspace, name="Old Router", is_archived=True)

    preview = _post(admin, makerspace, "preview", [{"name": "Old Router", "total_quantity": "1", "available_quantity": "1"}])

    assert preview.data["rows"][0]["action"] == "update"
    assert "archived" in preview.data["warnings"][0]["warnings"]


def test_apply_time_duplicate_is_a_row_error(monkeypatch):
    # A same-named product appearing between preview and write must not 500 the import.
    from apps.admin_api import bulk_import_apply

    makerspace = make_space("bulk-dup-race")
    admin = make_member("bulk-dup-race-admin", makerspace)
    original = bulk_import_apply.preview_import

    def preview_then_duplicate(*args, **kwargs):
        result = original(*args, **kwargs)
        make_product(makerspace, name="Race")
        make_product(makerspace, name="Race")
        return result

    monkeypatch.setattr(bulk_import_apply, "preview_import", preview_then_duplicate)

    response = _post(admin, makerspace, "apply", [{"name": "Race", "total_quantity": "1", "available_quantity": "1"}])

    assert response.status_code == 200
    assert response.data["partial"] is True
    assert "share this name" in response.data["errors"][0]["errors"]["__all__"]


def test_create_row_needs_total_equal_to_available():
    makerspace = make_space("bulk-create-uneven")
    admin = make_member("bulk-create-uneven-admin", makerspace)

    preview = _post(admin, makerspace, "preview", [{"name": "Scope", "total_quantity": "10", "available_quantity": "7"}])

    assert preview.status_code == 200
    assert "available_quantity" in preview.data["errors"][0]["errors"]


def test_create_row_that_meets_an_item_added_since_preview_updates_only_mapped_columns():
    from django.db import transaction

    from apps.admin_api.bulk_import_apply import _apply_import_row
    from apps.admin_api.bulk_import_preview import preview_import

    makerspace = make_space("bulk-create-race")
    admin = make_member("bulk-create-race-admin", makerspace)
    box = make_box(makerspace)
    rows = [{"name": "Late Lamp", "total_quantity": "1", "available_quantity": "1"}]
    preview = preview_import(makerspace, rows, None)
    assert preview["rows"][0]["action"] == "create"
    product = make_product(makerspace, name="Late Lamp", is_public=False, box=box)

    with transaction.atomic():
        assert _apply_import_row(admin, makerspace, preview["rows"][0], preview["mapping"], None, None) is False

    product.refresh_from_db()
    assert (product.is_public, product.box_id) == (False, box.pk)
