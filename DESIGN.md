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
| Motion | submodule `motion/*` (CSS imported by `frontend/src/index.css`; hooks and components imported in place, see Motion below) + app additions in `frontend/src/styles/motion.css` |
| Loaders | `frontend/src/components/brand/BoxLoader.tsx` (the DS box-open `LogoLoader`, `BoxSpinner`, `BoxArt`), used by `ui/Spinner.tsx` |
| Platform logo | `frontend/src/components/SpaceWorksLogo.tsx` (submodule `logo/`) |
| Link-preview image | `frontend/index.html` `og:image` / `twitter:image` → submodule `icons/og-1200x630.png` (build-time asset) |
| `/control/` theme and logo | `backend/config/unfold.py` + `backend/apps/makerspaces/static/brand/` (copied lockups, Outfit, `control.css`) |
| HTML email wrapper | `backend/templates/email/base.html` (inline DS light palette, text wordmark) |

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
hover colour changes instantly, buttons sink to 0.98 when pressed. `prefers-reduced-motion: reduce` is a floor: no
animation, no transition, the same usable end state (loaders show the still, open logo).

Every family comes from the submodule's `motion/` folder (DS `docs/motion.md`, `docs/motion-flow.md`, CR-MOTION-01):

| Family | Where in the app |
| --- | --- |
| **box-open** (the animated Space Works logo) | Page and panel loading is the looping box (`LogoLoader`: the app and staff loading screens, module gates, `ui/Loader` and `PageLoader`); inline busy states are the small box (`ui/Spinner`, mono inside buttons). There is no generic spinner. Every Space Works mark (`SpaceWorksLogo`) folds shut and opens once (2200 ms) on mouse/pen hover or keyboard focus of its link: never on touch, never under reduced motion, never restarted mid-cycle, never resized. Makerspace logos never animate. |
| **theme-reveal** | `ThemeToggle` and the staff account-menu item: the new theme grows as a circle from the control (720 ms View Transition); pressing again reverses it; without View Transitions or under reduced motion it switches instantly. |
| **search** | `ui/SearchInput`: on focus the border eases to the focus colour and the magnifier turns accent and nudges 2 px. |
| **route-transition** | Only the main region (`[data-sw-main]`) moves on a page change; chrome stays still. Staff sidebar links run a View Transition (out 180 ms, in 240 ms with a rise); other navigations replay the same timing as an opacity-only fade (adaptation: a transformed main region would offset the inline fixed dialogs and the request-cart bar). Focus moves to the main region on a path change; new pages open at the top; back/forward restore scroll. |
| **toast**, **overlays** | Toasts, `Modal` and `DetailDrawer` stay mounted (inert) while they exit: toasts drop back, dialogs shrink (sink on phones), drawers slide back, scrims fade; exits take 75% of the entrance. Radix sheets and menus animate in and out by `data-state`. |
| **kiosk-display** | `.sw-kiosk` on the kiosk, scanner and event check-in station screens zeroes every motion distance, so layers only fade. |
| **collapse**, **skeleton**, **sidebar**, **hover-press** | Collapsible sections and sidebar groups unfold; skeletons are still; one indicator slides to the current sidebar row; press sink and colour-only hover. |
| **delight** (page-enter stagger, feedback touches) | **Always on.** The public catalogue grid and the makerspace directory assemble on first load (`StaggerGroup`: first eight items rise 6 px, 30 ms apart, never replayed by refetch, pagination or filtering). Submitted results arrive with a small scale-in (request submitted on the borrow desk, print and machine-service trackers; event registration; event feedback, public and in the member area). The member's event check-in QR tears in when opened (pass); the member's activity log opens like a cover (logbook). Off under reduced motion and on kiosk, scanner, self-checkout and check-in station paths (`components/delight/useDelight`). |

**Owner override of CR-MOTION-01:** the DS makes delight "default on with the space's opt-out". The owner decided
against the switch ("no need for switch, always on"), so there is no per-space "interface effects" setting and
nothing reads one. Reduced motion is not a preference and still turns every delight moment off.

