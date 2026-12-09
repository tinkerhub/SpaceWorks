"""Compatibility for callers that still select a specific machine."""
from django.db import transaction
from django.shortcuts import get_object_or_404

from apps.machines import service_workflow
from apps.machines.models import Machine
from apps.machines.printer_capabilities import is_printer_type
from apps.machines.public_service_catalog import require_public_service
from apps.machines.public_service_checkin import lock_public_service_admission
from apps.machines.service_idempotency import ServiceRetry
from apps.makerspaces.guards import require_module


@transaction.atomic
def submit_legacy_machine(makerspace, machine_id, data, actor, *, retry=None, authorize=None):
    space = lock_public_service_admission(makerspace, actor, authorize)
    require_module(space, "machine_service")
    if retry is not None and (existing := retry.find(locked_actor=actor)) is not None:
        return existing
    machine = resolve_public_machine(space, machine_id, lock=True)
    return service_workflow.submit(
        machine, actor, member=actor, actor=actor,
        requester_name=actor.display_name, contact_email=actor.email,
        contact_phone=actor.phone, title=data["title"],
        description=data.get("description", ""), source_link=data.get("source_link", ""),
        capability_payload=data.get("capability_payload"),
        retry=retry or ServiceRetry.from_input(space.pk, actor, "public-submit", {**data, "machine_id": machine_id}),
    )


def resolve_public_machine(makerspace, machine_id, *, lock=False):
    require_public_service(makerspace)
    candidates = Machine.objects.select_related("machine_type").filter(
        makerspace=makerspace, is_active=True, is_public=True,
    )
    if lock:
        candidates = candidates.select_for_update(of=("self",))
    machine = get_object_or_404(candidates, pk=machine_id)
    if is_printer_type(machine.machine_type):
        require_module(makerspace, "printing")
    return machine
