import { useEffect, useState, type AnimationEvent, type HTMLAttributes } from "react";

import { cn } from "../../lib/cn";
import { useDelight } from "./useDelight";

// DS motion/page-enter README: the class is dropped after about 600 ms, so it never replays.
const STAGGER_DONE_MS = 600;

/**
 * A list container whose first eight children fade and rise 6 px, 30 ms apart, the first time it mounts (DS
 * `StaggerGroup`, motion/page-enter `.sw-stagger`). The class is dropped when the eighth (or last) child's
 * animation ends, or after 600 ms, so refetches, pagination and filter changes never replay it. Transform and
 * opacity only: no layout shift, and the items are usable at once. Off under reduced motion and on kiosk,
 * scanner and checkout paths (see useDelight).
 */
export function StaggerGroup({ as: Tag = "div", className, onAnimationEnd, ...rest }: HTMLAttributes<HTMLElement> & { as?: "div" | "ul" }) {
  const delight = useDelight();
  const [first, setFirst] = useState(true);
  useEffect(() => {
    const timer = window.setTimeout(() => setFirst(false), STAGGER_DONE_MS);
    return () => window.clearTimeout(timer);
  }, []);
  const ended = (event: AnimationEvent<HTMLElement>) => {
    const items = event.currentTarget.children;
    if (event.target === items[Math.min(7, items.length - 1)]) setFirst(false);
    onAnimationEnd?.(event);
  };
  return <Tag {...rest} className={cn(className, first && delight && "sw-stagger")} onAnimationEnd={ended} />;
}
