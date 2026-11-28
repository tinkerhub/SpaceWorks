import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { SearchInput } from "./inputs";

function ControlledSearch() {
  const [value, setValue] = useState("");
  return <SearchInput aria-label="Search tools" value={value} onChange={(event) => setValue(event.target.value)} onClear={() => setValue("")} />;
}

describe("SearchInput (DS search field motion)", () => {
  it("uses the DS search structure: field wrapper, decorative magnifier, motion input class", () => {
    const { container } = render(<SearchInput aria-label="Search tools" />);
    const input = screen.getByRole("searchbox", { name: "Search tools" });
    expect(input).toHaveClass("sw-search-input");
    expect(input.closest(".sw-search")).not.toBeNull();
    const icon = container.querySelector(".sw-search-icon");
    expect(icon).toHaveAttribute("aria-hidden", "true");
    expect(icon?.querySelector(".sw-search-glyph")).not.toBeNull();
  });

  it("still types, clears and keeps a keyboard-reachable clear button", () => {
    render(<ControlledSearch />);
    const input = screen.getByRole("searchbox", { name: "Search tools" });
    fireEvent.change(input, { target: { value: "drill" } });
    expect(input).toHaveValue("drill");
    const clear = screen.getByRole("button", { name: "Clear search" });
    expect(clear.tagName).toBe("BUTTON");
    fireEvent.click(clear);
    expect(input).toHaveValue("");
    expect(screen.queryByRole("button", { name: "Clear search" })).toBeNull();
  });
});
