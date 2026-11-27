# Design provenance

## Current design: Space Works Design System v2.6.0

The frontend follows the **Space Works Design System v2.6.0**, commit `5225d59`
(`5225d59eddaedbad40360e8a0252b08ff3f10070`), from
[SpaceWorks-Labs/SpaceWorks-Design-System](https://github.com/SpaceWorks-Labs/SpaceWorks-Design-System). It is
consumed as a git submodule at `frontend/vendor/spaceworks-design-system`, pinned to that commit, so nothing from
it is copied into this repository. A summary of what the app takes from it is in [`/DESIGN.md`](../DESIGN.md).

- **Colours:** `frontend/src/index.css` imports the submodule's `tokens/tokens.css`, which defines the whole
  light and dark palette (`--color-*` RGB triplets), the brand hex constants and the chart series. The app
  declares no palette of its own. `frontend/src/styles/roles.css` points the app's pre-existing role names
  (`canvas`, `subtle`, `line-strong`, `success-bg`/`-fg`, `overlay`, `inverse` ...) at DS roles, and
  `tailwind.config.ts` exposes both the DS names and the old ones, so existing class strings keep working.
  `backend/tests/test_frontend_theme_contrast.py` checks the submodule's triplets against the DS contrast matrix.
- **Type:** Gilroy ExtraBold 800 (display and headings), Outfit 400-700 (UI, body, and IDs/codes with tabular
  figures: the DS has no monospace family) and Unbounded 500-600 (one accent phrase). The `@font-face` rules
  are the submodule's own (in `tokens.css`); Vite bundles the `.woff2` files from `vendor/.../fonts/`.
- **Motion:** the DS motion tokens (120/180/240 ms; standard, enter and exit curves; enter, pop and slide
  distances) come from `tokens.css`. The collapse, skeleton and sidebar-indicator templates are imported from
  `vendor/.../motion/`; the overlay, toast, menu and press rules are transcribed into
  `frontend/src/styles/motion.css` because the DS overlay file also carries demo skins and a presence-based
  exit mechanism these primitives do not use. Reduced motion follows the DS floor: no animation, no transition.
- **Platform logo:** `components/SpaceWorksLogo.tsx` renders the DS `logo/lockup-horizontal*.svg`,
  `logo/lockup-stacked*.svg` and `logo/symbol*.svg` masters (full colour in light, reversed in dark) through its
  `variant` prop. Makerspace logos are unchanged.
- **Favicon (exception):** `frontend/public/favicon.png`, the Tinker Space Inventory mark, stays the favicon,
  apple-touch icon and social image. The DS `icons/` set is deliberately not used.

### Licences of what the app uses from the design system

| Asset | Licence | File in the submodule |
| --- | --- | --- |
| Design-system tokens, motion CSS and logo artwork | AGPL-3.0-or-later (the DS repository licence) | `LICENSE`, `README.md` "License" |
| Outfit (variable) | SIL Open Font License 1.1 | `fonts/LICENSES/OFL-Outfit.txt` |
| Unbounded (variable) | SIL Open Font License 1.1 | `fonts/LICENSES/OFL-Unbounded.txt` |
| Gilroy Light and ExtraBold (free weights only) | Radomir Tinkov Free Font EULA (2016) | `fonts/LICENSES/Gilroy-Free-Font-EULA.txt` |

The Gilroy EULA permits web-font use through `@font-face` (clause h) and embedding in software (clauses d, i),
but forbids redistributing the font or making it available to third parties (clause f). This repository does
not redistribute it: the file stays in the design-system submodule, whose owners publish it. Builds of the app
do serve it as a web font. Only the two free weights may ever be used; the paid Gilroy weights are not licensed
(DS decision SW-299).

## Earlier designs

From the 2026-10 redesign until the design-system adoption the app used its own token layer over a pastel
palette (sky accent, pink secondary) with Bricolage Grotesque, Figtree and JetBrains Mono from `@fontsource`
packages.

Before that SpaceWorks used a "blueprint" look adapted from
[tinkerhub/kanakku-pusthakam](https://github.com/tinkerhub/kanakku-pusthakam),
revision `a8781b3d248135e51dde3c1b6b2807be85976b46`, a community-maintained fork of
SpaceWorks under AGPL-3.0-or-later (see the repository LICENSE and NOTICE). Its
grid background, hard offset shadows, card tilts and Clash Display / Instrument Sans
fonts have been removed.
