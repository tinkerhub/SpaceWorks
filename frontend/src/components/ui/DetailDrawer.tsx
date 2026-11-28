import type { ReactNode } from "react";
import { useEffect, useId, useRef, useSyncExternalStore } from "react";
import { X } from "lucide-react";
// DS motion/overlays: keeps the layer mounted (inert) while its exit plays; immediate in tests and under reduced motion.
import { usePresence } from "../../../vendor/spaceworks-design-system/motion/toast/react/usePresence";

import { Button } from "./Button";
import {
  consumePendingRestore,
  focusFirstDialogElement,
  getSnapshot,
  popDialog,
  pushDialog,
  subscribe,
  trapDialogFocus,
} from "./dialogFocus";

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
  const layerRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const tokenRef = useRef<symbol | null>(null);
  const top = useSyncExternalStore(subscribe, getSnapshot);
  const amTop = top === tokenRef.current;
  const amTopRef = useRef(amTop);
  amTopRef.current = amTop;
  // See Modal.tsx: onClose lives in a ref so this focus effect depends only on `open`.
  // Otherwise a fresh inline onClose each render re-runs the effect and steals focus.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const token = pushDialog({
      previousFocus,
      getPanel: () => panelRef.current,
      getLayer: () => layerRef.current,
    });
    tokenRef.current = token;
    const panel = panelRef.current;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (!amTopRef.current) return;
      // A listbox or menu open inside the drawer handles (and prevents) its own Escape.
      if (event.key === "Escape" && !event.defaultPrevented) onCloseRef.current();
      if (panel) trapDialogFocus(event, panel);
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      popDialog(token);
      if (tokenRef.current === token) tokenRef.current = null;
    };
  }, [open]);

  useEffect(() => {
    if (!amTop) return;
    consumePendingRestore(panelRef.current);
    // Initial focus lives HERE, not in the push effect. A dialog that opens while another sits
    // above it renders with `inert` on its layer, and `inert` is only cleared by the re-render
    // that follows becoming topmost -- so focusing from the push effect silently fails, and
    // consumePendingRestore no-ops because nothing was popped. This effect runs post-commit,
    // once `inert` is gone. jsdom implements no `inert` at all, so no unit test can catch this.
    const panel = panelRef.current;
    if (panel && !panel.contains(document.activeElement)) focusFirstDialogElement(panel);
  }, [amTop]);

  const presence = usePresence(open);
  if (!presence.present) return null;

  return (
    <div ref={layerRef} inert={!amTop || presence.closing} className="fixed inset-0 z-50">
      <button
        type="button"
        aria-label="Close detail drawer"
        tabIndex={-1}
        data-state={presence.state}
        className="sw-fx-fade absolute inset-0 bg-overlay"
        onClick={onClose}
      />
      <aside
        aria-modal={amTop ? "true" : undefined}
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
