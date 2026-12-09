"""Public, deliberately PII-free projections for the printer service pack."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.machines.models import MachineServiceRequest


_KERNEL_STATUSES = MachineServiceRequest.Status
_PRINTER_STATUS_CHOICES = [
    ("printing", "Printing") if status == _KERNEL_STATUSES.IN_PROGRESS else (status, label)
    for status, label in _KERNEL_STATUSES.choices
]


class PublicPrinterQueueSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField()


class PublicPrinterPoolSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    material = serializers.CharField()
    color = serializers.CharField()


class PublicPrinterUploadSerializer(serializers.Serializer):
    checkin_mid = serializers.IntegerField(required=False, allow_null=True)
    name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    queue_id = serializers.IntegerField(required=False, allow_null=True)
    kind = serializers.ChoiceField(choices=["stl", "screenshot"])
    filename = serializers.CharField(max_length=255)
    content_type = serializers.CharField(required=False, allow_blank=True, max_length=128)

    def validate(self, attrs):
        if self.context.get("checkin_submission", False) and not attrs.get(
            "name", ""
        ).strip():
            raise serializers.ValidationError({"name": "This field is required."})
        return attrs


class PublicPrinterSubmitSerializer(serializers.Serializer):
    idempotency_key = serializers.CharField(required=False, max_length=128)
    website = serializers.CharField(required=False, allow_blank=True)
    checkin_mid = serializers.IntegerField(required=False, allow_null=True)
    name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    queue_id = serializers.IntegerField(required=False, allow_null=True)
    title = serializers.CharField(max_length=200)
    project_brief = serializers.CharField(required=False, allow_blank=True)
    preferred_settings = serializers.JSONField(required=False, allow_null=True)
    material = serializers.CharField(required=False, allow_blank=True, max_length=100)
    color = serializers.CharField(required=False, allow_blank=True, max_length=100)
    consumable_pool_id = serializers.IntegerField(required=False, allow_null=True)
    estimated_filament_grams = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=0, required=False, allow_null=True)
    quantity = serializers.IntegerField(min_value=1, default=1)
    source_link = serializers.URLField(required=False, allow_blank=True, max_length=200)
    file_ids = serializers.ListField(child=serializers.IntegerField(), required=False, allow_empty=True, default=list)

    def validate(self, attrs):
        if self.context.get("checkin_submission", False) and not attrs.get(
            "name", ""
        ).strip():
            raise serializers.ValidationError({"name": "This field is required."})
        return attrs


class PublicPrinterSubmitResponseSerializer(serializers.Serializer):
    public_token = serializers.UUIDField()
    status = serializers.ChoiceField(choices=_KERNEL_STATUSES.choices)


class PublicPrinterStatusSerializer(serializers.Serializer):
    """The token endpoint's complete field allowlist.  Do not add contact fields."""

    public_token = serializers.UUIDField()
    status = serializers.ChoiceField(choices=_PRINTER_STATUS_CHOICES)
    title = serializers.CharField()
    created_at = serializers.DateTimeField()
    accepted_at = serializers.DateTimeField(allow_null=True)
    started_at = serializers.DateTimeField(allow_null=True)
    completed_at = serializers.DateTimeField(allow_null=True)
    estimated_minutes = serializers.IntegerField()
    queue_position = serializers.SerializerMethodField()
    queue_approved_ahead = serializers.SerializerMethodField()
    queue_awaiting_review_ahead = serializers.SerializerMethodField()

    @extend_schema_field({"type": "integer", "nullable": True})
    def get_queue_position(self, obj):
        counts = self.context.get("queue_counts", {}).get(obj.id)
        return counts["position"] if counts else None

    @extend_schema_field({"type": "integer", "nullable": True})
    def get_queue_approved_ahead(self, obj):
        counts = self.context.get("queue_counts", {}).get(obj.id)
        return counts["approved_ahead"] if counts else None

    @extend_schema_field({"type": "integer", "nullable": True})
    def get_queue_awaiting_review_ahead(self, obj):
        counts = self.context.get("queue_counts", {}).get(obj.id)
        return counts["awaiting_review_ahead"] if counts else None
