"""Space Works Design System branding outside the React app: /control/ and the email wrapper.

The favicon is the one surface that keeps the Tinker Space Inventory tile (owner decision);
everything else uses the design system's own logo and palette.
"""

from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.template.loader import get_template
from django.test import Client

from apps.accounts.models import User
from config.unfold import UNFOLD

BRAND_STATIC = Path(__file__).resolve().parents[1] / "apps" / "makerspaces" / "static" / "brand"


def test_control_uses_ds_lockup_and_keeps_tinker_space_favicon():
    logo = {theme: UNFOLD["SITE_LOGO"][theme](None) for theme in ("light", "dark")}
    assert logo == {
        "light": "/static/brand/lockup-horizontal.svg",
        "dark": "/static/brand/lockup-horizontal-reversed.svg",
    }
    assert [icon["href"](None) for icon in UNFOLD["SITE_FAVICONS"]] == ["/static/brand/logo.png"]
    assert "SITE_ICON" not in UNFOLD
    for name in ("lockup-horizontal.svg", "lockup-horizontal-reversed.svg", "logo.png",
                 "control.css", "fonts/Outfit-Variable.woff2", "fonts/OFL-Outfit.txt"):
        assert (BRAND_STATIC / name).is_file(), name


def test_control_palette_is_maker_teal_on_ds_neutrals():
    colors = UNFOLD["COLORS"]
    assert colors["primary"]["500"] in ("#006E63", "rgb(0, 110, 99)")
    assert colors["base"]["50"] in ("#FFF4E8", "rgb(255, 244, 232)")
    assert colors["font"]["important-light"] in ("#142C2A", "rgb(20, 44, 42)")
    assert "THEME" not in UNFOLD


@pytest.mark.django_db
def test_control_pages_render_brand_assets():
    user = get_user_model().objects.create_user(
        username="branding-superadmin",
        email="branding-superadmin@e.com",
        access_status=User.AccessStatus.ACTIVE,
        role=User.Role.SUPERADMIN,
        is_staff=True,
        is_superuser=True,
    )
    client = Client()
    client.force_login(user)

    html = client.get("/control/").content.decode()

    assert "/static/brand/control.css" in html
    assert "/static/brand/lockup-horizontal.svg" in html
    assert "/static/brand/lockup-horizontal-reversed.svg" in html
    assert 'href="/static/brand/logo.png"' in html
    assert "--color-primary-500: rgb(0, 110, 99)" in html


def test_email_wrapper_uses_ds_light_palette():
    html = get_template("email/base.html").render({})

    assert "background:#FFF4E8" in html  # Warm Cream page
    assert "color:#142C2A" in html  # Deep Ink text
    assert "a { color: #006E63; }" in html  # Maker Teal links
    assert "Space Works — Open Source Makerspace Manager" in html
