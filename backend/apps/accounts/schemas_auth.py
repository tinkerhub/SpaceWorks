"""OpenAPI serializers for browser session endpoints."""

from drf_spectacular.utils import inline_serializer
from rest_framework import serializers

from apps.accounts.models import User


AuthMembershipSerializer = inline_serializer(
    name="AuthMembership",
    fields={
        "id": serializers.IntegerField(),
        "slug": serializers.CharField(),
        # An organization-derived entry claims no role: organization grants confer
        # actions, never identity, so role/role_id/role_slug are null there and
        # role_name carries the organization's name.
        "role": serializers.CharField(allow_null=True),
        "role_id": serializers.IntegerField(allow_null=True),
        "role_name": serializers.CharField(),
        "role_slug": serializers.CharField(allow_null=True),
        "source": serializers.ChoiceField(choices=["membership", "organization"]),
        "actions": serializers.ListField(child=serializers.CharField()),
        "can_configure_machine_types": serializers.BooleanField(),
        "is_machine_only": serializers.BooleanField(),
        # Server-derived `machines.access.can_see_machines`: whether the Machines tab has
        # anything this actor may open here. False for a machine role linked to nothing.
        "can_see_machines": serializers.BooleanField(),
        "can_refer": serializers.BooleanField(),
        "can_verify": serializers.BooleanField(),
        "verified_at": serializers.DateTimeField(allow_null=True),
        "referrals_enabled": serializers.BooleanField(),
        # Lowercase ISO 4217 code every staff member labels prices with; the payment
        # settings default ("inr") when the makerspace has none saved.
        "currency": serializers.CharField(),
    },
)


AuthOrganizationSerializer = inline_serializer(
    name="AuthOrganization",
    fields={
        # Navigation for the staff console's Organization / Organized events pages only;
        # every org endpoint re-authorizes. Empty for superadmins and pinned sessions.
        "id": serializers.IntegerField(),
        "name": serializers.CharField(),
        "slug": serializers.CharField(),
        "governance_actions": serializers.ListField(child=serializers.CharField()),
        "organizes_events": serializers.BooleanField(),
    },
)


class StaffContextSerializer(serializers.Serializer):
    scope_kind = serializers.ChoiceField(choices=["platform", "makerspace"])
    makerspace_id = serializers.IntegerField(allow_null=True)
    can_manage_platform = serializers.BooleanField()
    platform_hosting = serializers.BooleanField()
    platform_stripe_connect_available = serializers.BooleanField()


UserPayloadSerializer = inline_serializer(
    name="AuthUserPayload",
    fields={
        "id": serializers.IntegerField(),
        "username": serializers.CharField(),
        "email": serializers.EmailField(),
        "display_name": serializers.CharField(),
        "phone": serializers.CharField(),
        "email_verified": serializers.BooleanField(),
        "role": serializers.CharField(),
        "is_superuser": serializers.BooleanField(),
        "must_change_password": serializers.BooleanField(),
        "makerspaces": serializers.ListField(child=AuthMembershipSerializer),
        "organizations": serializers.ListField(child=AuthOrganizationSerializer),
        "staff_context": StaffContextSerializer(required=False),
        "access_status": serializers.ChoiceField(choices=User.AccessStatus.choices),
        # True for a RESTRICTED member's return-only session: it may read this payload and
        # its own requests, keep presence, return its own self-checkout loan and sign out.
        "return_only": serializers.BooleanField(),
    },
)
LoginRequestSerializer = inline_serializer(
    name="LoginRequest",
    fields={
        "username": serializers.CharField(),
        "password": serializers.CharField(write_only=True),
        "surface": serializers.ChoiceField(
            choices=("member", "staff"), default="member", required=False
        ),
    },
)
LoginResponseSerializer = inline_serializer(
    name="LoginResponse",
    fields={
        "access": serializers.CharField(),
        "surface": serializers.ChoiceField(
            choices=("member", "staff", "verification_only")
        ),
        "user": UserPayloadSerializer,
    },
)
RefreshResponseSerializer = inline_serializer(
    name="RefreshResponse", fields={"access": serializers.CharField()}
)
LogoutResponseSerializer = inline_serializer(
    name="LogoutResponse", fields={"detail": serializers.CharField()}
)
