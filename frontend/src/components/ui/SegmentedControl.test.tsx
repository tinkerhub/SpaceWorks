import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { SegmentedControl } from "./SegmentedControl";

function View() {
  const [view, setView] = useState<"list" | "cards" | "map">("list");
  return (
    <>
      <SegmentedControl
        ariaLabel="Inventory view"
        value={view}
        onValueChange={setView}
        options={[
          { value: "list", label: "List" },
          { value: "cards", label: "Cards" },
          { value: "map", label: "Map" },
        ]}
      />
      <p>Showing {view}</p>
    </>
  );
}

describe("SegmentedControl (DS segmented control)", () => {
  it("is a named radiogroup whose chosen option is checked, at the control radius", () => {
    render(<View />);

    expect(screen.getByRole("radiogroup", { name: "Inventory view" })).toHaveClass("rounded-control", "border-line", "bg-surface");
    const list = screen.getByRole("radio", { name: "List" });
    expect(list).toHaveAttribute("aria-checked", "true");
    expect(list).toHaveClass("min-h-11", "min-w-11", "rounded-control", "data-[state=on]:border-outline", "data-[state=on]:bg-panel");
  });

  it("selects the option that arrow keys move focus to", async () => {
    render(<View />);

    const list = screen.getByRole("radio", { name: "List" });
    list.focus();
    fireEvent.keyDown(list, { key: "ArrowRight" });
    // Radix moves roving focus on the next task.
    await waitFor(() => expect(screen.getByRole("radio", { name: "Cards" })).toHaveFocus());
    expect(screen.getByRole("radio", { name: "Cards" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Showing cards")).toBeInTheDocument();

    fireEvent.keyDown(screen.getByRole("radio", { name: "Cards" }), { key: "End" });
    await waitFor(() => expect(screen.getByText("Showing map")).toBeInTheDocument());
  });
});
