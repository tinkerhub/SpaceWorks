import { useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { cn } from "../lib/cn";
import { useTheme } from "./ThemeToggle";
// DS motion/box-open: the hover/focus cycle laid over the mark's symbol (fold shut, then open, 2200 ms). Consumed
// from the submodule; it starts on mouse/pen enter or keyboard focus-visible of the host link, never on touch or
// under reduced motion, finishes once started and never changes the mark's size.
import { LogoBoxOverlay } from "../../vendor/spaceworks-design-system/motion/box-open/react/brand/LogoBoxOverlay";
// Space Works Design System logo masters (vendor/spaceworks-design-system/logo, docs/ui-brand-spec.md F). Full
// colour on light grounds, the reversed (Cream) artwork on dark; never recoloured with CSS. The favicon is NOT
// one of these: it stays the Tinker Space Inventory tile (public/favicon.png).
import lockupLight from "../../vendor/spaceworks-design-system/logo/lockup-horizontal.svg";
import lockupDark from "../../vendor/spaceworks-design-system/logo/lockup-horizontal-reversed.svg";
import stackedLight from "../../vendor/spaceworks-design-system/logo/lockup-stacked.svg";
import stackedDark from "../../vendor/spaceworks-design-system/logo/lockup-stacked-reversed.svg";
import symbolLight from "../../vendor/spaceworks-design-system/logo/symbol.svg";
import symbolDark from "../../vendor/spaceworks-design-system/logo/symbol-reversed.svg";

/** DS brand spec F.3: `symbol` (top bars below tablet, the icon rail), `horizontal` (public header from 768px,
 *  footer, centred pages), `stacked` (the 256px staff sidebar, where the horizontal lockup cannot reach 48px). */
export type SpaceWorksLogoVariant = "symbol" | "horizontal" | "stacked";

type SpaceWorksLogoProps = {
  /** Artwork height in px (the width follows the master's proportions); never below the DS minimum. */
  size?: number;
  variant?: SpaceWorksLogoVariant;
  /** Shorthand for `variant="horizontal"` (symbol + outlined "Space Works" wordmark). */
  withWordmark?: boolean;
  /**
   * With a lockup: show it only from 768px and the 48px symbol below it, as the DS does for
   * the public header (brand spec F.3), where a phone has no room for a lockup.
   */
  compactBelowTablet?: boolean;
  className?: string;
};

// viewBox proportions of the masters: lockup-horizontal 360x58, lockup-stacked 360x128, symbol 136x126.
const RATIO = { horizontal: 360 / 58, stacked: 360 / 128, symbol: 136 / 126 } as const;
// DS brand spec F.3 minimums: the symbol is at least 48px, a lockup at least 180px wide.
const MIN_HEIGHT = {
  horizontal: Math.ceil(180 / RATIO.horizontal),
  stacked: Math.ceil(180 / RATIO.stacked),
  symbol: 48,
} as const;
// Share of each master's width taken by the symbol (LogoBoxOverlay's SYMBOL_BOX): while the cycle plays, that
// part of the static artwork is clipped away so only the moving box shows there (the wordmark stays).
const SYMBOL_SHARE = { horizontal: (136 * 0.45714) / 360, stacked: (136 * 1.0084) / 360, symbol: 1 } as const;
const TABLET = "(min-width: 768px)";
function subscribeTablet(onChange: () => void) {
  const query = typeof window.matchMedia === "function" ? window.matchMedia(TABLET) : null;
  query?.addEventListener?.("change", onChange);
  return () => query?.removeEventListener?.("change", onChange);
}
const isTablet = () => (typeof window.matchMedia === "function" ? window.matchMedia(TABLET).matches : false);
const ART = {
  horizontal: { light: lockupLight, dark: lockupDark },
  stacked: { light: stackedLight, dark: stackedDark },
  symbol: { light: symbolLight, dark: symbolDark },
} as const;

export function SpaceWorksLogo({
  size = 0,
  variant,
  withWordmark = false,
  compactBelowTablet = false,
  className,
}: SpaceWorksLogoProps) {
  const { theme } = useTheme();
  const ground = theme === "dark" ? "dark" : "light";
  const chosen: SpaceWorksLogoVariant = variant ?? (withWordmark ? "horizontal" : "symbol");
  const artFor = (kind: SpaceWorksLogoVariant) => {
    const height = Math.max(size, MIN_HEIGHT[kind]);
    return { src: ART[kind][ground], height, width: Math.round(height * RATIO[kind]) };
  };
  const lockup = artFor(chosen);
  const compact = compactBelowTablet && chosen !== "symbol";
  const tablet = useSyncExternalStore(subscribeTablet, isTablet, () => false);
  const art = compact ? artFor("symbol") : lockup;
  // The artwork actually painted (the <picture> swaps to the lockup from 768px), so the overlay covers its symbol.
  const shown: SpaceWorksLogoVariant = compact && !tablet ? "symbol" : chosen;
  const painted = shown === chosen ? lockup : art;
  const image = <img alt="Space Works" className="block h-auto max-w-full" height={art.height} src={art.src} width={art.width} />;
  return (
    <span
      data-logo=""
      className={cn("sw-logo relative inline-flex max-w-full shrink-0", className)}
      style={{ "--sw-logo-sym": `${SYMBOL_SHARE[shown] * 100}%` } as CSSProperties}
    >
      {compact ? (
        <picture className="contents">
          <source media={TABLET} srcSet={lockup.src} height={lockup.height} width={lockup.width} />
          {image}
        </picture>
      ) : image}
      <LogoBoxOverlay key={shown} shape={shown} width={painted.width} height={painted.height} offset={0} surface={ground} oneColour={false} />
    </span>
  );
}

export function SpaceWorksHomeLink({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <Link
      aria-label="Open makerspace listing"
      className={[
        "inline-flex min-w-0 max-w-full text-left transition pointer-coarse:min-h-11 pointer-coarse:items-center hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
        className,
      ].filter(Boolean).join(" ")}
      to="/"
    >
      {children}
    </Link>
  );
}

export function SpaceWorksBadge({ className }: { className?: string }) {
  return (
    <SpaceWorksHomeLink
      className={[
        "text-muted",
        className,
      ].filter(Boolean).join(" ")}
    >
      <SpaceWorksLogo withWordmark />
    </SpaceWorksHomeLink>
  );
}
