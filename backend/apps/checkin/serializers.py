from rest_framework import serializers

from apps.hardware_requests.serializers_public import PublicRequestStatusSerializer


class CheckinLookupRequestSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)


class CheckinMatchSerializer(serializers.Serializer):
    """One roster entry that matched the typed name.

    `mid` is returned so the client can send back WHICH match it confirmed, and the
    server re-verifies it against a fresh roster on submit -- this response is never
    a token. `avatar` is what makes two people sharing a display name
    distinguishable, which is the whole reason the confirm step exists.
    """

    mid = serializers.IntegerField()
    name = serializers.CharField()
    avatar = serializers.CharField(allow_blank=True)
    purpose = serializers.CharField(allow_blank=True)
    project_name = serializers.CharField(allow_blank=True)
    eligible = serializers.BooleanField()
    reason = serializers.ChoiceField(
        choices=[("", "eligible"), ("purpose", "purpose"), ("project", "project"),
                 ("expired", "expired"), ("space", "space")],
        allow_blank=True,
    )


class CheckinHistoryRequestSerializer(CheckinLookupRequestSerializer):
    checkin_mid = serializers.IntegerField()


class CheckinHistoryGroupSerializer(serializers.Serializer):
    status = serializers.CharField(read_only=True)
    results = PublicRequestStatusSerializer(many=True, read_only=True)


class CheckinHistoryResponseSerializer(serializers.Serializer):
    groups = CheckinHistoryGroupSerializer(many=True, read_only=True)


class CheckinHistoryValidationErrorSerializer(serializers.Serializer):
    checkin_mid = serializers.ListField(child=serializers.CharField(), required=False)
    name = serializers.ListField(child=serializers.CharField(), required=False)
    non_field_errors = serializers.ListField(child=serializers.CharField(), required=False)
    module = serializers.CharField(required=False)
    detail = serializers.CharField(required=False)


class CheckinHistoryErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()
    code = serializers.CharField(required=False)


class CheckinHistoryUnavailableSerializer(CheckinHistoryErrorSerializer):
    code = serializers.ChoiceField(choices=["checkin_unavailable"])
    reason = serializers.ChoiceField(choices=["not_configured", "unavailable"])


class CheckinHistoryMigrationLockedSerializer(CheckinHistoryErrorSerializer):
    code = serializers.ChoiceField(choices=["tenant_migration_quiesced"])
    purpose = serializers.CharField(required=False)
