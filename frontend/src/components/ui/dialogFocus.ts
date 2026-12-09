export const focusableSelector = [
  "a[href]",
  "button:not([disabled])",
  "textarea:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
].join(",");

// On a touch or phone-width screen, focusing the first field pops the on-screen keyboard over
// half the dialog before it has been read. There the dialog container takes focus instead (it is
// labelled by the title, so screen readers still announce it) and the user taps the field they want.
const containerFocusQuery = "(pointer: coarse), (max-width: 639.98px)";

function prefersContainerFocus() {
  return typeof window.matchMedia === "function" && window.matchMedia(containerFocusQuery).matches;
}

export function focusFirstDialogElement(panel: HTMLElement) {
  const target = prefersContainerFocus() ? panel : tabbableElements(panel)[0] ?? panel;
  target.focus();
}

function isVisible(item: HTMLElement, panel: HTMLElement) {
  if (item.checkVisibility) return item.checkVisibility({ visibilityProperty: true });
  const visibility = getComputedStyle(item).visibility;
  if (visibility === "hidden" || visibility === "collapse") return false;
  for (let node: HTMLElement | null = item; node && node !== panel; node = node.parentElement) {
    if (getComputedStyle(node).display === "none") return false;
  }
  return true;
}

function tabbableElements(panel: HTMLElement) {
  return Array.from(panel.querySelectorAll<HTMLElement>(focusableSelector)).filter((item) =>
    item.tabIndex >= 0
    && !item.matches(":disabled, input[type=hidden]")
    && !item.closest("[hidden], [inert]")
    && isVisible(item, panel)
  );
}

export function trapDialogFocus(event: KeyboardEvent, panel: HTMLElement) {
  if (event.key !== "Tab") return;
  const items = tabbableElements(panel);
  if (!items.length) {
    event.preventDefault();
    panel.focus();
    return;
  }
  const first = items[0];
  const last = items[items.length - 1];
  const outside = !items.some((item) => item === document.activeElement);
  if (event.shiftKey && (outside || document.activeElement === first)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && (outside || document.activeElement === last)) {
    event.preventDefault();
    first.focus();
  }
}

export type DialogEntry = {
  token: symbol;
  previousFocus: HTMLElement | null;
  getLayer: () => HTMLElement | null;
  ancestors?: readonly symbol[];
};

let stack: DialogEntry[] = [];
const listeners = new Set<() => void>();
let topToken: symbol | null = null;
let pendingRestore: { previousFocus: HTMLElement | null } | null = null;

function recomputeTop() {
  let topEntry: DialogEntry | null = null;
  let topLayer: HTMLElement | null = null;
  let topZIndex = Number.NEGATIVE_INFINITY;

  for (const entry of stack) {
    const layer = entry.getLayer();
    if (!layer?.isConnected) continue;

    const parsedZIndex = Number.parseFloat(getComputedStyle(layer).zIndex);
    const zIndex = Number.isNaN(parsedZIndex) ? 0 : parsedZIndex;
    const followsCurrent =
      topLayer !== null &&
      Boolean(topLayer.compareDocumentPosition(layer) & Node.DOCUMENT_POSITION_FOLLOWING);

    if (topEntry === null || zIndex > topZIndex || (zIndex === topZIndex && followsCurrent)) {
      topEntry = entry;
      topLayer = layer;
      topZIndex = zIndex;
    }
  }

  topToken = topEntry?.token ?? null;
}

function notifyListeners() {
  listeners.forEach((listener) => listener());
}

function restoreFocus(previousFocus: HTMLElement | null) {
  if (previousFocus?.isConnected) {
    previousFocus.focus();
  } else {
    document.body.focus();
  }
}

export function subscribe(callback: () => void) {
  listeners.add(callback);
  return () => listeners.delete(callback);
}

export function getSnapshot() {
  return topToken;
}

export function pushDialog({ token = Symbol("dialog"), ...entry }: Omit<DialogEntry, "token"> & { token?: symbol }) {
  const layer = entry.getLayer();
  if (layer && entry.ancestors) {
    // React mounts child effects first. Put a newly opened parent beneath any
    // already-mounted descendants, and raise a reopened layer above its peers.
    const descendant = Array.from(document.body.children).find((node) =>
      stack.some((candidate) => candidate.ancestors?.includes(token) && candidate.getLayer() === node),
    );
    const alreadyPlaced = descendant
      ? layer.nextElementSibling === descendant
      : document.body.lastElementChild === layer;
    if (!alreadyPlaced) document.body.insertBefore(layer, descendant ?? null);
  }
  stack.push({ ...entry, token });
  recomputeTop();
  notifyListeners();
  return token;
}

export function popDialog(token: symbol) {
  const index = stack.findIndex((entry) => entry.token === token);
  if (index === -1) return;

  const wasTopmost = topToken === token;
  const [entry] = stack.splice(index, 1);
  recomputeTop();

  if (wasTopmost) {
    if (topToken === null) {
      pendingRestore = null;
      restoreFocus(entry.previousFocus);
    } else {
      pendingRestore = { previousFocus: entry.previousFocus };
    }
  }

  notifyListeners();
}

export function isTopmost(token: symbol) {
  return topToken === token;
}

export function consumePendingRestore(panel: HTMLElement | null) {
  const pending = pendingRestore;
  if (!pending) return;
  pendingRestore = null;

  const previousFocus = pending.previousFocus;
  if (panel && previousFocus?.isConnected && panel.contains(previousFocus)) {
    previousFocus.focus();
    return;
  }
  if (panel) focusFirstDialogElement(panel);
}
