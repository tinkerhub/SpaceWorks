"""Shared module policy for service jobs, separate from machine and stock access."""

from django.db.models import Q

from apps.machines.printer_capabilities import PRINTER_SLUG, is_printer_type
from apps.makerspaces.guards import require_module
from apps.makerspaces.module_registry import module_available
from apps.makerspaces.platform import module_enabled


def require_type_service(makerspace, machine_type):
    if is_printer_type(machine_type):
        require_module(makerspace, "printing")


def request_machine_type(row):
    if row.assigned_machine_id:
        return row.assigned_machine.machine_type
    if row.queue_id:
        return row.queue.machine_type
    return row.bucket.machine.machine_type


def printer_type_q(path):
    return Q(**{f"{path}__makerspace__isnull": True, f"{path}__slug": PRINTER_SLUG})


def printer_request_q(prefix=""):
    unassigned = Q(**{f"{prefix}assigned_machine__isnull": True})
    return (
        printer_type_q(f"{prefix}assigned_machine__machine_type")
        | (unassigned & (
            printer_type_q(f"{prefix}bucket__machine__machine_type")
            | printer_type_q(f"{prefix}queue__machine_type")
        ))
    )


def service_jobs_enabled(queryset, makerspace):
    if not module_enabled(makerspace, "printing"):
        return queryset.exclude(printer_request_q())
    return queryset


def service_jobs_block_removal(makerspace, removed_modules):
    from apps.machines.models import MachineServiceRequest

    if not removed_modules.intersection({"machine_service", "printing"}):
        return False
    running = MachineServiceRequest.objects.filter(makerspace=makerspace).filter(
        Q(status=MachineServiceRequest.Status.IN_PROGRESS)
        | Q(reserved_quantity__gt=0)
        | Q(reserved_grams__gt=0)
    )
    if "machine_service" not in removed_modules:
        running = running.filter(printer_request_q())
    return running.exists()


def visible_with_printing(printer_rows, prefix=""):
    visible = ~printer_rows
    if module_available("printing"):
        visible |= Q(**{f"{prefix}makerspace__enabled_modules__contains": ["printing"]})
    return visible
