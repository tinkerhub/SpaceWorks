import pytest

from apps.audit.models import AuditLog
from apps.notifications.models import Notification
from tests.return_helpers import authenticated_client, make_member, make_space
from tests.test_notifications import enable_notifications, read_all_url, read_url


@pytest.mark.django_db
def test_each_acknowledgement_is_audited_once_and_preserves_the_first_timestamp():
    space = make_space("inbox-audit")
    enable_notifications(space)
    actor = make_member("inbox-audit-manager", space)
    client = authenticated_client(actor)
    first = Notification.objects.create(makerspace=space, title="First")
    second = Notification.objects.create(makerspace=space, title="Second")

    assert client.post(read_url(space, first)).status_code == 200
    first.refresh_from_db()
    read_at = first.read_at
    assert client.post(read_all_url(space)).data == {"updated": 1}
    assert client.post(read_url(space, first)).status_code == 200
    assert client.post(read_all_url(space)).data == {"updated": 0}

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.read_at == read_at
    single = AuditLog.objects.get(action="notification.read")
    batch = AuditLog.objects.get(action="notification.all_read")
    assert (single.actor_id, single.makerspace_id, single.target_id) == (
        actor.pk, space.pk, str(first.pk),
    )
    assert single.meta == {"before": None, "after": read_at.isoformat()}
    assert batch.meta == {"updated": 1, "read_at": second.read_at.isoformat()}
