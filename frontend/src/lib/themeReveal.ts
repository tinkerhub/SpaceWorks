// The DS theme switch (motion/theme-reveal, Design System v2.6.0), consumed from the submodule: the framework-free
// controller registers `SwThemeReveal` on globalThis; its stylesheet (theme-reveal.css) is imported by index.css.
// With View Transitions the new theme grows from the toggle as a circle (--sw-theme-duration, 720 ms); a second
// press while it runs reverses the same circle. Without View Transitions, or under reduced motion, the theme simply
// changes. The app keeps owning persistence: `apply` is our setTheme.
import "../../vendor/spaceworks-design-system/motion/theme-reveal/theme-reveal.js";

type Theme = "light" | "dark";
type ThemeRevealApi = {
  switchTheme: (next: Theme, origin?: HTMLElement | null, options?: { apply: (value: Theme) => void }) => Promise<void>;
};

/** Switch to `next`, revealing it from `origin`. The theme is always applied, even if the animation fails. */
export function revealTheme(next: Theme, origin: HTMLElement | null, apply: (value: Theme) => void): void {
  const api = (globalThis as typeof globalThis & { SwThemeReveal?: ThemeRevealApi }).SwThemeReveal;
  if (!api) {
    apply(next);
    return;
  }
  void api.switchTheme(next, origin, { apply }).catch(() => undefined);
}
