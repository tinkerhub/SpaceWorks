from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError

from apps.accounts import rbac
from apps.admin_api.api_client_serializers import ApiIntegrationSettingsSerializer
from apps.admin_api.permissions import IsActiveStaff, require_action
from apps.audit import services as audit
from apps.integrations.integration_settings_validation import (
    SECRET_FIELDS,
    integration_audit_values,
)
from apps.makerspaces.models import Makerspace


@extend_schema(tags=["API clients"], summary="Retrieve or update API integration settings")
class ApiIntegrationSettingsView(generics.RetrieveUpdateAPIView):
    serializer_class = ApiIntegrationSettingsSerializer
    permission_classes = [IsActiveStaff]
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        makerspace_id = self.kwargs["makerspace_id"]
        require_action(self.request.user, rbac.Action.MANAGE_MAKERSPACE, makerspace_id)
        return get_object_or_404(Makerspace, pk=makerspace_id)

    @transaction.atomic
    def perform_update(self, serializer):
        original = serializer.instance
        locked = get_object_or_404(Makerspace.objects.select_for_update(), pk=original.pk)
        require_action(self.request.user, rbac.Action.MANAGE_MAKERSPACE, locked.pk)
        fields = serializer.validated_data
        smtp_endpoint_fields = {"smtp_host", "smtp_port"}
        if fields.keys() & smtp_endpoint_fields and any(
            getattr(original, field) != getattr(locked, field)
            for field in smtp_endpoint_fields - fields.keys()
        ):
            # The endpoint was checked outside the transaction. Refuse to write
            # a combined endpoint that was never validated against DNS.
            raise ValidationError({"smtp_host": "SMTP settings changed. Reload and retry."})
        serializer.instance = locked
        before = integration_audit_values(locked, fields)
        instance = serializer.save()
        after = integration_audit_values(instance, fields)
        audit.record(
            self.request.user,
            "api_integration.updated",
            makerspace=instance,
            target=instance,
            meta={
                "before": before,
                "after": after,
                "credential_fields_updated": sorted(fields.keys() & set(SECRET_FIELDS)),
            },
        )
