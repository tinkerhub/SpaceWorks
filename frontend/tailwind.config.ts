import type { Config } from "tailwindcss";

/* Colours come from the Space Works Design System palette (vendor/spaceworks-design-system/tokens/tokens.css,
   RGB triplets) and the app role layer (src/styles/roles.css). Names are additive: every class the app already
   used keeps resolving, and the DS role names are available beside them. */
const rgb = (name: string) => `rgb(var(--color-${name}) / <alpha-value>)`;
const chart = (name: string) => `rgb(var(--chart-${name}) / <alpha-value>)`;
const role = (name: string) => `var(--sw-${name})`;

/* DS fill families: fill, -hover, -active, on-fill, -soft and the readable -ink where the DS defines one. */
const family = (name: string, extras: string[]) =>
  Object.fromEntries([name, `${name}-hover`, `${name}-active`, `on-${name}`, ...extras].map((key) => [key, rgb(key)]));

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      /* sm 640 / md 960 / lg 1200, in rem like Tailwind's own xl/2xl so they sort together. */
      screens: {
        sm: "40rem",
        md: "60rem",
        lg: "75rem",
      },
      colors: {
        /* DS neutrals and text. */
        bg: rgb("bg"),
        surface: rgb("surface"),
        panel: rgb("panel"),
        hover: rgb("hover"),
        line: rgb("line"),
        outline: rgb("outline"),
        ink: rgb("ink"),
        muted: rgb("muted"),
        focus: rgb("focus"),
        scrim: rgb("scrim"),
        "boundary-strong": role("boundary-strong"),
        "state-indicator": rgb("accent-ink"),

        /* DS fills. `emphasis` itself is the app's neutral role (below); Workshop Orange is `emphasis-fill`. */
        ...family("accent", ["accent-soft", "accent-ink"]),
        ...family("brand", ["brand-soft", "brand-ink", "brand-boundary"]),
        ...family("emphasis", ["emphasis-soft"]),
        "emphasis-fill": rgb("emphasis"),
        ...family("success", ["success-soft", "success-ink"]),
        ...family("warn", ["warn-soft", "warn-ink"]),
        ...family("info", ["info-soft", "info-ink"]),
        ...family("danger", ["danger-line"]),
        sidebar: rgb("sidebar"),
        "sidebar-hover": rgb("sidebar-hover"),
        "sidebar-active": rgb("sidebar-active"),
        "chart-1": chart("1"),
        "chart-2": chart("2"),
        "chart-3": chart("3"),
        "chart-4": chart("4"),
        "chart-5": chart("5"),
        "chart-edge": chart("edge"),

        /* Pre-DS names, re-pointed. `secondary` (the old pink) is the app's decorative second colour (loader and
           empty-state dots, avatar/chip/stat tones, auth tiles), so it becomes DS emphasis, Workshop Orange, as
           brand spec H.4 remaps those staff/shared sites; orange has no text ink, so `secondary-ink` is brand-ink.
           The one stranger-facing main action, `.desk-button-secondary`, uses `brand` in components.css. */
        "accent-bright": rgb("accent-hover"),
        secondary: rgb("emphasis"),
        "secondary-ink": rgb("brand-ink"),
        "on-secondary": rgb("on-emphasis"),

        /* App roles. */
        canvas: rgb("panel"),
        subtle: rgb("bg"),
        fill: rgb("surface"),
        emphasis: rgb("hover"),
        "line-strong": role("boundary-strong"),
        "ink-secondary": rgb("ink"),
        "ink-muted": rgb("muted"),
        "ink-disabled": rgb("muted"),
        primary: rgb("accent"),
        "on-primary": rgb("on-accent"),
        "success-bg": role("success-bg"),
        "success-fg": role("success-fg"),
        "warning-bg": role("warning-bg"),
        "warning-fg": role("warning-fg"),
        "danger-bg": role("danger-bg"),
        "danger-fg": rgb("danger"),
        "danger-border": rgb("danger-line"),
        "info-bg": role("info-bg"),
        "info-fg": role("info-fg"),
        overlay: role("overlay"),
        inverse: role("inverse"),
        "on-inverse": role("on-inverse"),
      },
      fontFamily: {
        /* Gilroy ships only Light 300 / ExtraBold 800 (free weights); Outfit carries 400-700 text. */
        display: ['"Gilroy"', '"Outfit"', "ui-sans-serif", "system-ui", "sans-serif"],
        sans: ['"Outfit"', "ui-sans-serif", "system-ui", "-apple-system", '"Segoe UI"', "sans-serif"],
        accent: ['"Unbounded"', '"Outfit"', "ui-sans-serif", "system-ui", "sans-serif"],
        /* The DS has no monospace family: IDs and codes are Outfit with tabular figures (styles/type.css). */
        mono: ['"Outfit"', "ui-sans-serif", "system-ui", "sans-serif"],
      },
      boxShadow: {
        overlay: role("shadow-overlay"),
        float: role("shadow-overlay"),
        segment: role("shadow-segment"),
        /* Cards are flat in the DS; the old elevation names resolve to flat or to the overlay shadow. */
        raised: "0 0 #0000",
        soft: "0 0 #0000",
        "soft-lg": role("shadow-overlay"),
        "elev-1": "0 0 #0000",
        "elev-2": role("shadow-overlay"),
        "elev-3": role("shadow-overlay"),
        "brutal-sm": "0 0 #0000",
        brutal: "0 0 #0000",
        "brutal-lg": role("shadow-overlay"),
        "hardsoft-warn": "0 0 #0000",
        "hardsoft-success": "0 0 #0000",
        "hardsoft-secondary": "0 0 #0000",
        "hardsoft-accent": "0 0 #0000",
      },
      borderRadius: {
        sm: "8px",
        DEFAULT: "8px",
        /* DS control radius (10) for inputs, nav items and other `rounded-md` controls. */
        md: "var(--radius-control)",
        /* DS card radius (16). */
        lg: "16px",
        xl: "20px",
        "2xl": "24px",
        "3xl": "28px",
        control: "var(--radius-control)",
        card: "16px",
      },
      /* DS motion tokens (tokens.css); reduced motion zeroes the durations there. */
      transitionDuration: {
        fast: "var(--sw-dur-fast)",
        base: "var(--sw-dur-base)",
        slow: "var(--sw-dur-slow)",
      },
      transitionTimingFunction: {
        standard: "var(--sw-ease-standard)",
        enter: "var(--sw-ease-enter)",
        exit: "var(--sw-ease-exit)",
        "out-soft": "cubic-bezier(0.32, 0.72, 0, 1)",
        "ease-out-soft": "cubic-bezier(0.32, 0.72, 0, 1)",
      },
      backgroundSize: {
        blueprint: "24px 24px",
      },
    },
  },
  plugins: [],
} satisfies Config;
