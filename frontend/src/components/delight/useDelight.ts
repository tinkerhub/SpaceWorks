import { useMediaQuery } from "../../lib/useMediaQuery";

/*
 * The Space Works Design System's delight layer (DS motion/delight, motion/feedback, motion/page-enter). The
 * motion itself is the submodule's CSS, imported unchanged by index.css; this file only decides when a moment
 * may run. The DS components that carry that decision (StaggerGroup, SuccessCard, PassState, WorkshopLogbook)
 * import Lingui and the DS app's DelightProvider, so they cannot be imported here as they are.
 *
 * Always on: the owner decided against the per-space "interface effects" switch CR-MOTION-01 describes, so
 * nothing here reads a setting. Two DS rules still apply, and neither is a preference:
 * - `prefers-reduced-motion: reduce` turns every moment off (accessibility; the CSS floor does the same);
 * - the screens where speed and trust matter never get them (DS SW-57 and the delight README): kiosk,
 *   scanner, self-checkout and the event check-in station.
 */
const EXCLUDED_PATHS = /(^|\/)(kiosk|scanner|checkout|event-check-in)(\/|$)/;

export function delightAllowedOn(pathname: string) {
  return !EXCLUDED_PATHS.test(pathname);
}

/** True when a delight moment may play here and now (motion allowed, not a kiosk/scanner/checkout path). */
export function useDelight() {
  const reduced = useMediaQuery("(prefers-reduced-motion: reduce)");
  return !reduced && delightAllowedOn(window.location.pathname);
}

// DS feedback family (motion/feedback/react/delight.css): each plays once, 360 ms, when its element mounts.
const TOUCHES = {
  /** A result panel arrives with a small scale-in (.96 to 1). */
  result: "sw-delight-result",
  /** A pass tears in from above (8 px). */
  pass: "sw-delight-pass",
  /** A logbook opens like a cover (rotateY -8 deg to 0). */
  logbook: "sw-delight-logbook",
} as const;

/** The DS class for a delight touch, or undefined when delight may not run (pass it straight to `cn`). */
export function useDelightTouch(kind: keyof typeof TOUCHES) {
  return useDelight() ? TOUCHES[kind] : undefined;
}
