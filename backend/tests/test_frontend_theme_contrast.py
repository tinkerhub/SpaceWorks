"""WCAG contrast floor for the frontend theme tokens.

Lives here rather than in vitest for the same reason
``test_frontend_feature_definitions_match_the_backend`` does: the check has to read
a frontend source file, and ``docker-compose.dev.yml`` mounts ``./frontend`` into the
backend container read-only precisely so these guards can. Vitest cannot do it at all
-- CSS imports resolve to an empty string under its default config, ``?raw`` included.

This is a drift guard, not a one-off audit. The frontend palette is the Space Works
Design System's: ``frontend/src/index.css`` imports ``tokens/tokens.css`` from the
design-system submodule (``frontend/vendor/spaceworks-design-system``) and declares no
palette of its own, so this reads the triplets from that file. A submodule bump that
moved a token below the floor would fail here before it reached a screen. The pairs are
the design system's required pairs (``docs/ui-brand-spec.md`` section I and
``tokens/contrast-matrix.md``): text inks on every neutral and soft ground, every on-*
label on its fill in each interaction state, the sidebar, focus and control boundary.
"""

import re
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
INDEX_CSS = FRONTEND / "src" / "index.css"
TOKENS_CSS = FRONTEND / "vendor" / "spaceworks-design-system" / "tokens" / "tokens.css"

AA_BODY_TEXT = 4.5
# WCAG 2.2 SC 1.4.11 / 2.4.11: essential boundaries and focus indicators.
NON_TEXT = 3.0

NEUTRALS = ("bg", "surface", "panel", "hover")
SOFTS = ("accent-soft", "brand-soft", "emphasis-soft", "success-soft", "warn-soft", "info-soft")
# Every token that can style STANDALONE text. `danger` doubles as a text ink (brand spec A.2).
TEXT_TOKENS = (
    "ink",
    "muted",
    "accent-ink",
    "brand-ink",
    "success-ink",
    "warn-ink",
    "info-ink",
    "danger",
)
FILLS = ("accent", "brand", "emphasis", "success", "warn", "info", "danger")
SCOPES = (("light", ":root {"), ("dark", ":root.dark {"))


def _css():
    if not INDEX_CSS.exists():  # pragma: no cover - host runs without the mount
        pytest.skip(f"{INDEX_CSS} is not readable from this test environment")
    assert TOKENS_CSS.exists(), (
        f"{TOKENS_CSS} is missing: run `git submodule update --init` -- the frontend palette "
        "comes from the Space Works Design System submodule."
    )
    assert "spaceworks-design-system/tokens/tokens.css" in INDEX_CSS.read_text(encoding="utf-8"), (
        "frontend/src/index.css no longer imports the design-system tokens.css this guard checks."
    )
    # Strip comments first: a brace inside a comment would end the block scan early.
    return re.sub(r"/\*.*?\*/", "", TOKENS_CSS.read_text(encoding="utf-8"), flags=re.S)


def _block(css, selector):
    start = css.index(selector)
    return css[start:css.index("}", start)]


def _token(css, selector, name):
    match = re.search(rf"--color-{name}:\s*([\d\s]+);", _block(css, selector))
    assert match, f"--color-{name} is missing from {selector}"
    return tuple(int(part) for part in match.group(1).split())


def _luminance(rgb):
    def channel(value):
        c = value / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _assert_floor(css, scope_name, selector, foreground, backgrounds, floor):
    colour = _token(css, selector, foreground)
    for background in backgrounds:
        ratio = _contrast(colour, _token(css, selector, background))
        assert ratio >= floor, (
            f"{scope_name}: --color-{foreground} on --color-{background} "
            f"is {ratio:.2f}:1, below the {floor}:1 floor."
        )


@pytest.mark.parametrize("scope_name,selector", SCOPES)
@pytest.mark.parametrize("token", TEXT_TOKENS)
def test_text_tokens_meet_aa_on_every_background(scope_name, selector, token):
    _assert_floor(_css(), scope_name, selector, token, NEUTRALS + SOFTS, AA_BODY_TEXT)


@pytest.mark.parametrize("scope_name,selector", SCOPES)
@pytest.mark.parametrize("fill", FILLS)
def test_fill_labels_meet_aa_in_every_state(scope_name, selector, fill):
    states = (fill, f"{fill}-hover", f"{fill}-active")
    _assert_floor(_css(), scope_name, selector, f"on-{fill}", states, AA_BODY_TEXT)


@pytest.mark.parametrize("scope_name,selector", SCOPES)
def test_sidebar_text_and_current_item(scope_name, selector):
    css = _css()
    for token in ("ink", "muted", "accent-ink"):
        _assert_floor(css, scope_name, selector, token, ("sidebar", "sidebar-hover"), AA_BODY_TEXT)
    _assert_floor(css, scope_name, selector, "sidebar-active", ("sidebar",), NON_TEXT)
    _assert_floor(css, scope_name, selector, "on-accent", ("sidebar-active",), AA_BODY_TEXT)


@pytest.mark.parametrize("scope_name,selector", SCOPES)
def test_focus_indicator_stands_out_from_every_background(scope_name, selector):
    _assert_floor(_css(), scope_name, selector, "focus", NEUTRALS + ("sidebar",), NON_TEXT)


@pytest.mark.parametrize("scope_name,selector", SCOPES)
def test_control_boundary_is_visible(scope_name, selector):
    # `outline` is the legacy control boundary; the app's essential boundary role
    # (boundary-strong) is `muted` in light and `outline` in dark, both covered here.
    _assert_floor(_css(), scope_name, selector, "outline", ("bg", "surface", "panel"), NON_TEXT)
