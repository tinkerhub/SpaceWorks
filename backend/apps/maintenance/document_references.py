from django.core.exceptions import FieldError
from django.db import DatabaseError

from apps.evidence.storage import StorageUnavailable
from apps.object_storage_references import has_key_reference


def other_private_reference_exists(document):
    """Distinguish a confirmed surviving owner from a failed reference check."""
    try:
        return has_key_reference(
            "private", document.object_key,
            exclude=(document._meta.label_lower, "object_key", document.pk),
        )
    except (LookupError, FieldError, DatabaseError) as exc:
        raise StorageUnavailable from exc
