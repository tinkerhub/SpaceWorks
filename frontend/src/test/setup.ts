import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(cleanup);
// Lazy console panels can take longer to import while other integration suites run.
configure({ asyncUtilTimeout: 5000 });

// jsdom reflects inert without enforcing native hit testing. Mirror it for user-event's pointer checks.
const inertStyle = document.createElement("style");
inertStyle.textContent = "[inert], [inert] * { pointer-events: none !important; }";
document.head.append(inertStyle);

// jsdom lacks the pointer-capture, scrollIntoView and ResizeObserver APIs that the Radix
// primitives (Select, Menu, Tabs overflow hints) call. No-op stand-ins are enough: the
// tests assert behaviour and ARIA, not layout.
if (!Element.prototype.hasPointerCapture) {
  Element.prototype.hasPointerCapture = () => false;
  Element.prototype.setPointerCapture = () => undefined;
  Element.prototype.releasePointerCapture = () => undefined;
}
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => undefined;
}
// jsdom has no matchMedia. The DS motion modules consumed from the submodule (theme-reveal.js registers a
// reduced-motion listener at import; usePresence subscribes to the same query) call it unguarded. A query that
// never matches is what the app's own guarded readers already assume when matchMedia is missing. Tests that need
// a specific viewport still stub their own.
if (typeof window.matchMedia !== "function") {
  window.matchMedia = (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  }) as MediaQueryList;
}
if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
