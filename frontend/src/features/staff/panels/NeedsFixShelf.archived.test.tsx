import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { quantityItem, renderShelf } from "../../../test/needsFixShelfHarness";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

describe("NeedsFixShelf archived items", () => {
  it("keeps an archived item on the shelf, marked, with repair and scrap still available", async () => {
    renderShelf({ items: [{ ...quantityItem, is_archived: true }, { ...quantityItem, id: 85, name: "Vises", is_archived: false }] });

    const archivedRow = (await screen.findByText("Clamps")).closest("tr") as HTMLElement;
    expect(within(archivedRow).getByText("Archived")).toBeInTheDocument();
    expect(within(archivedRow).getByRole("button", { name: "Move back to inventory" })).toBeEnabled();
    expect(within(archivedRow).getByRole("button", { name: "Scrap…" })).toBeEnabled();
    const activeRow = screen.getByText("Vises").closest("tr") as HTMLElement;
    expect(within(activeRow).queryByText("Archived")).toBeNull();
  });
});
