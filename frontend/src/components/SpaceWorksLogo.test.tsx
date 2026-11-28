import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SpaceWorksHomeLink, SpaceWorksLogo } from "./SpaceWorksLogo";
// Small SVGs are inlined as data URIs by Vite, so compare with the imported asset, not a filename.
import symbolLight from "../../vendor/spaceworks-design-system/logo/symbol.svg";

afterEach(() => {
  document.documentElement.classList.remove("dark");
  vi.unstubAllGlobals();
});

function pointerEnter(target: Element, pointerType: string) {
  const event = new Event("pointerenter");
  Object.defineProperty(event, "pointerType", { value: pointerType });
  act(() => { target.dispatchEvent(event); });
}

function renderHomeLogo() {
  return render(<MemoryRouter><SpaceWorksHomeLink><SpaceWorksLogo withWordmark /></SpaceWorksHomeLink></MemoryRouter>);
}

const logo = () => screen.getByRole("img", { name: "Space Works" });

describe("SpaceWorksLogo", () => {
  it("defaults to the 48px symbol", () => {
    render(<SpaceWorksLogo />);
    expect(logo()).toHaveAttribute("src", symbolLight);
    expect(logo()).toHaveAttribute("height", "48");
  });

  it("clamps a requested size to the DS minimum", () => {
    render(<SpaceWorksLogo size={24} />);
    expect(logo()).toHaveAttribute("height", "48");
  });

  it("renders the stacked lockup at least 180px wide for the sidebar", () => {
    render(<SpaceWorksLogo variant="stacked" />);
    expect(logo().getAttribute("src")).toMatch(/lockup-stacked\.svg/);
    expect(Number(logo().getAttribute("width"))).toBeGreaterThanOrEqual(180);
  });

  it("keeps withWordmark as the horizontal lockup", () => {
    render(<SpaceWorksLogo withWordmark />);
    expect(logo().getAttribute("src")).toMatch(/lockup-horizontal\.svg/);
    expect(Number(logo().getAttribute("width"))).toBeGreaterThanOrEqual(180);
  });

  it("uses the reversed artwork on the dark theme", () => {
    document.documentElement.classList.add("dark");
    render(<SpaceWorksLogo variant="stacked" />);
    expect(logo().getAttribute("src")).toMatch(/lockup-stacked-reversed\.svg/);
  });

  it("shows the symbol below 768px and the lockup from 768px when compact", () => {
    const { container } = render(<SpaceWorksLogo size={48} withWordmark compactBelowTablet />);
    expect(logo()).toHaveAttribute("src", symbolLight);
    const source = container.querySelector("picture source");
    expect(source).toHaveAttribute("media", "(min-width: 768px)");
    expect(source?.getAttribute("srcset")).toMatch(/lockup-horizontal\.svg/);
  });

  it("plays the DS box-open fold-and-open over the symbol on mouse hover of its link", () => {
    const { container } = renderHomeLogo();
    const mark = container.querySelector("[data-logo]") as HTMLElement;
    expect(mark.style.getPropertyValue("--sw-logo-sym")).toMatch(/^17\.\d+%$/);
    expect(container.querySelector(".sw-box")).toBeNull();
    pointerEnter(screen.getByRole("link"), "mouse");
    expect(container.querySelector(".sw-logo-box > .sw-box.hov")).not.toBeNull();
    expect(mark).toHaveAttribute("data-logo-playing");
    // The mark keeps its size and accessible name while the overlay (decorative) plays.
    expect(container.querySelector(".sw-logo-box")).toHaveAttribute("aria-hidden", "true");
    expect(Number(logo().getAttribute("width"))).toBeGreaterThanOrEqual(180);
  });

  it("never starts the logo animation on touch or under reduced motion", () => {
    const { container, unmount } = renderHomeLogo();
    pointerEnter(screen.getByRole("link"), "touch");
    expect(container.querySelector(".sw-box")).toBeNull();
    unmount();
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("prefers-reduced-motion"), media: query,
      addEventListener: () => undefined, removeEventListener: () => undefined,
    }));
    const reduced = renderHomeLogo();
    pointerEnter(screen.getByRole("link"), "mouse");
    expect(reduced.container.querySelector(".sw-box")).toBeNull();
  });
});
