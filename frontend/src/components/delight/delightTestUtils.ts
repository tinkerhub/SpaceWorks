import { vi } from "vitest";

/**
 * Makes `prefers-reduced-motion: reduce` match for the rest of the test (src/test/setup.ts stubs matchMedia as
 * never matching). Undo with `vi.unstubAllGlobals()` in afterEach.
 */
export function preferReducedMotion() {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("prefers-reduced-motion: reduce"),
    media: query,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  }) as MediaQueryList);
}