Delight moments not wired: **return confetti** (DS: only on a completed return, never in staff, kiosk, scanner or
checkout flows; this app's returns happen only in staff handover and on the `/checkout` self-checkout screen, both
excluded), the **card tilt and flip** (the member's printed card; this app has none, and catalogue cards keep the
DS colour-only hover), **Patch moments** (the 404 pet and the trotting `PatchMoment` need walk sprite sheets the
submodule does not ship; Patch already appears as the animated WebP on the 404, crash and archived-payments pages),
the **logo flap spring and pop** (DS SW-57 records it as superseded by the box-open hover cycle, SW-362/367, which
the app plays; the masters are drawn as `<img>`, so there are no flap paths to turn), and the **companion walk**
and **glyph tilt** (no companion or DS glyph artwork here).
**scroll-reveal** is the DS landing-page story, which this app's directory landing page does not have; the sign-in
facets, card-verify stamp and space-display slide fade have no matching screen here.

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
body); `DataTable` renders one card per row below 768px (the DS `md` breakpoint), placing each column by its `phone` role (`lead`, `title`,
`status`, `detail`, `actions`, `hidden`) with sorting and select-all kept; other lists follow the same
`useMediaQuery` switch (`panels/QueuesList.tsx`) or scroll inside their own labelled `Table` region. Sticky headers
are opaque and cover the notch inset; full-height screens use `dvh`; Button labels may wrap below 640px. A pre-paint script (`public/boot.js`) restores a saved Dark choice
before first paint, and `theme-color` follows the app theme.

## Layouts and navigation (DS UX spec, UX rules)

- **Breakpoints:** the staff sidebar and the public header's section links fold into a drawer/sheet below
  **1024px** (house breakpoint, UX-5.3), not at Tailwind `md`. Staff content is 1120px wide with 16 / 24 / 36px
  gutters at 375 / 768 / 1280 (L1).
- **Bottom tabs (UX-9.9):** `components/chrome/BottomTabBar` (64px, icon plus label, 44px targets, home-indicator
  inset, past five destinations the rest under "More"). The handout-only staff console uses it below 1024px instead
  of the drawer, with the account chip moved into the top bar (`StaffShell compactNav="bottom-tabs"`, ux-spec §2.5);
  the member area uses it on phones (S16). Both are built from the same gated tab lists as the desktop navigation.
  Member sections are `?tab=` URLs (UX-9.5).
- **Page-header actions (P2, UX-4.1, UX-5.4):** `components/chrome/HeaderActions` keeps one filled primary and one
  outline secondary (paired export formats share one "Export" menu) with the rest under "⋯"; on phones it collapses to
  the primary plus "⋯".
- **Focus after navigation (UX-9.11):** the DS route gate moves focus to `#main-content` on a path change; menu sheets
  that close because a link was chosen leave it there instead of returning it to the menu button.
- **Auth (L8):** brand panel beside the form from 1024px, a 120px brand band above it from 768px, form only on phones.
- **Kiosk (L10):** `components/chrome/KioskHeader` (brand and station context, no site navigation) on the event
  check-in station; `KIOSK_TARGETS` gives 56px targets on the station, the public desk and the scanner.
- **Mascot:** Patch (`components/chrome/PatchMascot`, from the submodule) only on the 404 and crash pages.

## Favicon exception

The favicon and apple-touch icon are the only surfaces that keep the Tinker Space Inventory mark:
`frontend/public/favicon.png` in the SPA (also at runtime for a makerspace without its own logo, `lib/branding.ts`;
a makerspace logo, when set, replaces it on that space's pages) and its identical copy
`backend/apps/makerspaces/static/brand/logo.png` as the `/control/` favicon. Everything else the platform brands
uses the DS: the in-app logo, the link-preview card, the `/control/` header lockup and palette, and the HTML
email wrapper. Makerspace logos are unchanged. Details: `docs/brand/README.md`.
