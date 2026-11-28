import { useSyncExternalStore, type CSSProperties } from "react";

import { cn } from "../../lib/cn";
// The Space Works box-open artwork and its generated CSS, consumed from the design-system submodule
// (motion/box-open, Design System v2.6.0). `BOX` is the logo's own paths in the light, reversed and coloured
// families; `ensureBoxCss` adds the stepped keyframes once; `boxGroundColour` finds the colour behind a mark.
import { BOX, boxGroundColour, ensureBoxCss } from "../../../vendor/spaceworks-design-system/motion/box-open/react/boxOpen/shared";

const RATIO = 136 / 126;

function subscribeTheme(onChange: () => void) {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
}
const currentTheme = () => (document.documentElement.classList.contains("dark") ? "dark" : "light");

/**
 * The bare looping box (DS `BoxArt`): decorative, never focusable, the still open logo under reduced motion.
 * Size it with `size` (artwork height in px, width follows 136:126) or with height/width classes. `mono` draws it
 * in the surrounding text colour (inside buttons and fields), outlined in the host's own background.
 */
export function BoxArt({ size, mono = false, className }: { size?: number; mono?: boolean; className?: string }) {
  ensureBoxCss();
  // Re-read the host ground when the theme changes so the mono artwork follows its host (as the DS BoxArt does).
  useSyncExternalStore(subscribeTheme, currentTheme, () => "light");
  const style: CSSProperties | undefined = size ? { width: size * RATIO, height: size } : undefined;
  return (
    <span
      ref={(node) => {
        if (!node || !mono) return;
        const ground = boxGroundColour(node);
        if (ground) node.style.setProperty("--sw-ground", ground);
      }}
      aria-hidden="true"
      className={cn("sw-box loop inline-block shrink-0 align-middle", mono && "mono", className)}
      style={style}
      dangerouslySetInnerHTML={{ __html: BOX }}
    />
  );
}

/** The inline busy state for rows, fields and status lines (DS `BoxSpinner`, 16-24 px, 20 px default). */
export function BoxSpinner({ label = "Loading", size = 20, mono = false, className }: {
  label?: string; size?: number; mono?: boolean; className?: string;
}) {
  return (
    <span role="status" aria-label={label} className={cn("sw-box-spinner inline-flex shrink-0 items-center align-middle", className)}>
      <BoxArt size={size} mono={mono} />
      <span className="sr-only">{label}</span>
    </span>
  );
}

/**
 * The loading state for a whole page or panel (DS `LogoLoader`): the box opens, holds, folds shut and repeats,
 * centred, 72 px. A polite status announcing `label`; `showLabel` also prints it under the box.
 */
export function LogoLoader({ label = "Loading", size = 72, className = "min-h-40 py-10", showLabel = false }: {
  label?: string; size?: number; className?: string; showLabel?: boolean;
}) {
  return (
    <div role="status" aria-label={label} className={cn("sw-box-loader grid w-full place-items-center gap-2", className)}>
      <BoxArt size={size} />
      <span className={showLabel ? "text-body-ui font-semibold text-ink-muted" : "sr-only"}>{label}</span>
    </div>
  );
}
