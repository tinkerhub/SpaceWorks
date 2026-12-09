from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import generics

from apps.admin_api.permissions import IsActiveSuperAdmin
from apps.admin_api.serializers_payments import PlatformStripeConnectSettingsSerializer
from apps.makerspaces.domain_verification import is_self_host
from apps.payments.models import PlatformStripeConnectSettings


@extend_schema(
    tags=["Platform"],
    summary="Retrieve or update platform Stripe Connect settings",
)
class PlatformStripeConnectSettingsView(generics.RetrieveUpdateAPIView):
    serializer_class = PlatformStripeConnectSettingsSerializer
    permission_classes = [IsActiveSuperAdmin]
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        if is_self_host():
            raise Http404
        if self.request.method == "PATCH":
            existing = PlatformStripeConnectSettings.objects.filter(pk=1).first()
            return existing or PlatformStripeConnectSettings(pk=1)
        return PlatformStripeConnectSettings.load()
