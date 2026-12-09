from django.core.exceptions import ObjectDoesNotExist

from .types import Fidelity


def portable_projected_rows(dataset, page):
    if dataset.fidelity is not Fidelity.PORTABLE:
        return page, page
    from apps.tenant_migration.admission import export_row_policy

    emitted, contributors = [], []
    for row in page:
        emit, contributes = export_row_policy(dataset.model, row)
        if emit:
            emitted.append(row)
        if emit and contributes:
            contributors.append(row)
    return emitted, contributors


def exclude_dropped_audit_targets(queryset, model_label):
    """Match portable row omission when resolving live audit targets."""
    from apps.tenant_migration.target_projection import ROW_POLICIES, RowDisposition

    policy = ROW_POLICIES.get(model_label)
    if policy is None or policy.disposition is not RowDisposition.DROP:
        return queryset
    if policy.condition is None:
        return queryset.none()
    field, expected = policy.condition
    lookup = f"{field}__in" if isinstance(expected, (tuple, list, set, frozenset)) else field
    return queryset.exclude(**{lookup: expected})


def portable_approval(job):
    direct = getattr(job, "disclosure_approval", None)
    if direct is not None:
        return direct
    try:
        return job.migration_export.disclosure_approval
    except (AttributeError, ObjectDoesNotExist):
        from apps.tenant_migration.protocol_errors import ClosureAdmissionError

        raise ClosureAdmissionError(
            "PORTABLE export requires an exact source-superadmin disclosure approval."
        )
