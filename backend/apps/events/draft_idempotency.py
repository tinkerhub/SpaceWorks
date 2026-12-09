"""Scope draft retry keys to the creator and makerspace under the creation lock."""

import json

from django.core.serializers.json import DjangoJSONEncoder
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import ValidationError

from apps.audit.models import AuditLog
from apps.events.exceptions import EventInvalidTransition


def draft_replay(event, actor, key):
    if key is None:
        return None, {}
    if not (1 <= len(key) <= 128 and key.isascii() and key.isprintable() and not any(c.isspace() for c in key)):
        raise ValidationError({"idempotency_key": "Use 1 to 128 printable characters without spaces."})
    from apps.events.services import EVENT_FIELDS

    key_digest = salted_hmac("events.draft_idempotency_key", key, algorithm="sha256").hexdigest()
    canonical = json.dumps(
        {field: getattr(event, field) for field in EVENT_FIELDS},
        cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":"),
    )
    payload_digest = salted_hmac("events.draft_idempotency_payload", canonical, algorithm="sha256").hexdigest()
    previous = AuditLog.objects.filter(
        actor=actor, makerspace=event.makerspace, action="event.created",
        target_type=event._meta.label_lower, meta__idempotency_key=key_digest,
    ).first()
    if previous is None:
        return None, {"idempotency_key": key_digest, "idempotency_payload": payload_digest}
    if previous.meta["idempotency_payload"] != payload_digest:
        raise EventInvalidTransition("This idempotency key was used for a different draft.")
    existing = type(event).objects.filter(pk=previous.target_id, makerspace=event.makerspace).first()
    if existing is None:
        raise EventInvalidTransition("The draft for this idempotency key was deleted.")
    return existing, {}
