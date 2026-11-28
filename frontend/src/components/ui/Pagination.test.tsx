import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Pagination } from "./Pagination";

describe("Pagination (DS pagination)", () => {
  it("is a navigation landmark with the range, Previous / Page x of y / Next", () => {
    render(<Pagination page={2} totalPages={11} count={248} pageSize={24} onChange={() => undefined} />);

    const nav = screen.getByRole("navigation", { name: "Pagination" });
    expect(nav).toHaveTextContent("25–48 of 248");
    expect(nav).toHaveTextContent("Page 2 of 11");
    expect(screen.getByText("Page 2 of 11")).toHaveAttribute("aria-live", "polite");
  });

  it("renders nothing when everything fits on one page", () => {
    const { container } = render(<Pagination page={1} totalPages={1} onChange={() => undefined} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("keeps an unavailable button focusable but does not request a page", () => {
    const onChange = vi.fn();
    const { rerender } = render(<Pagination page={10} totalPages={11} onChange={onChange} />);

    const next = screen.getByRole("button", { name: "Next" });
    next.focus();
    fireEvent.click(next);
    expect(onChange).toHaveBeenLastCalledWith(11);

    // At the last page Next is unavailable, yet focus stays on it instead of dropping to the body.
    rerender(<Pagination page={11} totalPages={11} onChange={onChange} />);
    expect(next).toHaveAttribute("aria-disabled", "true");
    expect(next).not.toBeDisabled();
    expect(next).toHaveFocus();
    fireEvent.click(next);
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("makes both buttons unavailable while the next page loads", () => {
    const onChange = vi.fn();
    render(<Pagination page={2} totalPages={3} disabled onChange={onChange} />);

    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Previous" })).toHaveClass("aria-disabled:bg-surface", "aria-disabled:text-muted");
  });
});
