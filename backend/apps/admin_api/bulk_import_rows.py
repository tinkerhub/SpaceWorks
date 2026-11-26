from django.db.models import Q

from apps.boxes.models import Box
from apps.inventory.models import Category, InventoryProduct, PublicAvailabilityMode, TrackingMode


def find_category(makerspace, value):
    """A category named ``value``, or whose code is ``value`` ("MCU")."""
    return (
        Category.objects.filter(makerspace=makerspace)
        .filter(Q(name__iexact=value) | Q(code=value.upper()))
        .order_by("-code")
        .first()
    )


REQUIRED_FIELDS = {"name", "total_quantity", "available_quantity"}
OPTIONAL_FIELDS = {
    "description",
    "image_key",
    "tracking_mode",
    "is_public",
    "public_self_checkout_enabled",
    "show_public_count",
    "public_availability_mode",
    "storage_location",
    "category",
    "box_code",
    "reserved_quantity",
    "issued_quantity",
    "damaged_quantity",
    "lost_quantity",
}
VALID_FIELDS = REQUIRED_FIELDS | OPTIONAL_FIELDS
QUANTITY_BUCKET_FIELDS = {
    "total_quantity",
    "available_quantity",
    "reserved_quantity",
    "issued_quantity",
    "damaged_quantity",
    "lost_quantity",
}
# Stock that only the request/handover/return workflows may create: a new product
# cannot arrive with phantom reservations, loans or losses no workflow ever recorded.
CREATE_PROTECTED_BUCKET_FIELDS = (
    "reserved_quantity",
    "issued_quantity",
    "damaged_quantity",
    "lost_quantity",
)
# Well inside PositiveIntegerField, so a typo is a row error rather than a DB failure
# that aborts the whole import.
MAX_IMPORT_QUANTITY = 1_000_000
DETAIL_WARNING_FIELDS = {"description", "storage_location", "category", "image_key"}


def _default_mapping(rows):
    if not rows:
        return {}
    lower = {str(key).strip().lower(): key for key in rows[0].keys()}
    return {field: lower[field] for field in VALID_FIELDS if field in lower}


def _normalize_row(makerspace, row, mapping):
    data = {}
    errors = {}
    warnings = {}
    for field in VALID_FIELDS:
        column = mapping.get(field)
        if column:
            data[field] = row.get(column)
    for field in REQUIRED_FIELDS:
        if data.get(field) in {None, ""}:
            errors[field] = "This field is required."
    for field in DETAIL_WARNING_FIELDS:
        column = mapping.get(field)
        if column and data.get(field) in {None, ""}:
            warnings[field] = "Optional detail is blank."

    for field in [
        "total_quantity",
        "available_quantity",
        "reserved_quantity",
        "issued_quantity",
        "damaged_quantity",
        "lost_quantity",
    ]:
        if field in data:
            data[field] = _int_value(data[field], field, errors)
    data.setdefault("reserved_quantity", 0)
    data.setdefault("issued_quantity", 0)
    data.setdefault("damaged_quantity", 0)
    data.setdefault("lost_quantity", 0)

    for field in ["is_public", "public_self_checkout_enabled", "show_public_count"]:
        if field in data:
            data[field] = _bool_value(data[field])
    # No defaults for the settings columns here: an UPDATE writes only what the file
    # mapped, so an unmapped column never resets a hidden item to public or empties its
    # box. Defaults are filled in for CREATE rows only (`apply_create_defaults`).
    if "tracking_mode" in data and data["tracking_mode"] not in TrackingMode.values:
        errors["tracking_mode"] = "Invalid tracking mode."
    if (
        "public_availability_mode" in data
        and data["public_availability_mode"] not in PublicAvailabilityMode.values
    ):
        errors["public_availability_mode"] = "Invalid public availability mode."

    total_used = sum(
        data.get(field, 0)
        for field in [
            "available_quantity",
            "reserved_quantity",
            "issued_quantity",
            "damaged_quantity",
            "lost_quantity",
        ]
    )
    if "total_quantity" in data and total_used > data["total_quantity"]:
        errors["total_quantity"] = "Quantity buckets cannot exceed total quantity."

    # `box_id` is present only when the box_code column was mapped; a mapped blank cell
    # clears the box, an unmapped column leaves it alone.
    if "box_code" in data:
        box_code = data.pop("box_code")
        data["box_id"] = None
        if box_code:
            box = Box.objects.filter(makerspace=makerspace, code=box_code).first()
            if box is None:
                errors["box_code"] = "Box code does not exist in this makerspace."
            else:
                data["box_id"] = box.id
    image_key = str(data.get("image_key") or "").strip()
    if image_key and not image_key.startswith(f"items/{makerspace.id}/"):
        errors["image_key"] = "Image key must belong to this makerspace."
    data["image_key"] = image_key

    category_name = str(data.pop("category", "") or "").strip()
    if category_name:
        category = find_category(makerspace, category_name)
        data["category_name"] = category_name
        data["category_id"] = category.id if category else None
    return data, errors, warnings


CREATE_DEFAULTS = {
    "is_public": True,
    "public_self_checkout_enabled": False,
    "show_public_count": False,
    "tracking_mode": TrackingMode.QUANTITY,
    "public_availability_mode": PublicAvailabilityMode.STATUS_ONLY,
    "box_id": None,
}


def apply_create_defaults(normalized):
    """Fill the settings a new product needs; never applied to an existing one."""
    for field, value in CREATE_DEFAULTS.items():
        normalized.setdefault(field, value)


def _int_value(value, field, errors):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        errors[field] = "Must be an integer."
        return 0
    if parsed < 0:
        errors[field] = "Must be non-negative."
    elif parsed > MAX_IMPORT_QUANTITY:
        errors[field] = f"Must be at most {MAX_IMPORT_QUANTITY}."
    return parsed


def _bool_value(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _existing_names(makerspace, rows, mapping):
    name_column = mapping.get("name")
    if not name_column:
        return set()
    names = [row.get(name_column) for row in rows if row.get(name_column)]
    return set(
        InventoryProduct.objects.filter(
            makerspace=makerspace,
            name__in=names,
        ).values_list("name", flat=True)
    )


def _row_action(normalized, existing_names):
    name = normalized.get("name")
    if not name:
        return "error"
    return "update" if name in existing_names else "create"


def _create_bucket_errors(normalized):
    errors = {
        field: "A new product cannot be imported with this stock; record it through the workflows."
        for field in CREATE_PROTECTED_BUCKET_FIELDS
        if normalized.get(field)
    }
    # An individual-tracked product's counts are derived from its asset rows, and an
    # import creates none: any quantity here would be phantom stock the next reconcile
    # silently zeroes. The units must be generated (with their QR codes) afterwards.
    if normalized.get("tracking_mode") == TrackingMode.INDIVIDUAL:
        errors.update({
            field: (
                "Individual-tracked items are imported with 0 here; "
                "generate their units with QR codes after the import."
            )
            for field in ("total_quantity", "available_quantity")
            if normalized.get(field)
        })
    elif not errors and normalized.get("total_quantity", 0) != normalized.get("available_quantity", 0):
        # Same rule as the create API: anything else would leave units in no bucket,
        # which the next adjustment silently drops from the total.
        errors["available_quantity"] = (
            "A new item starts with every unit available, so total and available must match. "
            "Record damaged or lost units with Adjust quantities after the import."
        )
    return errors
