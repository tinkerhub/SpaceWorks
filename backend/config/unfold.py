import os

from django.templatetags.static import static

from config.unfold_navigation import NAVIGATION, prune_navigation

SITE_NAME = os.environ.get("ADMIN_SITE_NAME", "Space Works")


UNFOLD = {
    "SITE_TITLE": SITE_NAME,
    "SITE_HEADER": SITE_NAME,
    # The Tinker Space Inventory tile (apps/makerspaces/static/brand/logo.png), the same
    # image the SPA uses as its favicon and logo.
    "SITE_ICON": lambda request: static("brand/logo.png"),
    "SITE_FAVICONS": [
        {"rel": "icon", "type": "image/png", "href": lambda request: static("brand/logo.png")},
    ],
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    "THEME": "dark",
    "COLORS": {
        "primary": {
            "50": "245 243 255",
            "100": "237 233 254",
            "200": "221 214 254",
            "300": "196 181 253",
            "400": "167 139 250",
            "500": "139 92 246",
            "600": "124 58 237",
            "700": "109 40 217",
            "800": "91 33 182",
            "900": "76 29 149",
            "950": "46 16 101",
        }
    },
    "SIDEBAR": {
        "show_search": True,
        # The grouped navigation (config/unfold_navigation.py) lists every registered
        # admin; "All applications" is the safety net for anything added without one.
        "show_all_applications": True,
        # Tombstoned apps' entries are dropped, not permission-hidden -- see `_item`.
        "navigation": prune_navigation(NAVIGATION),
    },
}
