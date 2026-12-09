import {
  createContext, useContext, useLayoutEffect, useRef, useState, useSyncExternalStore,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

import {
  consumePendingRestore, focusFirstDialogElement, getSnapshot, isTopmost,
  popDialog, pushDialog, subscribe, trapDialogFocus,
} from "./dialogFocus";

const DialogAncestors = createContext<readonly symbol[]>([]);

export function useDialogLayer<Panel extends HTMLElement>(open: boolean, onClose: () => void) {
  const ancestors = useContext(DialogAncestors);
  const [token] = useState(() => Symbol("dialog"));
  const layerRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<Panel>(null);
  const top = useSyncExternalStore(subscribe, getSnapshot, () => null);
  const active = open && top === token;
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const ancestorsRef = useRef(ancestors);
  ancestorsRef.current = ancestors;

  useLayoutEffect(() => {
    if (!open) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    pushDialog({
      token,
      previousFocus,
      getLayer: () => layerRef.current,
      ancestors: ancestorsRef.current,
    });

    function handleKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented || !isTopmost(token)) return;
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current();
      } else if (panelRef.current) {
        trapDialogFocus(event, panelRef.current);
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      popDialog(token);
    };
  }, [open, token]);

  useLayoutEffect(() => {
    const panel = panelRef.current;
    if (!active || !isTopmost(token) || !panel) return;
    // The previously covered layer has lost inert by this commit.
    consumePendingRestore(panel);
    if (!panel.contains(document.activeElement)) focusFirstDialogElement(panel);
  }, [active, token]);

  function portal(children: ReactNode) {
    return createPortal(
      <DialogAncestors.Provider value={[...ancestors, token]}>
        {children}
      </DialogAncestors.Provider>,
      document.body,
    );
  }

  return { active, layerRef, panelRef, portal };
}
