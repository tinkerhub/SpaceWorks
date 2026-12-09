from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.operations.serializers_health import (
    ContainerAssetSummarySerializer,
    ContainerProductSummarySerializer,
    EmptySerializer,
    GenericObjectSerializer,
    HealthSerializer,
    ReadinessSerializer,
)

from apps.boxes.models import Box, QrCode
from apps.boxes.serializers import BoxSerializer, QrCodeSerializer
from apps.inventory.models import InventoryAsset, InventoryProduct
from apps.operations.models import (
    InventoryAdjustment,
    QrPrintBatch,
    QrPrintBatchItem,
    StockTransfer,
    StockTransferLine,
)
from apps.operations.serializers_stocktake import (  # noqa: F401 - re-exported barrel
    StocktakeCreateSerializer,
    StocktakeLineInputSerializer,
    StocktakeLineSerializer,
    StocktakeScanInputSerializer,
    StocktakeScanResultSerializer,
    StocktakeSerializer,
)


class ContainerContentsSerializer(serializers.Serializer):
    container = BoxSerializer()
    products = ContainerProductSummarySerializer(many=True)
    assets = ContainerAssetSummarySerializer(many=True)
    children = BoxSerializer(many=True)


class ContainerScanHistoryItemSerializer(serializers.Serializer):
    id = serializers.CharField()
    source = serializers.CharField()
    context = serializers.CharField()
    actor = serializers.IntegerField(allow_null=True)
    created_at = serializers.DateTimeField()


class ContainerHistorySerializer(serializers.Serializer):
    container = serializers.IntegerField()
    scans = ContainerScanHistoryItemSerializer(many=True)


class AnalyticsSummaryCountersSerializer(serializers.Serializer):
    products = serializers.IntegerField()
    assets = serializers.IntegerField()
    active_loans = serializers.IntegerField()
    available_quantity = serializers.IntegerField()
    issued_quantity = serializers.IntegerField()
    damaged_quantity = serializers.IntegerField()
    missing_quantity = serializers.IntegerField()


class DeploymentSummaryRowSerializer(AnalyticsSummaryCountersSerializer):
    makerspace_id = serializers.IntegerField()


class AnalyticsSummarySerializer(AnalyticsSummaryCountersSerializer):
    results = DeploymentSummaryRowSerializer(
        many=True, required=False, help_text="Per-makerspace rows for deployment summaries.",
    )


class ReportRowsSerializer(serializers.Serializer):
    rows = serializers.ListField(child=serializers.ListField(child=serializers.CharField(allow_blank=True, allow_null=True)))


class LedgerUnitSerializer(serializers.Serializer):
    asset_tag = serializers.CharField()
    serial_number = serializers.CharField(allow_blank=True)


class LedgerRowSerializer(serializers.Serializer):
    source = serializers.ChoiceField(choices=["request", "self_checkout", "direct_handout"])
    item_name = serializers.CharField()
    container = serializers.CharField(allow_null=True, allow_blank=True, required=False)
    holder = serializers.CharField(allow_blank=True)
    quantity = serializers.IntegerField()
    units = LedgerUnitSerializer(many=True)
    target_label = serializers.CharField(
        allow_blank=True,
        allow_null=True,
        required=False,
    )
    since = serializers.DateTimeField(allow_null=True)
    due = serializers.DateTimeField(allow_null=True)
    makerspace_id = serializers.IntegerField()
    reference_id = serializers.IntegerField()
    status = serializers.CharField()


class LedgerResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True, required=False)
    previous = serializers.CharField(allow_null=True, required=False)
    results = LedgerRowSerializer(many=True)


class AssetGenerateItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    asset_tag = serializers.CharField()
    qr = QrCodeSerializer()


class AssetGenerateResultSerializer(serializers.Serializer):
    assets = AssetGenerateItemSerializer(many=True)
    print_batch_id = serializers.IntegerField(allow_null=True)


class QrPrintBatchItemResultSerializer(serializers.Serializer):
    id = serializers.IntegerField()


