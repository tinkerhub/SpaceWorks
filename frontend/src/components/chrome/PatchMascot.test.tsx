import { act, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { PatchMascot } from "./PatchMascot";

afterEach(() => { document.documentElement.classList.remove("dark"); });

function art(container: HTMLElement) {
  const picture = container.querySelector('picture[data-mascot="patch"]') as HTMLElement;
  return {
    img: picture.querySelector("img") as HTMLImageElement,
    still: picture.querySelector('source[media="(prefers-reduced-motion: reduce)"]') as HTMLSourceElement,
  };
}

describe("PatchMascot (DS mascot README)", () => {
  it("is decorative art from the design-system submodule, with a still frame for reduced motion", () => {
    const { container } = render(<PatchMascot />);
    const { img, still } = art(container);
    expect(img).toHaveAttribute("alt", "");
    expect(img).toHaveAttribute("aria-hidden", "true");
    // 136px shows the 272px WebP master at 2x, never scaled past its size.
    expect(img).toHaveAttribute("width", "136");
    expect(img.getAttribute("src")).toMatch(/mascot\/compressed\/patch-animated\.webp/);
    expect(still.getAttribute("srcset")).toMatch(/mascot\/compressed\/frames\/patch-01-idle\.svg/);
  });

  it("switches to the sticker-bordered dark files in the dark theme", () => {
    document.documentElement.classList.add("dark");
    const { container } = render(<PatchMascot />);
    act(() => undefined);
    const { img, still } = art(container);
    expect(img.getAttribute("src")).toMatch(/mascot\/dark\/compressed\/patch-animated\.webp/);
    expect(still.getAttribute("srcset")).toMatch(/mascot\/dark\/compressed\/frames\/patch-01-idle\.webp/);
  });
});
