import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { DirectLoans } from "./DirectLoans";
import type { Makerspace } from "./panels/shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

const product = (id: number, name: string, tracking_mode: string) => ({
  id, name, storage_location: "", available_quantity: 3, tracking_mode, is_public: true,
  public_self_checkout_enabled: false, is_archived: false,
});

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string) => {
    if (path.includes("/inventory")) return { results: [product(1, "Solder Wire", "quantity"), product(2, "Oscilloscope", "individual")] };
    if (path.includes("/direct-loans")) return { count: 0, next: null, previous: null, results: [] };
    return { results: [] };
  });
});

function renderPanel() {
  const makerspace = { id: 7, name: "Lab", public_code: "lab", slug: "lab", enabled_modules: ["public_inventory", "request_workflow", "staff_admin", "scanner", "evidence_uploads", "qr_management", "guest_handover"] } as Makerspace;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DirectLoans makerspace={makerspace} />
    </QueryClientProvider>,
  );
}

async function pick(name: string) {
  const trigger = await screen.findByRole("combobox", { name: "Product" });
  await waitFor(() => expect(trigger).toBeEnabled());
  fireEvent.click(trigger);
  fireEvent.click(await screen.findByRole("option", { name: new RegExp(`^${name}`) }));
}

it("says an individually tracked line will not be issued and how to add the unit instead", async () => {
  renderPanel();
  await pick("Oscilloscope");

  expect(await screen.findByText(/Oscilloscope is tracked per unit and won't be issued from the item list/)).toBeVisible();
  expect(screen.getByText(/scan the unit's QR to add an individually tracked item/)).toBeVisible();
});

it("shows no hint for a counted line", async () => {
  renderPanel();
  await pick("Solder Wire");

  expect(screen.queryByText(/won't be issued from the item list/)).toBeNull();
});
