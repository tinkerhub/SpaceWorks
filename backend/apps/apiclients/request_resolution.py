"""Atomic approval, credential issuance and rejection for API key requests."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.accounts.models import User
from apps.apiclients.models import ApiClient, ApiKeyRequest
from apps.apiclients.notifications import notify_api_key_request_resolved
from apps.apiclients.scope_registry import LEGACY_SCOPE
from apps.apiclients.services import client_audit_state, sync_makerspace_origins
from apps.audit import services as audit
from apps.makerspaces import limits
from apps.makerspaces.models import Makerspace


@transaction.atomic
def resolve_api_key_request(*, actor, candidate, approve):
    if not (actor.is_superuser and actor.is_active and actor.access_status == User.AccessStatus.ACTIVE):
        raise PermissionDenied("An active superuser must resolve API key requests.")
    makerspace = Makerspace.objects.select_for_update(no_key=True).get(pk=candidate.makerspace_id)
    request = ApiKeyRequest.objects.select_for_update().filter(
        pk=candidate.pk, makerspace=makerspace, status=ApiKeyRequest.Status.PENDING,
    ).first()
    if request is None:
        return None
    client = raw_secret = None
    if approve:
        limits.check_quota(makerspace, "api_clients", adding=1, no_key=True)
        client, raw_secret = ApiClient.issue(
            label=request.label, makerspace=makerspace, allowed_origins=request.allowed_origins,
            created_by=actor, client_type="server", scopes=[LEGACY_SCOPE],
        )
        sync_makerspace_origins(makerspace)
        audit.record(
            actor, "api_client.created", makerspace=makerspace, target=client,
            meta={"before": None, "after": client_audit_state(client), "api_key_request_id": request.pk},
        )
    request.status = ApiKeyRequest.Status.APPROVED if approve else ApiKeyRequest.Status.REJECTED
    request.resolved_by = actor
    request.resolved_at = timezone.now()
    request.save(update_fields=["status", "resolved_by", "resolved_at", "updated_at"])
    meta = {"before": ApiKeyRequest.Status.PENDING, "after": request.status}
    if client is not None:
        meta["api_client_id"] = client.pk
    audit.record(
        actor, f"api_key_request.{request.status}", makerspace=makerspace, target=request,
        meta=meta,
    )
    transaction.on_commit(lambda: notify_api_key_request_resolved(request), robust=True)
    return client, raw_secret
