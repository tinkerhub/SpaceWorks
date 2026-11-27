import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { SpaceWorksLogo } from "./SpaceWorksLogo";
// Small SVGs are inlined as data URIs by Vite, so compare with the imported asset, not a filename.
import symbolLight from "../../vendor/spaceworks-design-system/logo/symbol.svg";

afterEach(() => {
  document.documentElement.classList.remove("dark");
});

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
});
