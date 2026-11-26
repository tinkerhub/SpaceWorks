from django.db.models import Count, Q

from apps.admin_api.bulk_import_rows import (
    QUANTITY_BUCKET_FIELDS,
    _create_bucket_errors,
    _default_mapping,
    _normalize_row,
    apply_create_defaults,
)
from apps.inventory.models import InventoryProduct

QUANTITIES_IGNORED_WARNING = (
    "Quantities are ignored for an existing item; use the adjust-quantities workflow to change stock."
)
ARCHIVED_MATCH_WARNING = "Matches an archived item; it will be updated but stays archived."


def shared_name_message(count):
    # Rows are matched by exact name only (the import has no item-code column), so the
    # only way to make the row unambiguous is to rename one of the existing items.
    return f"{count} items share this name; rename one so the import can tell them apart."


def _existing_matches(makerspace, rows, mapping):
    """Existing products per imported name: how many share it, and whether any is archived."""
    name_column = mapping.get("name")
    if not name_column:
        return {}
    names = {row.get(name_column) for row in rows if row.get(name_column)}
    matches = (
        InventoryProduct.objects.filter(makerspace=makerspace, name__in=names)
        .values("name")
        .annotate(count=Count("id"), archived=Count("id", filter=Q(is_archived=True)))
    )
    return {match["name"]: match for match in matches}


def preview_import(makerspace, rows, mapping, progress_callback=None):
    mapping = mapping or _default_mapping(rows)
    mapped = []
    errors = []
    warnings = []
    existing = _existing_matches(makerspace, rows, mapping)
    first_row_for_name = {}
    for offset, row in enumerate(rows, start=1):
        index = offset + 1
        normalized, row_errors, row_warnings = _normalize_row(makerspace, row, mapping)
        name = normalized.get("name")
        match = existing.get(name)
        action = "error" if not name else ("update" if match else "create")
        if name:
            if name in first_row_for_name:
                row_errors["name"] = (
                    f"Row {first_row_for_name[name]} already uses this name; "
                    "each item can appear once per import."
                )
            else:
                first_row_for_name[name] = index
        if match and match["count"] > 1:
            row_errors["name"] = shared_name_message(match["count"])
        if action == "create":
            apply_create_defaults(normalized)
            row_errors.update(_create_bucket_errors(normalized))
        elif action == "update":
            if match["archived"]:
                row_warnings["archived"] = ARCHIVED_MATCH_WARNING
            if any(mapping.get(field) for field in QUANTITY_BUCKET_FIELDS):
                row_warnings["quantities"] = QUANTITIES_IGNORED_WARNING
        if row_errors:
            errors.append({"row": index, "errors": row_errors})
        if row_warnings:
            warnings.append({"row": index, "warnings": row_warnings})
        if progress_callback:
            progress_callback(offset, len(rows))
        if row_errors:
            action = "error"
        mapped.append({
            "row": index,
            "action": action,
            "data": normalized,
            "warnings": row_warnings,
        })
    return {
        "mapping": mapping,
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "rows": mapped,
        "summary": {
            "create": sum(1 for item in mapped if item["action"] == "create"),
            "update": sum(1 for item in mapped if item["action"] == "update"),
            "errors": len(errors),
            "warnings": len(warnings),
            "total": len(mapped),
        },
    }
