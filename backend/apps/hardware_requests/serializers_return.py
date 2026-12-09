from rest_framework import serializers

from apps.boxes.models import CaptureSource


class ReturnAssetResolutionSerializer(serializers.Serializer):
    asset_id = serializers.IntegerField()
    outcome = serializers.ChoiceField(choices=["returned", "damaged", "missing"])


class ReturnItemResolutionSerializer(serializers.Serializer):
    item_id = serializers.IntegerField()
    returned = serializers.IntegerField(min_value=0, default=0)
    damaged = serializers.IntegerField(min_value=0, default=0)
    missing = serializers.IntegerField(min_value=0, default=0)
    assets = ReturnAssetResolutionSerializer(many=True, required=False, default=list)


class ReviewedReturnAssetSerializer(ReturnAssetResolutionSerializer):
    capture_source = serializers.ChoiceField(choices=[
        CaptureSource.CAMERA, CaptureSource.MANUAL, CaptureSource.LIST,
    ], default=CaptureSource.LIST)
    qr_payload = serializers.CharField(required=False, max_length=64)

    def validate(self, attrs):
        from_label = attrs["capture_source"] in (CaptureSource.CAMERA, CaptureSource.MANUAL)
        if from_label != ("qr_payload" in attrs) or (from_label and attrs["outcome"] == "missing"):
            raise serializers.ValidationError("Only physically returned assets can provide a QR payload.")
        return attrs


class ReviewedReturnItemSerializer(ReturnItemResolutionSerializer):
    assets = ReviewedReturnAssetSerializer(many=True, required=False, default=list)


class ReturnRequestSerializer(serializers.Serializer):
    evidence_id = serializers.IntegerField()
    box_code = serializers.CharField(required=False, allow_blank=True, default="")
    box_id = serializers.IntegerField(required=False, min_value=1)
    capture_source = serializers.ChoiceField(
        choices=CaptureSource.choices, default=CaptureSource.UNSPECIFIED,
    )
    remark = serializers.CharField(allow_blank=False, trim_whitespace=True)
    resolutions = ReviewedReturnItemSerializer(many=True, allow_empty=False)

    def validate(self, attrs):
        if (attrs["capture_source"] == CaptureSource.LIST) != ("box_id" in attrs) or (
            "box_id" in attrs and attrs["box_code"]
        ):
            raise serializers.ValidationError("List selection requires box_id only.")
        if attrs["capture_source"] in (CaptureSource.CAMERA, CaptureSource.MANUAL) and not attrs["box_code"]:
            raise serializers.ValidationError("Provide the container QR payload.")
        item_ids = [resolution["item_id"] for resolution in attrs["resolutions"]]
        if len(item_ids) != len(set(item_ids)):
            raise serializers.ValidationError(
                {"resolutions": "Duplicate item_id values are not allowed."}
            )
        asset_ids = []
        for resolution in attrs["resolutions"]:
            asset_ids.extend(asset["asset_id"] for asset in resolution.get("assets", []))
            if (
                resolution["returned"]
                + resolution["damaged"]
                + resolution["missing"]
                + len(resolution.get("assets", []))
            ) == 0:
                raise serializers.ValidationError(
                    {"resolutions": "Each resolution must resolve at least one item."}
                )
        if len(asset_ids) != len(set(asset_ids)):
            raise serializers.ValidationError(
                {"resolutions": "Duplicate asset_id values are not allowed."}
            )
        return attrs
