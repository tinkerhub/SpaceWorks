"""Storage usage for imported maintenance documents retained after unlinking."""

from hashlib import sha256

from apps.audit.models import AuditLog
from apps.backup.models import RestoreRollbackObject
from apps.data_export.models import DataExportJob
from apps.makerspaces.storage_key_collectors import collect_private_object_keys
from apps.tenant_migration.models import TenantImportJob, TenantImportObject


def _completed_private_targets(makerspace):
    return TenantImportObject.objects.filter(
        job__target_makerspace=makerspace, job__status=TenantImportJob.Status.COMPLETED,
        bucket_kind=TenantImportObject.BucketKind.PRIVATE,
        state=TenantImportObject.State.VERIFIED, quota_charged_at__isnull=False,
    ).exclude(target_key="")


def _target_fingerprint(job_id, key):
    # The local import job UUID binds the marker to its journal, even if a
    # foreign historical audit references the same raw or regenerated key.
    return sha256(f"{job_id}\0{key}".encode()).hexdigest()


def maintenance_retained_import_targets(makerspace, key):
    jobs = _completed_private_targets(makerspace).filter(target_key=key).order_by("job_id")
    return [_target_fingerprint(job_id, key) for job_id in jobs.values_list("job_id", flat=True)]


def retained_private_import_bytes(makerspace):
    events = AuditLog.objects.filter(
        makerspace=makerspace, action="maintenance.document_deleted",
        target_type="maintenance.maintenancelogdocument", meta__object_retained=True,
        meta__has_key="retained_import_targets",
    ).values_list("meta__retained_import_targets", flat=True)
    fingerprints = {
        marker for group in events.iterator() if isinstance(group, list)
        for marker in group if isinstance(marker, str)
    }
    if not fingerprints:
        return 0

    retained = {}
    rows = _completed_private_targets(makerspace).values_list("job_id", "target_key", "size")
    for job_id, key, size in rows:
        if _target_fingerprint(job_id, key) in fingerprints:
            retained[key] = max(retained.get(key, 0), size)
    if not retained:
        return 0

    # Leave every live domain key to its own accounting policy. This includes
    # expired evidence rows whose charge must stay released.
    owned = set(collect_private_object_keys(makerspace, include_coordination=False))
    owned.update(DataExportJob.objects.filter(
        makerspace=makerspace, status=DataExportJob.Status.AVAILABLE,
    ).values_list("object_key", flat=True))
    owned.update(RestoreRollbackObject.objects.filter(
        makerspace=makerspace, bucket_kind=RestoreRollbackObject.BucketKind.PRIVATE,
    ).values_list("copy_key", flat=True))
    return sum(size for key, size in retained.items() if key not in owned)
