import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { useTheme } from "./ThemeToggle";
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
  const art = compact ? artFor("symbol") : lockup;
  const image = (
    <img
      alt="Space Works"
      className={["h-auto max-w-full shrink-0", className].filter(Boolean).join(" ")}
      height={art.height}
      src={art.src}
      width={art.width}
    />
  );
  if (!compact) return image;
  return (
    <picture className="contents">
      <source media="(min-width: 768px)" srcSet={lockup.src} height={lockup.height} width={lockup.width} />
      {image}
    </picture>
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
