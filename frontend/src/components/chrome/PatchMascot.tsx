import { useTheme } from "../ThemeToggle";
import { cn } from "../../lib/cn";
// Patch, the Space Works mascot, straight from the design-system submodule (mascot/README.md "Which one to
// use": product UI takes the compressed animated WebP, and the dark/ files on dark grounds). Never copied,
// recoloured, mirrored or filtered here. The still idle frame stands in under reduced motion (SW-306).
import animatedLight from "../../../vendor/spaceworks-design-system/mascot/compressed/patch-animated.webp";
import stillLight from "../../../vendor/spaceworks-design-system/mascot/compressed/frames/patch-01-idle.svg";
import animatedDark from "../../../vendor/spaceworks-design-system/mascot/dark/compressed/patch-animated.webp";
import stillDark from "../../../vendor/spaceworks-design-system/mascot/dark/compressed/frames/patch-01-idle.webp";

const ART = {
  light: { animated: animatedLight, still: stillLight },
  dark: { animated: animatedDark, still: stillDark },
} as const;

/**
 * Patch on the not-found and crash pages (mascot README "Where Patch shows up", decisions SW-57/SW-306).
 * Decorative beside real copy, so it is hidden from assistive technology. 136px is the WebP's 272px
 * master at 2x; the art is never scaled past its size. Patch is the page's one bold moment.
 */
export function PatchMascot({ size = 136, className }: { size?: number; className?: string }) {
  const { theme } = useTheme();
  const art = ART[theme === "dark" ? "dark" : "light"];
  return (
    <picture className={cn("inline-block shrink-0", className)} data-mascot="patch">
      <source media="(prefers-reduced-motion: reduce)" srcSet={art.still} />
      <img src={art.animated} alt="" aria-hidden="true" width={size} height={size} decoding="async" className="block" />
    </picture>
  );
}
