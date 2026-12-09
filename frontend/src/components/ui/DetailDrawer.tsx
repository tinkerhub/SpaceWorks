import type { ReactNode } from "react";
import { useId } from "react";
import { X } from "lucide-react";
// DS motion/overlays: keeps the layer mounted (inert) while its exit plays; immediate in tests and under reduced motion.
import { usePresence } from "../../../vendor/spaceworks-design-system/motion/toast/react/usePresence";

import { Button } from "./Button";
import { useDialogLayer } from "./dialogLayer";

type DetailDrawerProps = {
  open: boolean;
  /** The inspected object's name; long names wrap rather than being cut off. */
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** Which side it docks to: `right` (default) for detail, `left` for phone navigation context. */
  edge?: "right" | "left";
};

/**
 * DS drawer (docs/components/drawer-sheet.md): a modal dialog panel, full width on phones and capped at
 * min(48rem, 100vw), safe-area header and body, an independently scrolling body and the overlay shadow. Same
 * stack-aware entry, Tab trap, Escape (honouring defaultPrevented) and opener restore as Modal; the visible Close
 * button is always available (the scrim is a pointer-only shortcut).
 */

export function DetailDrawer({ open, title, onClose, children, edge = "right" }: DetailDrawerProps) {
  const titleId = useId();
  const { active, layerRef, panelRef, portal } = useDialogLayer<HTMLElement>(open, onClose);
  const presence = usePresence(open);
  if (!presence.present) return null;

  return portal(
    <div ref={layerRef} inert={!active || presence.closing} className="fixed inset-0 z-[100]">
      <button
        type="button"
        aria-label="Close detail drawer"
        tabIndex={-1}
        data-state={presence.state}
        className="sw-fx-fade absolute inset-0 bg-overlay"
        onClick={() => { if (active) onClose(); }}
      />
      <aside
        aria-modal={active ? "true" : undefined}
        role="dialog"
        aria-labelledby={titleId}
        ref={panelRef}
        data-state={presence.state}
        data-edge={edge}
        tabIndex={-1}
        /* `max-w-xl` (576px) was too narrow for the content this holds: the machine drawer's
           tab row and its two-column forms both overflowed, so tabs were clipped mid-word and
           an "Add" button sat half outside the panel. Widened, and capped at the viewport so
           it can never exceed the screen on a small display. */
        className={`drawer-safe-area sw-fx-drawer absolute top-0 flex h-full w-full max-w-[min(48rem,100vw)] flex-col ${edge === "left" ? "left-0 border-r" : "right-0 border-l"} border-line bg-canvas text-ink shadow-float focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus`}
      >
        <header className="flex items-center gap-3 border-b border-line px-5 py-4">
          <h2 id={titleId} className="min-w-0 text-h4 text-ink [overflow-wrap:anywhere]">
            {title}
          </h2>
          <Button variant="secondary" size="sm" className="ml-auto shrink-0" startIcon={<X />} onClick={onClose}>
            Close
          </Button>
        </header>
        {/* `min-w-0` so a wide child (a table, a long unbroken string) is constrained by the
            drawer and scrolls inside its own container, rather than stretching this flex column
            and pushing content out past the panel edge. */}
        <div className="min-w-0 flex-1 overflow-y-auto p-5">{children}</div>
      </aside>
    </div>
  );
}
