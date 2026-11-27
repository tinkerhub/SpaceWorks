# Space Works Brand

This edition uses two marks, each in its own place:

- **Inside the app**, the platform's own brand is the official **Space Works** logo from the
  [Space Works design system](https://github.com/SpaceWorks-Labs/SpaceWorks-Design-System), pinned as the
  submodule `frontend/vendor/spaceworks-design-system`. Makerspace logos are the makerspaces' own.
- **The browser tab icon** is TinkerHub's **Tinker Space Inventory** tile: white "TINKER SPACE / Inventory"
  lettering on a black rounded square. It is deliberately kept and is not replaced with the design-system icons.

The product name in text stays **Space Works**.

## Where each mark is used

| Where | Mark | File |
|---|---|---|
| Headers, staff sidebar, footer, sign-in and platform pages | Space Works lockup or symbol (light or reversed per theme) | `frontend/src/components/SpaceWorksLogo.tsx`, importing `vendor/spaceworks-design-system/logo/*.svg` |
| Browser favicon, Apple touch icon, link previews (`og:image`, `twitter:image`) | Tinker Space Inventory tile | `frontend/public/favicon.png` |
| Makerspace pages with no logo of their own (runtime favicon) | Tinker Space Inventory tile | `frontend/src/lib/branding.ts` falls back to `/favicon.png` |
| `/control/` header icon and favicon | Tinker Space Inventory tile | `backend/apps/makerspaces/static/brand/logo.png`, wired in `backend/config/unfold.py` |
| Repository README header | Space Works banner | `docs/readme/banner.svg` and `banner-dark.svg`, copied from the official project |

[`logo.png`](logo.png) (220 × 220 PNG) is the master copy of the tile. To change the tab icon, replace
`frontend/public/favicon.png` and the `/control/` copy with the new image; they must stay identical.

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
