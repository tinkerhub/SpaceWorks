import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EmptyState } from "./EmptyState";

describe("EmptyState (DS empty state)", () => {
  it("renders the P17 sentence as a status with no heading or artwork", () => {
    const { container } = render(
      <EmptyState message="No items match your filters. Clear filters above to see all inventory." action={<button type="button">Clear filters</button>} />,
    );

    expect(screen.getByRole("status")).toHaveTextContent("No items match your filters.");
    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
    expect(container.querySelector("[aria-hidden]")).toBeNull();
    expect(container.firstElementChild).toHaveClass("min-h-32", "border-dashed", "border-line", "rounded-lg", "p-6", "gap-3");
    expect(screen.getByRole("button", { name: "Clear filters" })).toBeInTheDocument();
  });

  it("keeps the older titled form for existing callers", () => {
    render(<EmptyState title="No records" description="Add one above." />);

    expect(screen.getByRole("heading", { name: "No records" })).toBeInTheDocument();
    expect(screen.getByText("Add one above.")).toBeInTheDocument();
  });
});
