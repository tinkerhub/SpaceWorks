# Space Works Brand

This edition uses two marks, each in its own place:

- **Everywhere except the favicon**, the platform's own brand is the official **Space Works** logo, palette
  and type from the [Space Works design system](https://github.com/SpaceWorks-Labs/SpaceWorks-Design-System),
  pinned as the submodule `frontend/vendor/spaceworks-design-system`: the React app, the `/control/` Django
  admin, the HTML email wrapper and the link-preview card. Makerspace logos are the makerspaces' own.
- **The browser tab icon (favicon) only** is TinkerHub's **Tinker Space Inventory** tile: white "TINKER
  SPACE / Inventory" lettering on a black rounded square. It is deliberately kept (owner decision) and is not
  replaced with the design-system icons. No other surface uses it.

The product name in text stays **Space Works**.

## Where each mark is used

| Where | Mark | File |
|---|---|---|
| Headers, staff sidebar, footer, sign-in and platform pages | Space Works lockup or symbol (light or reversed per theme) | `frontend/src/components/SpaceWorksLogo.tsx`, importing `vendor/spaceworks-design-system/logo/*.svg` |
| Browser favicon and Apple touch icon | Tinker Space Inventory tile | `frontend/public/favicon.png` |
| Link previews (`og:image`, `twitter:image`, `summary_large_image`) | DS social card (Cream 1200 × 630, stacked lockup) | `frontend/index.html` references the submodule's `icons/og-1200x630.png`; Vite emits it as a hashed asset at build time |
| Makerspace pages with no logo of their own (runtime favicon) | Tinker Space Inventory tile | `frontend/src/lib/branding.ts` falls back to `/favicon.png` |
| `/control/` sidebar header | Space Works horizontal lockup (full colour light, reversed dark) | `backend/apps/makerspaces/static/brand/lockup-horizontal*.svg`, wired as `SITE_LOGO` in `backend/config/unfold.py` |
| `/control/` favicon | Tinker Space Inventory tile | `backend/apps/makerspaces/static/brand/logo.png` (`SITE_FAVICONS`) |
| HTML emails (header, colours, type) | Text wordmark "Space Works" on a Deep Ink band, DS light palette | `backend/templates/email/base.html` |
| Telegram, SMS and plain-text emails | Plain text, no styling | nothing to brand |
| Repository README header | Space Works banner | `docs/readme/banner.svg` and `banner-dark.svg`, copied from the official project |

[`logo.png`](logo.png) (220 × 220 PNG) is the master copy of the tile. To change the tab icon, replace
`frontend/public/favicon.png` and the `/control/` copy with the new image; they must stay identical.

**Why the email header is a text wordmark.** The DS asks for the stacked lockup as a 180 px PNG when an email
shows a header, but an email image needs an absolute URL that every recipient can fetch. This app has none it
can rely on: `PUBLIC_APP_BASE_URL` is optional, split deployments serve the SPA and the API from different
origins, many clients block remote images by default, and data-URI or inline-SVG images are stripped by Gmail.
The header therefore sets "Space Works" in the DS type on a Deep Ink band (Cream on Deep Ink, 13.60:1).

## Design-system files copied into the backend

The production backend image cannot read the frontend submodule, so `/control/` serves its own copies from
`backend/apps/makerspaces/static/brand/`. Only these are copied; re-copy them when the submodule is bumped.

| File | From the submodule | Licence |
|---|---|---|
| `lockup-horizontal.svg`, `lockup-horizontal-reversed.svg` | `logo/` | AGPL-3.0-or-later (the DS repository licence, same as this app) |
| `fonts/Outfit-Variable.woff2` | `fonts/` | SIL Open Font License 1.1, text beside it in `fonts/OFL-Outfit.txt` |

`control.css` (the Outfit `@font-face` and `--font-sans` override) and the `COLORS` in `backend/config/unfold.py`
(the brand spec's Maker Teal brand-mix ramp, DS neutrals, Deep Ink / Cream text) are written here, not copied.
Unbounded and Gilroy are not copied: `/control/` has no accent phrase, and Gilroy is never shipped.

Use the Space Works logo as the design system supplies it: never recolour it with CSS filters, and keep the
design system's minimum sizes (lockup at least 180 px wide, symbol at least 48 px).

## Colour and type

Colours, motion and the logo rules come from the design system; see [`DESIGN.md`](../../DESIGN.md) for the
palette, the old-to-new token map and the components, and [`design-provenance.md`](../design-provenance.md)
for sources and licences. This edition ships **open-licence fonts only** (Outfit and Unbounded, SIL OFL);
the design system's Gilroy face is not used.

## Tile usage

**Do**
- Use the tile as supplied, on any background; its own black square provides the contrast.
- Give it clear space of at least a quarter of its width on all sides.

**Don't**
- Recolour, stretch, crop or redraw the tile.
- Add shadows, gradients or outlines.