class StockTransferLineInputSerializer(serializers.Serializer):
    product_id = serializers.IntegerField(required=False)
    asset_id = serializers.IntegerField(required=False)
    quantity = serializers.IntegerField(min_value=1, default=1)
    from_status = serializers.ChoiceField(choices=InventoryAsset.Status.choices, required=False, allow_blank=True)
    to_status = serializers.ChoiceField(choices=InventoryAsset.Status.choices, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if bool(attrs.get("product_id")) == bool(attrs.get("asset_id")):
            raise serializers.ValidationError("Provide exactly one of product_id or asset_id.")
        if attrs.get("asset_id") and attrs["quantity"] != 1:
            raise serializers.ValidationError({"quantity": "An asset line must have quantity 1."})
        return attrs


class StockTransferCreateSerializer(serializers.Serializer):
    idempotency_key = serializers.UUIDField(
        required=False, help_text="Use a new key for each transfer and reuse it on retry. Each request without a key creates a transfer.",
    )
    source_container_id = serializers.IntegerField(required=False, allow_null=True)
    destination_container_id = serializers.IntegerField(required=False, allow_null=True)
    destination_makerspace_id = serializers.IntegerField(required=False, allow_null=True)
    reason = serializers.CharField(allow_blank=False)
    lines = StockTransferLineInputSerializer(many=True, allow_empty=False)


class StockTransferLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = StockTransferLine
        fields = ["id", "product", "asset", "quantity", "from_status", "to_status", "notes"]


class StockTransferSerializer(serializers.ModelSerializer):
    lines = StockTransferLineSerializer(many=True, read_only=True)

    class Meta:
        model = StockTransfer
        fields = [
            "id",
            "makerspace",
            "source_container",
            "destination_container",
            "source_makerspace",
            "destination_makerspace",
            "created_by",
            "reason",
            "status",
            "created_at",
            "applied_at",
            "lines",
        ]


class InventoryAdjustmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryAdjustment
        fields = [
            "id",
            "makerspace",
            "stocktake",
            "transfer",
            "product",
            "asset",
            "delta_available",
            "delta_damaged",
            "delta_lost",
            "reason",
            "created_by",
            "created_at",
        ]


class ContainerMoveSerializer(serializers.Serializer):
    parent_id = serializers.IntegerField(required=False, allow_null=True)
    label = serializers.CharField(required=False)
    location = serializers.CharField(required=False, allow_blank=True)
    description = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)


class AssetGenerateSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=1, max_value=200)
    name_prefix = serializers.CharField(max_length=154, required=False, allow_blank=True)
    serial_numbers = serializers.ListField(child=serializers.CharField(max_length=100), required=False)
    print_batch_id = serializers.IntegerField(required=False, allow_null=True)
    create_print_batch = serializers.BooleanField(default=False)
    add_units = serializers.BooleanField(
        default=False,
        help_text=(
            "false (QR Tools): label units that have no active QR first; only the rest of `count` "
            "creates new units. true (Add units): create exactly `count` new units; unlabelled "
            "existing units are labelled too but do not use up the count."
        ),
    )


class QrPrintBatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = QrPrintBatch
        fields = ["id", "makerspace", "title", "status", "created_by", "created_at", "printed_at"]


class QrPrintBatchItemSerializer(serializers.ModelSerializer):
    qr_code = serializers.SerializerMethodField()

    @extend_schema_field(QrCodeSerializer(allow_null=True))
    def get_qr_code(self, obj):
        if (obj.qr_code.makerspace_id != obj.batch.makerspace_id
                or obj.qr_code.status != QrCode.Status.ACTIVE):
            return None
        return QrCodeSerializer(obj.qr_code, context=self.context).data

    class Meta:
        model = QrPrintBatchItem
        fields = ["id", "qr_code", "label_text", "target_type", "target_id", "sort_order"]


class QrPrintBatchDetailSerializer(QrPrintBatchSerializer):
    items = QrPrintBatchItemSerializer(many=True, read_only=True)

    class Meta(QrPrintBatchSerializer.Meta):
        fields = QrPrintBatchSerializer.Meta.fields + ["items"]


class QrPrintBatchCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)


class QrPrintBatchItemCreateSerializer(serializers.Serializer):
    qr_code_id = serializers.IntegerField()
    label_text = serializers.CharField(max_length=255, required=False, allow_blank=True)
    sort_order = serializers.IntegerField(min_value=0, required=False)
