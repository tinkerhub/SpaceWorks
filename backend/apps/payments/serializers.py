from rest_framework import serializers

from apps.payments.models import Payment
from apps.payments.subjects import subject_label


class MemberPaymentSerializer(serializers.ModelSerializer):
    subject_label = serializers.SerializerMethodField()
    checkout_url = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = (
            "id", "subject_type", "subject_label", "status", "checkout_url", "created_at",
            "refund_due_at", "refunded_at",
        )

    def get_subject_label(self, payment) -> str:
        labels = self.context.get("payment_subject_labels", {})
        return subject_label(payment, labels)

    def get_checkout_url(self, payment) -> str:
        # Generic column first, as `create_checkout_url` reads it: a Razorpay (or any
        # non-Stripe) row never fills `stripe_checkout_url`, so reading only that column
        # hid its live link and the member area offered "Generate payment link" instead.
        if payment.status != Payment.Status.PENDING:
            return ""
        return payment.checkout_url or payment.stripe_checkout_url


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
