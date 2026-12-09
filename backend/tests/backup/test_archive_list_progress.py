import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.backup.models import BackupArchive
from tests.return_helpers import authenticated_client, make_member, make_space


@pytest.mark.django_db
def test_makerspace_backup_list_shows_jobs_in_progress_only_for_that_space():
    space = make_space("archive-progress")
    other = make_space("another-archive")
    client = authenticated_client(make_member("archive-manager", space))
    rows = [
        BackupArchive.objects.create(
            scope=BackupArchive.Scope.MAKERSPACE, makerspace=space, status=status,
            object_key=f"backup-archives/makerspace/{status}.tar.age", superadmin_access_at_decision=True,
        )
        for status in (BackupArchive.Status.PENDING, BackupArchive.Status.RUNNING, BackupArchive.Status.PROMOTING)
    ]
    BackupArchive.objects.create(
        scope=BackupArchive.Scope.MAKERSPACE, makerspace=other,
        object_key="backup-archives/makerspace/other.tar.age", superadmin_access_at_decision=True,
    )

    response = client.get(reverse("admin-makerspace-backups", kwargs={"makerspace_id": space.pk}))

    assert response.status_code == 200, response.data
    assert {str(row["id"]): row["status"] for row in response.data} == {
        str(archive.pk): archive.status for archive in rows
    }


@pytest.mark.django_db
def test_deployment_backup_list_shows_a_queued_job():
    admin = User.objects.create_superuser(username="archive-admin", password="irrelevant")
    client = APIClient()
    client.force_authenticate(admin)
    archive = BackupArchive.objects.create(
        scope=BackupArchive.Scope.DEPLOYMENT, object_key="backup-archives/deployment/queued.tar.age",
    )

    response = client.get(reverse("admin-deployment-backups"))

    assert response.status_code == 200, response.data
    assert str(response.data[0]["id"]) == str(archive.pk)
    assert response.data[0]["status"] == BackupArchive.Status.PENDING
