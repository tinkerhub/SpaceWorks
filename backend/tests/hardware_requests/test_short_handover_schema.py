from drf_spectacular.generators import SchemaGenerator

from apps.hardware_requests.serializers_admin import IssueRequestSerializer


def test_issue_serializer_preserves_default_and_parses_zero_quantity():
    legacy = IssueRequestSerializer(data={"evidence_id": 4})
    short = IssueRequestSerializer(data={
        "evidence_id": 4, "issue_quantities": {"21": 0}, "short_reason": "  Not collected  ",
    })
    assert legacy.is_valid() and legacy.validated_data["issue_quantities"] == {}
    assert short.is_valid() and short.validated_data["issue_quantities"] == {21: 0}
    assert short.validated_data["short_reason"] == "Not collected"


def test_staff_and_guest_issue_expose_the_same_short_handover_schema():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    components = schema["components"]["schemas"]
    for surface in ("admin", "guest-admin"):
        operation = schema["paths"][f"/api/v1/{surface}/requests/{{id}}/issue"]["post"]
        reference = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"]
        body = components[reference.rsplit("/", 1)[1]]
        assert "issue_quantities" not in body.get("required", [])
        assert body["properties"]["issue_quantities"]["additionalProperties"]["minimum"] == 0
        assert body["properties"]["short_reason"]["maxLength"] == 500


def test_assignment_picker_and_issue_confirmation_are_in_schema():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    components = schema["components"]["schemas"]
    assert {"expected_box_id", "expected_assignment_revision", "box_code", "capture_source"} <= (
        components["IssueRequest"]["properties"].keys()
    )
    assert {"assignment_revision", "assignment_capture_source"} <= components["AdminRequest"]["properties"].keys()
    picker = schema["paths"]["/api/v1/admin/qr/containers"]["get"]
    assert {"makerspace_id", "payload"} <= {parameter["name"] for parameter in picker["parameters"]}


def test_additive_handover_ui_fields_are_optional_in_openapi():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    components = schema["components"]["schemas"]
    for name, field in (
        ("QrResolve", "issue_request_id"),
        ("AssignmentContainer", "has_active_tool_loan"),
        ("DirectLoan", "partial_return_supported"),
        ("PresenceCurrent", "can_return_tools"),
    ):
        component = components[name]
        assert field in component["properties"]
        assert field not in component.get("required", [])
    member_list = schema["paths"]["/api/v1/admin/makerspace/{makerspace_id}/direct-loan-members"]["get"]
    parameters = {entry["name"]: entry for entry in member_list["parameters"]}
    for field in ("search", "user_id"):
        assert not parameters[field].get("required", False)
