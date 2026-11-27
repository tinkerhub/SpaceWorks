# Design

The SpaceWorks web frontend follows the **Space Works Design System v2.6.0** (commit `5225d59`), vendored as the
git submodule `frontend/vendor/spaceworks-design-system`. The submodule is the source of truth for colours, fonts,
motion tokens and the platform logo; the app adds only aliases. Provenance and licences:
[docs/design-provenance.md](docs/design-provenance.md). The DS rules themselves start at
`frontend/vendor/spaceworks-design-system/docs/current-rules.md`.

## Where things live

| What | File |
| --- | --- |
| Palette, brand constants, chart series, motion tokens, `@font-face` | submodule `tokens/tokens.css`, imported by `frontend/src/index.css` |
| App role aliases (`--sw-*`) | `frontend/src/styles/roles.css` |
| Tailwind names (DS and legacy) | `frontend/tailwind.config.ts` |
| Type scale | `frontend/src/styles/type.css` |
| Buttons, chips, cards, tables / form controls | `frontend/src/styles/components.css` / `controls.css` |
| Motion | `frontend/src/styles/motion.css` + submodule `motion/{collapse,skeleton,sidebar}` (+ the `useSlideIndicator` hook) |
| Platform logo | `frontend/src/components/SpaceWorksLogo.tsx` (submodule `logo/`) |

## Colour

Light is the default; the persisted Light/Dark toggle sets `.dark` on `<html>`. Light: Warm Cream page `#FFF4E8`,
white panels, Deep Ink text `#142C2A`, Maker Teal accent `#006E63`, Workshop Orange emphasis `#FF7447`, Citron
success `#DFFF8F`, Warm Yellow warn `#FFD447`, Sky info `#B5CDFF`, danger `#B91C1C`. Dark is one neutral black
family (`#000` page, `#0B0B0B` surface, `#141414` panel), Cream text, Citron focus; the bright fills stay the same.

Fills take their `on-*` label (`bg-success text-on-success`); standalone coloured text uses `*-ink`. Text is never
translucent. Old Tailwind names keep working:

| App name | DS role |
| --- | --- |
| `canvas` / `subtle` / `fill` | `panel` / `bg` / `surface` |
| `emphasis` (neutral hover fill) | `hover` (DS `emphasis`, orange, is `emphasis-fill`) |
| `line` / `line-strong` | `line` (decorative) / `boundary-strong` (muted light, outline dark) |
| `ink-secondary` / `ink-muted` / `ink-disabled` | `ink` / `muted` / `muted` |
| `primary` / `on-primary` / `accent-bright` | `accent` / `on-accent` / `accent-hover` |
| `secondary` / `on-secondary` / `secondary-ink` | `emphasis` / `on-emphasis` / `brand-ink` |
| `success-bg`, `warning-bg`, `info-bg` (+ `-fg`) | light: solid fill + `on-*`; dark: `*-soft` + `*-ink` |
| `danger-bg` / `danger-fg` / `danger-border` | `emphasis-soft` / `danger` / `danger-line` |
| `overlay` / `inverse` | `scrim` at 0.4 / Deep Ink (light), `hover` (dark) |

New names: `hover`, `boundary-strong`, `state-indicator`, `accent-soft`, the `brand*` family, `emphasis-fill`,
`*-hover`/`*-active`/`*-soft`, `danger-line`, `sidebar*`, `scrim`, `chart-1`..`chart-5`, `chart-edge`.

## Type

Open-licence fonts only (SIL OFL). Outfit Bold 700 for display and headings (`h1`-`h6`, `text-h1`, `text-h2`,
`text-display-*`); Outfit 400-700 for everything else, with page/panel/section titles at 600; IDs, codes and QR values are Outfit with tabular,
slashed-zero figures (`font-mono` maps to Outfit: the DS has no monospace family); Unbounded is `font-accent`, one
phrase per layout. `font-synthesis: none` is on. The DS display face, Gilroy, is **not shipped**: its free
licence forbids redistributing the font, so `frontend/postcss.config.js` drops the submodule's Gilroy `@font-face`
rules and the build never bundles the file.

## Motion

Tokens: fast 120 ms (press, hover, exit), base 180 ms (overlays, indicators), slow 240 ms (route settle);
`ease-standard`, `ease-enter`, `ease-exit` (also Tailwind `duration-fast/base/slow`). Transform and opacity only,
hover colour changes instantly, buttons sink to 0.98 when pressed. Scrims fade, dialogs pop (rise on phones),
drawers slide from their edge, toasts rise, Radix menus/popovers/selects drop 4 px in and out, collapsible sections
and sidebar groups unfold, one indicator box slides to the current sidebar row, the main region fades in on page
enter (opacity only, so inline fixed dialogs are never offset), skeletons are still and progress fills scale. `prefers-reduced-motion: reduce` removes every
animation and transition.

## Components and chrome

Controls (buttons, inputs, icon buttons, segmented controls, menu items) use the 10px control radius and a 44px
target at every size; cards and dialogs 16px; status pills are fully round (solid success/warn/info fills with
on-* labels, accent soft, danger as panel + danger-line border, neutral surface + line). The staff sidebar is the
DS Citron ground (`#0B0B0B` in dark), 256px wide, with 44px rows and a filled `sidebar-active` current row. Logos
meet the DS minimums (brand spec F.3) through `SpaceWorksLogo`'s `variant`: the stacked lockup 180px wide in the
sidebar, the 48px symbol on the icon rail and the 72px mobile top bar, the horizontal lockup (180px wide or more) in
the public header from 768px (the symbol below it), the footer and centred pages.

Phones (house breakpoints 375 / 768 / 1024 / 1280; Tailwind `sm` 640, `md` 960): every `Modal` becomes a bottom
sheet below 640px (full width, top corners rounded, home-indicator inset kept clear, footer outside the scrolling
body); `DataTable` renders one card per row below 640px, placing each column by its `phone` role (`lead`, `title`,
`status`, `detail`, `actions`, `hidden`) with sorting and select-all kept; other lists follow the same
`useMediaQuery` switch (`panels/QueuesList.tsx`) or scroll inside their own labelled `Table` region. Sticky headers
are opaque and cover the notch inset; full-height screens use `dvh`; Button labels may wrap below 640px. A pre-paint script (`public/boot.js`) restores a saved Dark choice
before first paint, and `theme-color` follows the app theme.

## Favicon exception

The favicon, apple-touch icon and social image stay `frontend/public/favicon.png` (the Tinker Space Inventory
mark), including at runtime for a makerspace without its own logo (`lib/branding.ts`); a makerspace logo, when
set, replaces it on that space's pages. Everywhere the app shows its own platform brand mark it uses the DS logo;
makerspace logos are unchanged.
