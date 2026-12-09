from io import StringIO

import pytest
from django.core.management import call_command

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.makerspaces.module_install import apply_profile
from apps.makerspaces.module_profiles import MINIMAL
from tests.return_helpers import make_space


@pytest.mark.django_db
def test_module_cli_audits_named_operator_and_an_unattended_invocation():
    space = make_space("module-cli-attribution")
    apply_profile(space, MINIMAL)
    actor = User.objects.create_superuser(username="module-cli-operator")
    call_command("install_module", "printing", makerspace=space.slug, actor=actor.username, stdout=StringIO())
    installed = AuditLog.objects.get(makerspace=space, meta__source="install_module_cli")
    assert installed.actor_id == actor.pk
    assert "printing" in installed.meta["after"]["modules"]

    call_command("uninstall_module", "printing", makerspace=space.slug, stdout=StringIO())
    removed = AuditLog.objects.get(makerspace=space, meta__source="uninstall_module_cli")
    assert removed.actor_id is None
    assert removed.meta["system_actor"] == "deployment_cli"
    assert "printing" in removed.meta["before"]["modules"]
    assert "printing" not in removed.meta["after"]["modules"]
