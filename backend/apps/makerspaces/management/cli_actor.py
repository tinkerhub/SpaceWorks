"""Resolve an optional named operator for shell-based module changes."""

from django.core.management.base import CommandError

from apps.accounts.models import User


def module_operator(username):
    if username is None:
        return None
    actor = User.objects.filter(
        username=username, is_superuser=True, is_active=True,
        access_status=User.AccessStatus.ACTIVE,
    ).first()
    if actor is None:
        raise CommandError("--actor must identify an active superuser.")
    return actor
