import { useId, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";

type CollapsibleSectionProps = {
  title: string;
  /** Shown next to the title, e.g. a machine count. */
  count?: number;
  /** Optional icon or emoji rendered before the title. */
  icon?: ReactNode;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
};

/**
 * A titled section that expands and collapses.
 *
 * The header is a real <button> rather than a clickable div so it is reachable by
 * keyboard and announced as a control. `aria-expanded` tells assistive tech the
 * current state and `aria-controls` ties the button to the region it governs;
 * without both, a screen-reader user hears "3D Printers, button" with no
 * indication that anything opened.
 */
export function CollapsibleSection({
  title,
  count,
  icon,
  open,
  onToggle,
  children,
}: CollapsibleSectionProps) {
  const regionId = useId();
  const headingId = useId();

  return (
    <section className="overflow-hidden rounded-lg border border-line bg-canvas" aria-labelledby={headingId}>
      <h3 id={headingId} className="m-0">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls={regionId}
          // min-h-11 is the ~44px minimum touch target.
          className="flex min-h-12 w-full items-center gap-3 px-4 py-2.5 text-left font-sans hover:bg-hover focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-focus"
        >
          <ChevronRight
            aria-hidden="true"
            className="sw-chevron sw-chevron-turn size-[18px] shrink-0 text-ink-muted"
          />
          {icon ? <span aria-hidden="true">{icon}</span> : null}
          <span className="min-w-0 flex-1 text-[15px] font-semibold text-ink [overflow-wrap:anywhere]">{title}</span>
          {count !== undefined ? (
            <span className="shrink-0 rounded-full bg-fill px-2 py-0.5 text-xs font-semibold text-ink-secondary">
              <span aria-hidden="true">{count}</span>
              {/* One text node, not `{count} items`: the accessible-name algorithm
                  trims each node and joins with no separator, so a split phrase is
                  announced as "3items". The visible glyph stays the bare number and
                  is aria-hidden, so the announced name comes from this node alone --
                  which is also the only place plurals can be got right. */}
              <span className="sr-only">{`${count} ${count === 1 ? "item" : "items"}`}</span>
            </span>
          ) : null}
        </button>
      </h3>
      {/* Unmounted rather than hidden: a collapsed section's contents must not be
          reachable by Tab, and hidden-but-present rows are a classic focus trap. */}
      {/* The empty div is NOT dead weight: the toggle carries `aria-controls={regionId}`,
          and dropping the element entirely leaves that pointing at an id that does not
          exist, which is an ARIA violation. Children are still unmounted while collapsed --
          that is what keeps them off the Tab order. */}
      {/* sw-collapse / data-state: the DS collapse template (styles/motion.css) unfolds the region as it opens. */}
      {open ? (
        <div id={regionId} className="sw-collapse border-t border-line" data-state="open">
          <div className="sw-collapse-inner">{children}</div>
        </div>
      ) : <div id={regionId} hidden />}
    </section>
  );
}
