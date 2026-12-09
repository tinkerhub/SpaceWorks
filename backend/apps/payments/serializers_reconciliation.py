from rest_framework import serializers

from apps.payments.models import Payment
from apps.payments.subjects import subject_label


class PaymentReconciliationSerializer(serializers.ModelSerializer):
    subject_label = serializers.SerializerMethodField()
    can_reconcile = serializers.BooleanField(required=False, read_only=True)

    class Meta:
        model = Payment
        fields = (
            "id",
            "subject_type",
            "subject_id",
            "subject_label",
            "status",
            "amount",
            "currency",
            "refund_due_at",
            "refunded_at",
            "late_refund_due_at",
            "late_refunded_at",
            "created_at",
            "updated_at",
            "can_reconcile",
        )
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        authorized_ids = self.context.get("reconciliation_authorized_ids")
        if authorized_ids is not None:
            data["can_reconcile"] = instance.pk in authorized_ids
        return data

    def get_subject_label(self, payment) -> str:
        return subject_label(
            payment,
            self.context.get("payment_subject_labels", {}),
        )


class PaymentListFilterSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Payment.Status.choices, required=False)
    subject_type = serializers.ChoiceField(
        choices=Payment.SubjectType.choices, required=False
    )
    # True: only charges with a refund still owed (marked due, not yet refunded).
    refund_owed = serializers.BooleanField(required=False)
    include_late_refunds = serializers.BooleanField(required=False)


class PaymentReconciliationPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = PaymentReconciliationSerializer(many=True)


class PaymentBulkActionSerializer(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), allow_empty=False
    )

    def validate_ids(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError("Payment IDs must be unique.")
        return value


class PaymentRefundQuerySerializer(serializers.Serializer):
    online_receipt = serializers.BooleanField(
        required=False, help_text="Deprecated. Use the mark-late-refunded route for a late receipt.",
    )

    def validate_online_receipt(self, value):
        if value:
            raise serializers.ValidationError("Use the mark-late-refunded route for a late receipt.")
        return value


class PaymentRefundDetailsSerializer(serializers.Serializer):
    channel = serializers.ChoiceField(
        choices=("cash", "bank_transfer", "original_payment_method", "other"),
        required=False,
    )
    reference = serializers.RegexField(
        regex=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}\Z",
        max_length=128, required=False, help_text="External refund receipt or voucher identifier.",
    )
