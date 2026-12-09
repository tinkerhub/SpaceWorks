from rest_framework import serializers


class IssueTotalsSerializer(serializers.Serializer):
    damaged = serializers.IntegerField()
    missing = serializers.IntegerField()
    total_issues = serializers.IntegerField()
    total_quantity = serializers.IntegerField()


class RequesterRestrictionSerializer(serializers.Serializer):
    requester_id = serializers.IntegerField()
    username = serializers.CharField()
    access_status = serializers.CharField()
    restriction_reason = serializers.CharField(allow_blank=True)
    can_manage_access = serializers.BooleanField(
        required=False,
        help_text="Whether the current session can restrict or restore this requester.",
    )


class RepeatOffenderSerializer(RequesterRestrictionSerializer, IssueTotalsSerializer):
    pass


class OverdueLoanSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=["request", "direct"])
    reference_id = serializers.IntegerField()
    requester_username = serializers.CharField()
    label = serializers.CharField()
    due_at = serializers.DateTimeField()
    days_overdue = serializers.IntegerField()


class AccountabilityProblemItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    product_name = serializers.CharField()
    issued_quantity = serializers.IntegerField()
    tracking_mode = serializers.CharField()


class AccountabilityProblemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    requester_username = serializers.CharField()
    label = serializers.CharField()
    note = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField()
    items = AccountabilityProblemItemSerializer(many=True)


class AccountabilityTruncationSerializer(serializers.Serializer):
    repeat_offenders = serializers.BooleanField()
    overdue = serializers.BooleanField()
    problem_reports = serializers.BooleanField()


class AccountabilityReportSerializer(serializers.Serializer):
    repeat_offenders = RepeatOffenderSerializer(many=True)
    anonymous_accountability = IssueTotalsSerializer()
    overdue = OverdueLoanSerializer(many=True)
    restrictions = RequesterRestrictionSerializer(many=True)
    problem_reports = AccountabilityProblemSerializer(many=True)
    truncated = AccountabilityTruncationSerializer()
