"""Serializers for the STAFF request surface — review, issue and return.

Split from `serializers.py` when that file crossed the repo's 300-line hard ceiling.
These carry storage locations, asset tags and requester identity, none of which may
appear on the public surface in `serializers_public`.
"""

from rest_framework import serializers

from apps.hardware_requests.display import requester_label
from apps.inventory.models import TrackingMode


class IssuedAssetSerializer(serializers.Serializer):
    asset_id = serializers.IntegerField(read_only=True, source="asset.id")
    asset_tag = serializers.CharField(read_only=True, source="asset.asset_tag")
    serial_number = serializers.CharField(read_only=True, source="asset.serial_number")


class AdminRequestItemSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    product_id = serializers.IntegerField(read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    # Free-text shelf/storage location so staff know where to physically fetch (issue) or
    # return each item during handover. Same prefetched product row as product_name (no N+1).
    storage_location = serializers.CharField(
        source="product.storage_location", read_only=True, allow_blank=True
    )
    # Exposed so the staff issue UI knows which accepted units require a scanned asset QR.
    # individual-mode products must be issued with one AVAILABLE asset QR per accepted unit
    # (handover_issue_helpers.issue_individual_assets), so the modal must collect scans for them.
    tracking_mode = serializers.CharField(source="product.tracking_mode", read_only=True)
    # A pending line for an archived item cannot be accepted (decline it with 0); review
    # marks it so staff know before they press Accept. Already-accepted lines still issue.
    product_is_archived = serializers.BooleanField(source="product.is_archived", read_only=True)
    requires_asset_qr = serializers.SerializerMethodField()
    requested_quantity = serializers.IntegerField(read_only=True)
    accepted_quantity = serializers.IntegerField(read_only=True)
    issued_quantity = serializers.IntegerField(read_only=True)
    returned_quantity = serializers.IntegerField(read_only=True)
    damaged_quantity = serializers.IntegerField(read_only=True)
    missing_quantity = serializers.IntegerField(read_only=True)
    needs_fix_quantity = serializers.IntegerField(read_only=True)
    issued_assets = serializers.SerializerMethodField()

    def get_requires_asset_qr(self, obj) -> bool:
        return obj.product.tracking_mode == TrackingMode.INDIVIDUAL

    def get_issued_assets(self, obj) -> list:
        if obj.product.tracking_mode != TrackingMode.INDIVIDUAL:
            return []
        links = obj.asset_links.select_related("asset").filter(outcome="issued").order_by("asset_id")
        return IssuedAssetSerializer(links, many=True).data


class AdminRequestActorSerializer(serializers.Serializer):
    username = serializers.CharField(read_only=True)
    role = serializers.CharField(read_only=True)


class AdminRequestSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    makerspace_id = serializers.IntegerField(read_only=True)
    requester_username = serializers.CharField(read_only=True)
    requester_name = serializers.CharField(read_only=True)
    # Readable staff-facing label (Check-In email/phone), never the internal
    # checkin_<hash>. Additive - requester_username stays for the existing contract.
    requester_display = serializers.SerializerMethodField()
    requester_contact_email = serializers.EmailField(read_only=True)
    requester_contact_phone = serializers.CharField(read_only=True)
    requester_contact_verified = serializers.BooleanField(read_only=True)
    # Verified upstream check-in context for a checked_in submission; empty for
    # every other submission path.
    checkin_purpose = serializers.CharField(read_only=True)
    checkin_project_name = serializers.CharField(read_only=True)
    checkin_verified_at = serializers.DateTimeField(read_only=True, allow_null=True)
    status = serializers.CharField(read_only=True)
    requested_for = serializers.CharField(read_only=True)
    rejection_reason = serializers.CharField(read_only=True)
    cancellation_reason = serializers.CharField(read_only=True)
    assigned_box_id = serializers.IntegerField(read_only=True, allow_null=True)
    assigned_box_label = serializers.CharField(
        source="assigned_box.label",
        read_only=True,
        allow_null=True,
    )
    accepted_by = AdminRequestActorSerializer(read_only=True, allow_null=True)
    issued_by = AdminRequestActorSerializer(read_only=True, allow_null=True)
    accepted_at = serializers.DateTimeField(read_only=True)
    issued_at = serializers.DateTimeField(read_only=True)
    return_due_at = serializers.DateTimeField(read_only=True)
    return_reminder_sent_at = serializers.DateTimeField(read_only=True)
    closed_by = AdminRequestActorSerializer(read_only=True, allow_null=True)
    closed_at = serializers.DateTimeField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)
    # Evidence-photo ids so the staff console can fetch signed view URLs (GET /admin/evidence/<id>)
    # and SHOW the issue/return photos - without these ids React had no way to view captured
    # evidence (only the Django admin could). issue_evidence is a direct FK; return photos hang
    # off the immutable ReturnEvent rows for this request.
    issue_evidence_id = serializers.IntegerField(read_only=True, allow_null=True)
    return_evidence_ids = serializers.SerializerMethodField()
    items = AdminRequestItemSerializer(many=True, read_only=True)

    def get_return_evidence_ids(self, obj) -> list:
        return [event.evidence_id for event in obj.returnevent_set.all() if event.evidence_id]

    def get_requester_display(self, obj) -> str:
        return requester_label(obj)


class CancelRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, allow_blank=False, trim_whitespace=True)


class AcceptQuantitySerializer(serializers.Serializer):
    item_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=0)


class AcceptRequestSerializer(serializers.Serializer):
    accepted_quantities = serializers.ListField(
        child=AcceptQuantitySerializer(),
        required=False,
    )

    def validate(self, attrs):
        item_ids = [entry["item_id"] for entry in attrs.get("accepted_quantities", [])]
        if len(item_ids) != len(set(item_ids)):
            raise serializers.ValidationError(
                {"accepted_quantities": "Duplicate item_id values are not allowed."}
            )
        return attrs


class RejectRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(allow_blank=False, trim_whitespace=True)


class AssignBoxSerializer(serializers.Serializer):
    box_code = serializers.CharField()


class IssueRejectSerializer(serializers.Serializer):
    # Quantity-tracked lines: item_id + broken count. Individually tracked lines: the
    # scanned QR of the one broken unit in asset_qr_payload (item_id/broken implied).
    item_id = serializers.IntegerField(required=False)
    broken = serializers.IntegerField(min_value=0, default=0)
    asset_qr_payload = serializers.CharField(required=False, max_length=64)
    # "needs_fix" -> to-be-fixed shelf (default); "remove" -> scrapped out of inventory
    # for a counted line, or marked damaged (out of service) for an individual unit.
    disposition = serializers.ChoiceField(
        choices=["needs_fix", "remove"], default="needs_fix"
    )

    def validate(self, attrs):
        if attrs.get("asset_qr_payload"):
            if attrs.get("broken", 0) > 1:
                raise serializers.ValidationError(
                    {"broken": "A per-unit reject rejects exactly one unit."}
                )
        elif "item_id" not in attrs:
            raise serializers.ValidationError(
                {"item_id": "Provide item_id with a broken count, or asset_qr_payload."}
            )
        return attrs


class IssueRequestSerializer(serializers.Serializer):
    evidence_id = serializers.IntegerField()
    remark = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )
    asset_qr_payloads = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        default=list,
    )
    # Units rejected as broken at handover: a count per quantity-tracked line, or one
    # entry per broken individual unit (scanned instead of being listed for issue).
    rejects = IssueRejectSerializer(many=True, required=False, default=list)

    def validate(self, attrs):
        payloads = [
            entry["asset_qr_payload"].strip()
            for entry in attrs["rejects"]
            if entry.get("asset_qr_payload")
        ]
        issued = {payload.strip() for payload in attrs["asset_qr_payloads"]}
        if len(payloads) != len(set(payloads)) or issued.intersection(payloads):
            raise serializers.ValidationError(
                {"rejects": "Each unit may be issued or rejected once, not both."}
            )
        return attrs


class ReturnDueSerializer(serializers.Serializer):
    return_due_at = serializers.DateTimeField(allow_null=True)


class ReturnAssetResolutionSerializer(serializers.Serializer):
    asset_id = serializers.IntegerField()
    outcome = serializers.ChoiceField(choices=["returned", "damaged", "missing"])


class ReturnItemResolutionSerializer(serializers.Serializer):
    item_id = serializers.IntegerField()
    returned = serializers.IntegerField(min_value=0, default=0)
    damaged = serializers.IntegerField(min_value=0, default=0)
    missing = serializers.IntegerField(min_value=0, default=0)
    assets = ReturnAssetResolutionSerializer(many=True, required=False, default=list)


class ReturnRequestSerializer(serializers.Serializer):
    evidence_id = serializers.IntegerField()
    box_code = serializers.CharField(required=False, allow_blank=True, default="")
    remark = serializers.CharField(allow_blank=False, trim_whitespace=True)
    resolutions = ReturnItemResolutionSerializer(many=True, allow_empty=False)

    def validate(self, attrs):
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
