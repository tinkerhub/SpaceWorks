"""Durable, caller-scoped retries for operations that create service jobs."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from hashlib import sha256

from django.core.serializers.json import DjangoJSONEncoder
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import ValidationError

from apps.machines.models import MachineServiceRequest
from apps.machines.service_errors import ServiceInvalidTransition


@dataclass(frozen=True)
class ServiceRetry:
    scope_digest: str
    input_digest: str
    authorize_replay: Callable | None = None

    @classmethod
    def from_input(cls, makerspace_id, actor, operation, data):
        return cls._from_scope([makerspace_id, actor.pk, operation], data)

    @classmethod
    def from_checkin(cls, makerspace_id, data, *, authorize_replay):
        return cls._from_scope(
            [makerspace_id, "checked-in-public-submit"], data, authorize_replay=authorize_replay,
        )

    @classmethod
    def _from_scope(cls, scope, data, *, authorize_replay=None):
        key = data.get("idempotency_key")
        if key is None:
            return None
        scope = json.dumps([*scope, key])
        body = json.dumps(
            {name: value for name, value in data.items() if name != "idempotency_key"},
            cls=DjangoJSONEncoder, sort_keys=True,
        )
        digest = sha256(scope.encode()).hexdigest()
        fingerprint = salted_hmac("machine-service-request", body, secret=key, algorithm="sha256")
        return cls(digest, fingerprint.hexdigest(), authorize_replay)

    def find(self, *, locked_actor=None):
        row = MachineServiceRequest.objects.filter(idempotency_scope_digest=self.scope_digest).first()
        if row is not None:
            if row.idempotency_input_digest != self.input_digest:
                raise ServiceInvalidTransition("This idempotency key was already used with different input.")
            if self.authorize_replay is not None:
                return self.authorize_replay(row, locked_actor)
        return row

    def fields(self):
        return {
            "idempotency_scope_digest": self.scope_digest,
            "idempotency_input_digest": self.input_digest,
        }


def replay_attached_submission(retry_input=None):
    """Recover when another submission attaches the same files before this one."""
    def decorate(submit):
        @wraps(submit)
        def run(makerspace, data, actor, *, retry=None, **options):
            if retry is None:
                payload = retry_input(data, **options) if retry_input is not None else data
                retry = ServiceRetry.from_input(makerspace.pk, actor, "public-submit", payload)
            try:
                return submit(makerspace, data, actor, retry=retry, **options)
            except ValidationError as exc:
                if (
                    retry is not None
                    and isinstance(exc.detail, dict)
                    and {"file_id", "file_ids"}.intersection(exc.detail)
                    and (existing := retry.find()) is not None
                ):
                    return existing
                raise
        return run
    return decorate
