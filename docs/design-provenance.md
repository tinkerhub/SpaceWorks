# Design provenance

## Current design: Space Works Design System v2.6.0

The frontend follows the **Space Works Design System v2.6.0**, commit `5225d59`
(`5225d59eddaedbad40360e8a0252b08ff3f10070`), from
[SpaceWorks-Labs/SpaceWorks-Design-System](https://github.com/SpaceWorks-Labs/SpaceWorks-Design-System). It is
consumed as a git submodule at `frontend/vendor/spaceworks-design-system`, pinned to that commit. The only
files copied out of it are the few the backend must serve itself (see "Outside the React app" below). A summary
of what the app takes from it is in [`/DESIGN.md`](../DESIGN.md).

- **Colours:** `frontend/src/index.css` imports the submodule's `tokens/tokens.css`, which defines the whole
  light and dark palette (`--color-*` RGB triplets), the brand hex constants and the chart series. The app
  declares no palette of its own. `frontend/src/styles/roles.css` points the app's pre-existing role names
  (`canvas`, `subtle`, `line-strong`, `success-bg`/`-fg`, `overlay`, `inverse` ...) at DS roles, and
  `tailwind.config.ts` exposes both the DS names and the old ones, so existing class strings keep working.
  `backend/tests/test_frontend_theme_contrast.py` checks the submodule's triplets against the DS contrast matrix.
- **Type:** open-licence fonts only. Outfit Bold 700 (display and headings), Outfit 400-700 (UI, body, and IDs/codes with tabular
  figures: the DS has no monospace family) and Unbounded 500-600 (one accent phrase). The `@font-face` rules
  are the submodule's own (in `tokens.css`); Vite bundles the `.woff2` files from `vendor/.../fonts/`.
- **Motion:** the DS motion tokens (120/180/240 ms; standard, enter and exit curves; enter, pop and slide
  distances) come from `tokens.css`. The motion templates are consumed from `vendor/.../motion/`, never copied:

  | DS file | App use |
  | --- | --- |
  | `box-open/react/boxOpen/shared.ts` (`BOX`, `ensureBoxCss`, `boxGroundColour`) | `components/brand/BoxLoader.tsx` (`BoxArt`, `BoxSpinner`, `LogoLoader`), behind `ui/Spinner`, `ui/Loader`, `PageLoader`, the App, staff and module-gate loading screens |
  | `box-open/react/brand/LogoBoxOverlay.tsx` + `animatedLogo.css` | `components/SpaceWorksLogo.tsx`: the hover/focus fold-and-open over the mark's symbol |
  | `theme-reveal/theme-reveal.js` + `theme-reveal.css` | `lib/themeReveal.ts`, called by `ThemeToggle` / `useTheme().toggle` |
  | `search/react/SearchField.css` | `ui/SearchInput` (`sw-search*` classes) |
  | `route-transition/route-transition.css`, `react/RouteTransitionGate.tsx`, `ScrollManager.tsx`, `TransitionLink.tsx` | `main.tsx` (gate and scroll manager), `[data-sw-main]` on every `#main-content`, the staff sidebar links |
  | `toast/toast.css` (`sw-fx-*`) + `toast/react/usePresence.ts` | `ui/Toast`, `ui/Modal`, `ui/DetailDrawer` enter and exit |
  | `kiosk-display/kiosk-display.css` | `.sw-kiosk` on the kiosk, scanner and event check-in station screens |
  | `collapse/collapse.css`, `skeleton/skeleton.css`, `sidebar/sidebar.css` + `react/useSlideIndicator.ts` | collapsible sections, skeletons, the sliding sidebar indicator |
  | `page-enter/page-enter.css` (`.sw-stagger`; the DS `StaggerGroup.tsx` imports the DS app's DelightProvider, so `components/delight/StaggerGroup.tsx` is a thin re-statement of it) | the public catalogue grid (`PublicInventoryPage`) and the makerspace directory (`LandingPage`) |
  | `feedback/react/delight.css` (`sw-delight-result`, `-pass`, `-logbook`; the family-level `feedback.css` carries a stray unconditional `animation: none` for these classes, so it is not used) | `components/delight/useDelight.ts` (`useDelightTouch`): result on every request-submitted, event-registration and event-feedback result; pass on the member's event check-in QR; logbook on the member activity panel |

  `frontend/src/styles/motion.css` keeps only what the app adds: the press sink, the Radix sheets' and menus'
  `data-state` enter/exit, and two documented adaptations. (1) The route fallback `.sw-route-enter` uses the DS
  timing with an opacity-only keyframe, because the DS rise would transform `[data-sw-main]` and offset its inline
  fixed dialogs and bars; the View Transition path animates a snapshot and keeps the rise. (2) The logo masters are
  drawn as `<img>`, so while the box cycle plays the symbol part is clipped (`clip-path`) instead of hiding inline
  symbol paths. **Delight is always on, an owner override of CR-MOTION-01:** the DS asks for a per-space
  "interface effects" opt-out; the owner decided against the switch, so none exists. Reduced motion still turns
  every delight moment off (JS gate plus the DS CSS floor), and DS SW-57's placement rule still keeps them off
  kiosk, scanner, self-checkout and check-in station paths. Delight not wired: return confetti (its only
  candidate returns are staff handover and `/checkout`, both DS-excluded), card tilt (no printed member card;
  catalogue cards keep the colour-only hover), Patch's 404 pet and `PatchMoment` (the walk sprite sheets they
  read are not in the submodule), the logo flap spring (superseded by the box-open cycle per SW-57/SW-362; the
  `<img>` masters have no flap paths), companion walk and glyph tilt (no such artwork). Also not adopted:
  scroll-reveal (no landing story here), and the sign-in facets, card-verify stamp and display slide fade (no
  matching screens). Reduced motion follows the DS floor: no animation, no transition.
- **Platform logo:** `components/SpaceWorksLogo.tsx` renders the DS `logo/lockup-horizontal*.svg`,
  `logo/lockup-stacked*.svg` and `logo/symbol*.svg` masters (full colour in light, reversed in dark) through its
  `variant` prop. Makerspace logos are unchanged.
- **Mascot:** `components/chrome/PatchMascot.tsx` imports Patch from the submodule's `mascot/compressed/` (light)
  and `mascot/dark/compressed/` (dark, the Warm Cream sticker border): the animated WebP, with the idle frame as the
  reduced-motion still. It appears only where the DS places it on product surfaces (mascot README, SW-57/SW-306):
  the 404 page, the archived-payments not-found state and the crash page, as decorative art beside real copy. List
  empty states keep the DS P17 dashed card with no illustration.
- **Favicon (the only exception):** `frontend/public/favicon.png`, the Tinker Space Inventory mark, stays the
  favicon and apple-touch icon, in the SPA and in `/control/`. The DS favicon/app icons are deliberately not used.

### Outside the React app

- **Link previews:** `frontend/index.html` points `og:image` and `twitter:image` (`summary_large_image`) at the
  submodule's `icons/og-1200x630.png`; Vite rewrites both to a hashed `/assets/` file at build time, so nothing is
  copied into `public/`. `theme-color` is the DS `#FFF4E8` / `#000000` pair.
- **`/control/` (django-unfold):** `backend/config/unfold.py` sets `COLORS.primary` to the brand spec's Maker Teal
  brand-mix ramp (A.3), `COLORS.base` to the DS light and dark neutrals, `COLORS.font` to Deep Ink / Cream with the
  DS muted greys, a 10 px control radius, no forced theme (Unfold's Light / Dark / System switch), the horizontal
  lockup as `SITE_LOGO` (reversed in dark), and Outfit through `static/brand/control.css`. The lockup SVGs and
  `Outfit-Variable.woff2` (with `OFL-Outfit.txt`) are copied into `backend/apps/makerspaces/static/brand/` because
  the production backend image cannot read the frontend submodule; `docs/brand/README.md` lists them.
- **Email:** `backend/templates/email/base.html` uses the DS light palette inline (Cream page, white card with a
  `line` border and 16 px radius, Deep Ink text, Maker Teal links, `surface` footer with `muted` text) and a text
  wordmark header. Telegram and the account emails are plain text and carry no styling.
- **Not customised:** Swagger UI / ReDoc at `/docs/` and `/redoc/` keep the drf-spectacular defaults, and the
  backend serves no custom error pages.

### Licences of what the app uses from the design system

| Asset | Licence | File in the submodule |
| --- | --- | --- |
| Design-system tokens, motion CSS, logo and mascot artwork | AGPL-3.0-or-later (the DS repository licence) | `LICENSE`, `README.md` "License" |
| Outfit (variable) | SIL Open Font License 1.1 | `fonts/LICENSES/OFL-Outfit.txt` (also copied beside the backend copy) |
| Unbounded (variable) | SIL Open Font License 1.1 | `fonts/LICENSES/OFL-Unbounded.txt` |

**Gilroy is not used.** The design system's display face ships under a free EULA that forbids redistributing the
font (clause f), and serving it from this AGPL app's builds would do exactly that. The owner decided on
2026-11-27 to ship open-weight fonts only, so `frontend/postcss.config.js` removes the Gilroy `@font-face` rules
that the submodule's `tokens.css` declares, and headings use Outfit Bold 700 instead. Do not re-add Gilroy.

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
