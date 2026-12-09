from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.inventory import archive_quota, availability, public_image_storage
from apps.inventory.models import (
    Category,
    InventoryProduct,
    PublicAvailabilityMode,
    TrackingMode,
)
from apps.makerspaces import limits
from apps.makerspaces.guards import module_enabled
from apps.makerspaces.models import Makerspace

QUANTITY_BUCKET_FIELDS = (
    "total_quantity",
    "available_quantity",
    "reserved_quantity",
    "issued_quantity",
    "damaged_quantity",
    "lost_quantity",
)
CREATE_PROTECTED_BUCKET_FIELDS = (
    "reserved_quantity",
    "issued_quantity",
    "damaged_quantity",
    "lost_quantity",
)


ASSET_UNITS_REQUIRED = (
    "Individual tracking needs the Asset units module. Turn it on for this makerspace "
    "first, or keep the item quantity-tracked."
)


def _asset_units_enabled(makerspace_id):
    """Read the module flag under the makerspace row lock (serializes against uninstall)."""
    locked = Makerspace.objects.select_for_update(no_key=True).get(pk=makerspace_id)
    return module_enabled(locked, "asset_units")


def _require_asset_units(makerspace_id):
    # Without the module there is no way to add units, so an individual item is a dead end.
    if not _asset_units_enabled(makerspace_id):
        raise serializers.ValidationError({"tracking_mode": ASSET_UNITS_REQUIRED})


class InventoryProductAdminSerializer(serializers.ModelSerializer):
    category = serializers.PrimaryKeyRelatedField(
        queryset=Category.objects.all(),
        allow_null=True,
        required=False,
    )
    image_url = serializers.SerializerMethodField()
    item_code = serializers.CharField(read_only=True)
    active_qr_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = InventoryProduct
        fields = [
            "id",
            "makerspace",
            "box",
            "category",
            "item_code",
            "active_qr_id",
            "name",
            "description",
            "image_key",
            "image_url",
            "tracking_mode",
            "total_quantity",
            "available_quantity",
            "reserved_quantity",
            "issued_quantity",
            "damaged_quantity",
            "lost_quantity",
            "needs_fix_quantity",
            "is_public",
            "public_self_checkout_enabled",
            "show_public_count",
            "public_availability_mode",
            "storage_location",
            "is_archived",
            "created_at",
            "updated_at",
        ]
        # makerspace is read-only: it is set from the URL scope on create and must
        # never be reassigned on PATCH, or a manager in one tenant could move a
        # product into another. Box scope is enforced in the view (it knows the
        # authoritative makerspace).
        # needs_fix_quantity is owned by the handover/shelf workflow (never set directly).
        read_only_fields = [
            "id",
            "makerspace",
            "image_key",
            "image_url",
            "needs_fix_quantity",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field({"type": "string", "format": "uri", "nullable": True})
    def get_image_url(self, obj):
        return public_image_storage.public_url(obj.image_key) or None

    def validate_tracking_mode(self, value):
        if value not in TrackingMode.values:
            raise serializers.ValidationError("Invalid tracking mode.")
        return value

    def validate_public_availability_mode(self, value):
        if value not in PublicAvailabilityMode.values:
            raise serializers.ValidationError("Invalid public availability mode.")
        return value


class InventoryProductAdminCreateSerializer(InventoryProductAdminSerializer):
    class Meta(InventoryProductAdminSerializer.Meta):
        read_only_fields = [
            *InventoryProductAdminSerializer.Meta.read_only_fields,
            *CREATE_PROTECTED_BUCKET_FIELDS,
        ]

    def validate(self, attrs):
        rejected = {
            field: "Use the quantity adjustment workflow after creation."
            for field in CREATE_PROTECTED_BUCKET_FIELDS
            if field in self.initial_data
        }
        if rejected:
            raise serializers.ValidationError(rejected)
        total = attrs.get("total_quantity", 0)
        available = attrs.get("available_quantity", 0)
        if attrs.get("tracking_mode") == TrackingMode.INDIVIDUAL:
            if total or available:
                raise serializers.ValidationError({
                    "tracking_mode": "Create individual items with zero stock, then generate verified units in QR Tools."
                })
            return attrs
        # A new quantity item starts with every unit on the shelf. Accepting total >
        # available created stock in no bucket, and the next adjustment (which
        # recomputes total as the bucket sum) silently shrank it.
        if "total_quantity" in attrs and "available_quantity" not in attrs:
            attrs["available_quantity"] = available = total
        elif "available_quantity" in attrs and "total_quantity" not in attrs:
            attrs["total_quantity"] = total = available
        if available != total:
            raise serializers.ValidationError({
                "available_quantity": "A new item starts with every unit available, so total and "
                "available must match. Record damaged or lost units with Adjust quantities after saving."
            })
        return attrs

    def create(self, validated_data):
        # makerspace is injected by the caller's save(): the admin view passes
        # makerspace_id, the procurement move-to-inventory path passes a makerspace
        # instance. Support both so the shared serializer works for either caller.
        makerspace = validated_data.get("makerspace")
        if makerspace is None:
            makerspace = Makerspace.objects.get(pk=validated_data["makerspace_id"])
        with transaction.atomic():
            limits.check_quota(makerspace, "products", adding=1)
            if validated_data.get("tracking_mode") == TrackingMode.INDIVIDUAL:
                _require_asset_units(makerspace.pk)
            return super().create(validated_data)


class InventoryProductAdminUpdateSerializer(InventoryProductAdminSerializer):
    class Meta(InventoryProductAdminSerializer.Meta):
        read_only_fields = [
            *InventoryProductAdminSerializer.Meta.read_only_fields,
            *QUANTITY_BUCKET_FIELDS,
        ]

    def validate(self, attrs):
        rejected = {
            field: "Use the quantity adjustment workflow."
            for field in QUANTITY_BUCKET_FIELDS
            if field in self.initial_data
        }
        if rejected:
            raise serializers.ValidationError(rejected)
        return attrs

    def update(self, instance, validated_data):
        # Re-read under the row lock and save only the edited columns: a plain
        # ModelSerializer.update() saves every column from the unlocked instance and
        # would write back stale quantity buckets over a concurrent issue/return.
        tracking_mode = validated_data.pop("tracking_mode", None)
        with transaction.atomic():
            # Makerspace row before the product row (module_install and quota lock order);
            # an archived item's units are outside the asset quota, so unarchiving re-counts them.
            module_on = True
            if tracking_mode == TrackingMode.INDIVIDUAL:
                module_on = _asset_units_enabled(instance.makerspace_id)
            # Shared with the /control/ change form so both enforce the unarchive quota.
            locked = archive_quota.lock_product(
                instance, unarchiving=validated_data.get("is_archived") is False
            )
            if tracking_mode is not None:
                if (
                    tracking_mode == TrackingMode.INDIVIDUAL
                    and locked.tracking_mode != TrackingMode.INDIVIDUAL
                    and not module_on
                ):
                    raise serializers.ValidationError({"tracking_mode": ASSET_UNITS_REQUIRED})
                locked = availability.change_tracking_mode(locked, tracking_mode)
            for field, value in validated_data.items():
                setattr(locked, field, value)
            if validated_data:
                locked.save(update_fields=[*validated_data, "updated_at"])
            return locked
