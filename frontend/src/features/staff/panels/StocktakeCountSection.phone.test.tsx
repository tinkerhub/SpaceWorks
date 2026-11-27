import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CountSection } from "./StocktakeCountSection";
import type { Makerspace } from "./shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

const makerspace = { id: 7, name: "Lab", public_code: "lab", slug: "lab" } as Makerspace;
const lines = [
  { id: 1, product: 11, asset: null, expected_quantity: 5, counted_quantity: 3, variance_quantity: -2, condition: "damaged", container: 4, notes: "Two missing from bin" },
];

function stubPhone(matches: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches, media: query, onchange: null,
    addEventListener: () => undefined, removeEventListener: () => undefined,
    addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
  }));
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/admin/stocktakes/9") return { id: 9, status: "counting", lines };
    if (path === "/admin/makerspace/7/inventory?page_size=1000") return { results: [{ id: 11, name: "Hex key set", tracking_mode: "quantity" }] };
    if (path === "/admin/makerspace/7/containers?page_size=1000") return { results: [{ id: 4, label: "Bin 4" }] };
    return { results: [] };
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderCount() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}>
      <CountSection makerspace={makerspace} stocktakeId={9} />
    </QueryClientProvider>,
  );
}

describe("CountSection recorded counts", () => {
  it("lists each recorded line as a card on phones, with every column kept", async () => {
    stubPhone(true);
    renderCount();

    const list = await screen.findByRole("list", { name: "Recorded counts" });
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    const card = within(list).getAllByRole("listitem")[0];
    expect(await within(card).findByText("Hex key set")).toBeInTheDocument();
    expect(await within(card).findByText("Bin 4")).toBeInTheDocument();
    expect(within(card).getByText("5")).toBeInTheDocument();
    expect(within(card).getByText("3")).toBeInTheDocument();
    expect(within(card).getByText("-2")).toBeInTheDocument();
    expect(within(card).getByText("Damaged")).toBeInTheDocument();
    expect(within(card).getByText("Two missing from bin")).toBeInTheDocument();
    // The count form stays above the list, unchanged.
    expect(screen.getByRole("button", { name: "Record count" })).toBeInTheDocument();
  });

  it("keeps the table on wider screens", async () => {
    stubPhone(false);
    renderCount();

    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Recorded counts" })).not.toBeInTheDocument();
  });
});
