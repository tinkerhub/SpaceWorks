"""The `/control/` sidebar lists every registered admin exactly once, by task.

Registering a new admin without a sidebar entry fails here: add it to the right group in
`config/unfold_navigation.py`, or list it in UNLISTED with the reason it is left to
"All applications".
"""

from types import SimpleNamespace

import pytest
from django.contrib import admin
from django.test import Client
from django.utils.html import escape

from apps.accounts.models import User
from config.unfold import UNFOLD

# route -> why it is deliberately reachable only through "All applications".
UNLISTED = {}


def _sidebar_items():
    return [item for group in UNFOLD["SIDEBAR"]["navigation"] for item in group["items"]]


def _registered_routes():
    return {
        f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist"
        for model in admin.site._registry
    }


def test_every_registered_admin_model_has_a_sidebar_entry():
    listed = {item["route"] for item in _sidebar_items()}

    missing = sorted(_registered_routes() - listed - set(UNLISTED))

    assert missing == [], "add these to a group in config/unfold_navigation.py"


def test_every_sidebar_entry_points_at_a_registered_admin():
    stale = sorted({item["route"] for item in _sidebar_items()} - _registered_routes())

    assert stale == []


def test_unlisted_exclusions_are_real_and_not_also_listed():
    listed = {item["route"] for item in _sidebar_items()}

    assert set(UNLISTED) <= _registered_routes()
    assert set(UNLISTED).isdisjoint(listed)


def test_no_model_is_listed_twice():
    routes = [item["route"] for item in _sidebar_items()]

    assert sorted(route for route in set(routes) if routes.count(route) > 1) == []


def test_all_applications_stays_on_as_the_safety_net():
    assert UNFOLD["SIDEBAR"]["show_all_applications"] is True
    assert UNFOLD["SIDEBAR"]["show_search"] is True


def test_every_sidebar_entry_is_gated_to_active_superusers():
    staff = SimpleNamespace(user=SimpleNamespace(
        is_authenticated=True,
        is_active=True,
        is_superuser=False,
        access_status=User.AccessStatus.ACTIVE,
    ))
    restricted_superuser = SimpleNamespace(user=SimpleNamespace(
        is_authenticated=True,
        is_active=True,
        is_superuser=True,
        access_status=User.AccessStatus.RESTRICTED,
    ))

    for item in _sidebar_items():
        assert item["permission"](staff) is False, item["route"]
        assert item["permission"](restricted_superuser) is False, item["route"]


def test_groups_run_tenants_first_and_system_last():
    titles = [str(group["title"]) for group in UNFOLD["SIDEBAR"]["navigation"]]

    assert titles[0] == "Organizations & makerspaces"
    assert titles[1] == "Inventory"
    assert titles[-1] == "System"


@pytest.mark.django_db
def test_control_index_renders_the_grouped_sidebar_for_a_superuser():
    superuser = User.objects.create_user(
        username="nav-superadmin",
        email="nav-superadmin@example.test",
        password="test-password",
        role=User.Role.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
        access_status=User.AccessStatus.ACTIVE,
    )
    client = Client()
    client.force_login(superuser)

    response = client.get("/control/")

    assert response.status_code == 200
    html = response.content.decode()
    for group in UNFOLD["SIDEBAR"]["navigation"]:
        assert escape(str(group["title"])) in html
    for title in ("Organizations", "Products", "Hardware requests", "Audit log", "Backup runs"):
        assert f"<span>{title}</span>" in html
    assert "All applications" in html
