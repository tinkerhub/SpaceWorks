import os

from django.templatetags.static import static

from config.unfold_navigation import NAVIGATION, prune_navigation

SITE_NAME = os.environ.get("ADMIN_SITE_NAME", "Space Works")

# Space Works Design System v2.6.0 (frontend/vendor/spaceworks-design-system). The backend
# image cannot read that submodule at runtime, so the files /control/ needs are copied into
# apps/makerspaces/static/brand/ (what and under which licence: docs/brand/README.md).

# Brand spec A.3 row "backend/config/unfold.py COLORS.primary": a brand-mix ramp around Maker
# Teal #006E63 -- 50-400 = Teal + 90/75/55/35/15 % Warm Cream, 600-950 = Teal + 15/30/45/60/75 %
# Deep Ink. White and Cream labels on 500/600 are 6.16/5.68 and 7.06/6.51.
PRIMARY = {
    "50": "#E6E7DB",
    "100": "#BFD3C7",
    "200": "#8CB8AC",
    "300": "#599D92",
    "400": "#268277",
    "500": "#006E63",
    "600": "#03645A",
    "700": "#065A52",
    "800": "#095049",
    "900": "#0C4641",
    "950": "#0F3D38",
}

# Unfold paints both themes from one `base` scale: light mode uses the low weights (page,
# hover, hairline), dark mode the high ones. Each weight is the DS role colour Unfold uses that
# weight for, so this is a role map rather than a smooth ramp (600 is lighter than 500).
BASE = {
    "50": "#FFF4E8",  # light bg (Warm Cream)
    "100": "#EFE6DB",  # light hover
    "200": "#D5D0C6",  # light line
    "300": "#ACACAC",  # dark muted
    "400": "#828A83",  # light outline
    "500": "#5B6863",  # light muted
    "600": "#787878",  # dark outline
    "700": "#2C2C2C",  # dark line
    "800": "#1C1C1C",  # dark hover
    "900": "#0B0B0B",  # dark surface (Unfold's dark page)
    "950": "#000000",  # dark bg
}

# The DS has two text levels per theme, ink and muted (Deep Ink / Cream, never translucent).
FONT = {
    "subtle-light": "#5B6863",
    "subtle-dark": "#ACACAC",
    "default-light": "#142C2A",
    "default-dark": "#FFF4E8",
    "important-light": "#142C2A",
    "important-dark": "#FFF4E8",
}


UNFOLD = {
    "SITE_TITLE": SITE_NAME,
    "SITE_HEADER": SITE_NAME,
    # Brand spec F.3: the horizontal lockup, full colour in light and reversed (Cream) in dark.
    # Unfold draws it 32 px tall, about 199 px wide: above the 180 px lockup minimum.
    "SITE_LOGO": {
        "light": lambda request: static("brand/lockup-horizontal.svg"),
        "dark": lambda request: static("brand/lockup-horizontal-reversed.svg"),
    },
    # The favicon is the one place the Tinker Space Inventory tile stays (owner decision); it is
    # the same image as the SPA's /favicon.png.
    "SITE_FAVICONS": [
        {"rel": "icon", "type": "image/png", "href": lambda request: static("brand/logo.png")},
    ],
    # Outfit (OFL) as Unfold's sans face; the DS ships no monospace and the app no Gilroy.
    "STYLES": [lambda request: static("brand/control.css")],
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": True,
    # No forced THEME: the DS has Light, Dark and System, and leaving it unset gives Unfold's
    # own three-way switch in the user menu.
    "BORDER_RADIUS": "10px",  # DS controls radius (brand spec D8)
    "COLORS": {"base": BASE, "primary": PRIMARY, "font": FONT},
    "SIDEBAR": {
        "show_search": True,
        # The grouped navigation (config/unfold_navigation.py) lists every registered
        # admin; "All applications" is the safety net for anything added without one.
        "show_all_applications": True,
        # Tombstoned apps' entries are dropped, not permission-hidden -- see `_item`.
        "navigation": prune_navigation(NAVIGATION),
    },
}
