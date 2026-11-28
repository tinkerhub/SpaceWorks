import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Loader, Spinner } from "../ui/Spinner";
import { BoxSpinner, LogoLoader } from "./BoxLoader";

const boxCss = () => document.getElementById("sw-box-css")?.textContent ?? "";

describe("LogoLoader (DS box-open loader)", () => {
  it("announces its label as a polite status and hides the artwork from assistive tech", () => {
    const { container } = render(<LogoLoader label="Loading members" />);
    const status = screen.getByRole("status", { name: "Loading members" });
    expect(status).toHaveTextContent("Loading members");
    const box = container.querySelector(".sw-box");
    expect(box).toHaveClass("loop");
    expect(box).toHaveAttribute("aria-hidden", "true");
    // The DS artwork: the light, reversed and coloured families, each aria-hidden and never focusable.
    expect(box?.querySelectorAll("svg")).toHaveLength(3);
    box?.querySelectorAll("svg").forEach((svg) => expect(svg).toHaveAttribute("focusable", "false"));
    expect(container.querySelector("[tabindex]")).toBeNull();
  });

  it("keeps the 136:126 proportions at the requested height", () => {
    const { container } = render(<LogoLoader size={72} />);
    const box = container.querySelector<HTMLElement>(".sw-box");
    expect(box?.style.height).toBe("72px");
    expect(parseFloat(box?.style.width ?? "0")).toBeCloseTo((72 * 136) / 126, 3);
  });

  it("prints the label under the box only when asked", () => {
    const { rerender } = render(<LogoLoader label="Restoring session…" />);
    expect(screen.getByText("Restoring session…")).toHaveClass("sr-only");
    rerender(<LogoLoader label="Restoring session…" showLabel />);
    expect(screen.getByText("Restoring session…")).not.toHaveClass("sr-only");
  });

  it("injects the generated animation CSS once, with the DS reduced-motion still state", () => {
    render(<><LogoLoader /><LogoLoader /></>);
    expect(document.querySelectorAll("#sw-box-css")).toHaveLength(1);
    const css = boxCss();
    expect(css).toContain(".sw-box.loop");
    // Reduced motion: every flap animation stops, so the still, open logo shows.
    expect(css).toMatch(/@media \(prefers-reduced-motion:reduce\)\{[^}]*\.sw-box \.f[^}]*animation:none!important/);
  });
});

describe("Box spinners", () => {
  it("BoxSpinner is a labelled status around the looping box", () => {
    const { container } = render(<BoxSpinner label="Searching…" size={16} />);
    expect(screen.getByRole("status", { name: "Searching…" })).toBeInTheDocument();
    expect(container.querySelector(".sw-box.loop")).toHaveAttribute("aria-hidden", "true");
  });

  it("Spinner uses the box instead of a generic ring, and stays silent when decorative", () => {
    const { container, rerender } = render(<Spinner />);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(container.querySelector(".sw-box.loop")).not.toBeNull();
    expect(container.querySelector(".animate-spin")).toBeNull();
    rerender(<Spinner decorative mono className="size-4" />);
    expect(screen.queryByRole("status")).toBeNull();
    const box = container.querySelector(".sw-box");
    expect(box).toHaveClass("mono", "size-4");
  });

  it("Loader is the page/panel box loader", () => {
    const { container } = render(<Loader label="Loading requests" />);
    expect(screen.getByRole("status", { name: "Loading requests" })).toBeInTheDocument();
    expect(container.querySelector(".sw-box-loader .sw-box.loop")).not.toBeNull();
  });
});
