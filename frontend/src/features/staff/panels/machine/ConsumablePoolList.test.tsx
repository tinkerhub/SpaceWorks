import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PrinterPool } from "../../../../generated/api";
import { ConsumablePoolList } from "./ConsumablePoolList";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../../lib/api", () => ({ staffRequest }));

function pool(id: number, material: string, remaining: string, threshold: string | null, isPublic = true): PrinterPool {
  return {
    id,
    machine_id: null,
    machine_type_id: null,
    can_change: true,
    material,
    color: "Signal red",
    brand: "Maker",
    unit: "grams",
    initial_grams: "100",
    remaining_grams: remaining,
    low_threshold_grams: threshold,
    is_active: true,
    is_public: isPublic,
    created_at: "",
    updated_at: "",
  };
}

function renderList(pools: PrinterPool[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <ConsumablePoolList makerspaceId={1} pools={pools} canManage />
    </QueryClientProvider>,
  );
  return { ...view, client };
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockResolvedValue({});
});

describe("ConsumablePoolList", () => {
  it("shows danger, warning and success stock states with proportions and labelled colours", () => {
    renderList([
      pool(1, "Empty PLA", "0", "10"),
      pool(2, "Low PETG", "10", "10"),
      pool(3, "Healthy ABS", "75", "10"),
    ]);

    // Status pills (DS CR-STATUS-01): the word on its tone, never colour alone.
    expect(screen.getByText("Empty").parentElement).toHaveClass("border-danger-line", "text-danger");
    expect(screen.getByText("Low stock").parentElement).toHaveClass("bg-warn", "text-on-warn");
    expect(screen.getByText("In stock").parentElement).toHaveClass("bg-success", "text-on-success");
    expect(screen.getByRole("progressbar", { name: "Maker Healthy ABS Signal red remaining" })).toHaveAttribute("aria-valuenow", "75");
    expect(screen.getAllByText("Colour: Signal red")).toHaveLength(3);
    expect(screen.getByText("75", { selector: "strong" }).parentElement).toHaveTextContent("75 / 100 grams");
  });

  it("patches requester visibility and adjusts stock through an inline form", async () => {
    const { client } = renderList([pool(4, "Private PLA", "50", "10", false)]);
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const user = userEvent.setup();

    expect(screen.getByText("Hidden from requesters")).toBeVisible();
    // The accessible name leads with the visible text ("Visible to requesters") so voice control can
    // act on what the user reads -- WCAG 2.5.3 Label in Name. Asserting on it here keeps that true.
    const visibility = screen.getByRole("switch", { name: "Visible to requesters: Maker Private PLA Signal red" });
    expect(visibility).toHaveAttribute("aria-checked", "false");
    await user.click(visibility);
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/machine-service/consumable-pools/4",
      expect.objectContaining({ method: "PATCH", body: JSON.stringify({ is_public: true }) }),
    ));

    await user.click(screen.getByRole("button", { name: "Adjust stock" }));
    fireEvent.change(screen.getByLabelText("Adjustment (grams, + or −)"), { target: { value: "-12.5" } });
    await user.click(screen.getByRole("button", { name: "Save adjustment" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/machine-service/consumable-pools/4/adjustments",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ quantity_delta: "-12.5", reason: "Manual correction" }) }),
    ));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["public-service-types"] });
  });

  it("shows retired balances without offering adjustment", () => {
    renderList([{ ...pool(5, "Retired PLA", "50", "10"), is_active: false }]);
    expect(screen.getByText("Retired")).toBeVisible();
    expect(screen.getByText("50", { selector: "strong" }).parentElement).toHaveTextContent("50 / 100 grams");
    expect(screen.queryByRole("button", { name: "Adjust stock" })).not.toBeInTheDocument();
  });
});
