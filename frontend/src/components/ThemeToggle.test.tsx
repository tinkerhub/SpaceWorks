import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ThemeToggle } from "./ThemeToggle";

// Typed loosely: the lib.dom ViewTransition type is wider than the stub the controller needs.
const doc = document as unknown as { startViewTransition?: unknown };
const root = document.documentElement;

afterEach(() => {
  root.classList.remove("dark", "sw-theme-reveal", "sw-theme-reveal-soft");
  delete doc.startViewTransition;
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("ThemeToggle (DS theme reveal)", () => {
  it("toggles and persists the theme immediately where View Transitions are missing", () => {
    render(<ThemeToggle variant="icon" />);
    fireEvent.click(screen.getByRole("button", { name: "Switch to dark mode" }));
    expect(root).toHaveClass("dark");
    expect(window.localStorage.getItem("makerspace.theme")).toBe("dark");
    fireEvent.click(screen.getByRole("button", { name: "Switch to light mode" }));
    expect(root).not.toHaveClass("dark");
    expect(window.localStorage.getItem("makerspace.theme")).toBe("light");
  });

  it("paints the new theme inside a View Transition that grows from the toggle", () => {
    const start = vi.fn((update: () => void) => {
      update();
      // jsdom has no Element.animate, so the reveal itself fails and the controller cleans up: decoration only.
      return { ready: Promise.resolve(), finished: Promise.resolve(), skipTransition: () => undefined };
    });
    doc.startViewTransition = start;
    render(<ThemeToggle />);
    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    expect(start).toHaveBeenCalledTimes(1);
    expect(root).toHaveClass("dark", "sw-theme-reveal");
    expect(window.localStorage.getItem("makerspace.theme")).toBe("dark");
  });

  it("switches instantly, without a transition, under reduced motion", () => {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("prefers-reduced-motion"), media: query,
      addEventListener: () => undefined, removeEventListener: () => undefined,
    }));
    const start = vi.fn();
    doc.startViewTransition = start;
    render(<ThemeToggle />);
    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    expect(start).not.toHaveBeenCalled();
    expect(root).toHaveClass("dark");
  });
});
