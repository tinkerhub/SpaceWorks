import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { TextLink } from "./Link";

describe("TextLink (DS link)", () => {
  it("routes an app path and styles it as an underlined accent-ink link", () => {
    render(
      <MemoryRouter>
        <TextLink href="/member/account">Member account</TextLink>
      </MemoryRouter>,
    );
    const link = screen.getByRole("link", { name: "Member account" });
    expect(link).toHaveAttribute("href", "/member/account");
    expect(link).toHaveClass("text-accent-ink", "underline", "focus-visible:outline-focus");
    expect(link).not.toHaveClass("min-h-11");
  });

  it("gives a standalone link the 44px target", () => {
    render(
      <MemoryRouter>
        <TextLink href="/inventory" standalone>All inventory</TextLink>
      </MemoryRouter>,
    );
    expect(screen.getByRole("link", { name: "All inventory" })).toHaveClass("min-h-11");
  });

  it("marks a new-tab link with the external arrow and says so", () => {
    render(<TextLink href="https://example.org/manual.pdf" target="_blank">Laser cutter manual</TextLink>);
    const link = screen.getByRole("link", { name: "Laser cutter manual (opens in a new tab)" });
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });
});
