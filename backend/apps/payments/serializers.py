from rest_framework import serializers

from apps.payments.models import Payment
from apps.payments.subject_state import saved_pending_checkout_url, subject_closed
from apps.payments.subjects import subject_label


class MemberPaymentSerializer(serializers.ModelSerializer):
    subject_label = serializers.SerializerMethodField()
    checkout_url = serializers.SerializerMethodField()
    # Response-only serializer. A sparse field keeps the web rail's payload unchanged.
    checkout_eligible = serializers.BooleanField(
        required=False, help_text="False when the charge uses native payment."
    )
    refund_due_at = serializers.DateTimeField(read_only=True, allow_null=True)
    refunded_at = serializers.DateTimeField(read_only=True, allow_null=True)
    late_refund_due_at = serializers.DateTimeField(read_only=True, allow_null=True)
    late_refunded_at = serializers.DateTimeField(read_only=True, allow_null=True)

    class Meta:
        model = Payment
        fields = (
            "id", "subject_type", "subject_label", "status", "checkout_url", "created_at",
            "refund_due_at", "refunded_at", "late_refund_due_at", "late_refunded_at", "checkout_eligible",
        )

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.online_rail == Payment.OnlineRail.NATIVE_PAYMENT_INTENT:
            data["checkout_eligible"] = False
        return data

    def get_subject_label(self, payment) -> str:
        labels = self.context.get("payment_subject_labels", {})
        return subject_label(payment, labels)

    def get_checkout_url(self, payment) -> str:
        # Generic column first, as `create_checkout_url` reads it: a Razorpay (or any
        # non-Stripe) row never fills `stripe_checkout_url`, so reading only that column
        # hid its live link and the member area offered "Generate payment link" instead.
        saved_url = saved_pending_checkout_url(payment)
        if not saved_url:
            return ""
        closed_subjects = self.context.get("closed_checkout_subjects")
        if closed_subjects is None:
            return "" if subject_closed(payment) else saved_url
        subject = (payment.subject_type, payment.subject_id, payment.makerspace_id)
        return "" if subject in closed_subjects else saved_url


class CheckoutUrlSerializer(serializers.Serializer):
    checkout_url = serializers.URLField()


class ArchivedPaymentMakerspaceSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    slug = serializers.SlugField()
    name = serializers.CharField()


class ArchivedPaymentSummarySerializer(serializers.Serializer):
    makerspace = ArchivedPaymentMakerspaceSerializer()
    pending_count = serializers.IntegerField(min_value=0)
    total_count = serializers.IntegerField(min_value=1)


class StaffPaymentSerializer(MemberPaymentSerializer):
    class Meta(MemberPaymentSerializer.Meta):
        fields = MemberPaymentSerializer.Meta.fields + ("amount", "currency")
