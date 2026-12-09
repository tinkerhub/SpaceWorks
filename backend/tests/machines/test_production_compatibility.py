import pytest
from corsheaders.middleware import CorsMiddleware
from django.db.migrations.loader import MigrationLoader
from django.http import HttpResponse
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator

from apps.machines.models import Machine, MachineServiceRequest, ServiceQueue
from tests.machines.public_service_helpers import service_lab


@pytest.mark.django_db
def test_legacy_writer_inserts_on_migrated_schema_and_keeps_printer_status_alias(service_lab):
    space, requester, client, _, printer = service_lab
    machine = Machine.objects.get(makerspace=space, machine_type=printer)
    queue = ServiceQueue.objects.create(makerspace=space, machine_type=printer, name="Legacy jobs")
    state = MigrationLoader(None).project_state([("machines", "0027_restore_cnc_router_name")])
    legacy_request = state.apps.get_model("machines", "MachineServiceRequest")

    # The historical ORM emits the 1.0.0 INSERT against the current database schema.
    job = legacy_request.objects.create(
        makerspace_id=space.pk, requester_id=requester.pk, queue_id=queue.pk,
        assigned_machine_id=machine.pk, title="Legacy print", status="in_progress",
    )
    migrated = MachineServiceRequest.objects.get(pk=job.pk)
    assert migrated.idempotency_input_digest == ""
    assert migrated.idempotency_scope_digest is None
    assert migrated.accepted_copies is None
    assert migrated.cancelled_at is None

    for route, legacy_status in (
        ("public-machine-service-status", "in_progress"),
        ("public-printer-service-status", "printing"),
    ):
        response = client.get(reverse(route, args=[job.public_token]))
        assert response.status_code == 200, response.data
        assert response.data["public_token"] == str(job.public_token)
        assert response.data["title"] == "Legacy print"
        assert response.data["status"] == legacy_status


def test_machine_service_openapi_documents_cancelled_and_legacy_printer_alias():
    schemas = SchemaGenerator().get_schema(request=None, public=True)["components"]["schemas"]
    assert "cancelled" in schemas["MachineServiceRequestStatusEnum"]["enum"]
    for component, running in (
        ("MachineServiceRequest", "in_progress"),
        ("PublicMachineServiceStatus", "in_progress"),
        ("PublicMachineServiceSubmitResponse", "in_progress"),
        ("PublicPrinterStatus", "printing"),
        ("PublicPrinterSubmitResponse", "in_progress"),
    ):
        status = schemas[component]["properties"]["status"]
        if "allOf" in status:
            status = status["allOf"][0]
        if "$ref" in status:
            status = schemas[status["$ref"].rsplit("/", 1)[-1]]
        assert {"accepted", running, "cancelled"} <= set(status["enum"])


def test_cross_origin_spa_can_read_retry_after_and_etag(settings, rf):
    netlify_origin = "https://spaceworks-test.netlify.app"
    settings.CORS_ALLOWED_ORIGINS = [netlify_origin]
    middleware = CorsMiddleware(
        lambda request: HttpResponse(status=429, headers={"Retry-After": "30", "ETag": '"revision"'})
    )
    response = middleware(rf.get("/api/v1/requests/mine", HTTP_ORIGIN=netlify_origin))

    assert response["Access-Control-Allow-Origin"] == netlify_origin
    exposed = {header.strip().lower() for header in response["Access-Control-Expose-Headers"].split(",")}
    assert {"etag", "retry-after"} <= exposed
