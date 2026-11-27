import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { formatMoney, invalidatePaymentViews, withCurrency } from "./paymentsApi";
import { invalidateRequestQueues } from "./panels/QueuesInvalidation";
import { invalidateInventoryViews, invalidateMachineServiceViews, invalidatePrintingViews, invalidatePublicInventory } from "./queryInvalidation";

function invalidatedKeys(run: (client: QueryClient) => void) {
  const client = new QueryClient();
  const spy = vi.spyOn(client, "invalidateQueries");
  run(client);
  return spy.mock.calls.map(([filters]) => filters?.queryKey);
}

describe("stale-view invalidation", () => {
  it("refreshes every screen that shows a payment", () => {
    const keys = invalidatedKeys((client) => invalidatePaymentViews(client, 4));
    expect(keys).toEqual(expect.arrayContaining([
      ["payments", 4],
      ["dashboard", 4],
      ["machine-service-handover", 4],
      ["machine-service-requests", 4],
      ["members", 4],
      ["events", 4],
      ["bookings", 4],
    ]));
  });

  it("refreshes containers, accountability and the public catalogue after a return", () => {
    const keys = invalidatedKeys((client) => invalidateRequestQueues(client, 4, { inventory: true, needsFix: true, ledger: true }, "lab"));
    expect(keys).toEqual(expect.arrayContaining([
      ["containers", 4],
      ["accountability", 4],
      ["public-categories", "lab"],
    ]));
  });

  it("refreshes machine views, not the retired printing keys, after a move to printing", () => {
    const keys = invalidatedKeys((client) => invalidatePrintingViews(client, 4));
    expect(keys).toEqual(expect.arrayContaining([["machines"], ["machine-service-pools", 4], ["printer-machines", 4]]));
    expect(keys).not.toContainEqual(["print-spools", 4]);
    expect(keys).not.toContainEqual(["print-printers", 4]);
  });
});

describe("stock-change invalidation", () => {
  // Every screen that shows a stock number. Adding a screen means adding its key to
  // inventoryViewKeys, and here; dropping one fails this test.
  const STOCK_VIEWS = [
    ["inventory", 4], ["inventory-all", 4], ["inventory-assets"], ["needs-fix-shelf", 4], ["dashboard", 4],
    ["containers", 4], ["containers-all", 4], ["container-contents"], ["container-history"],
    ["machine-consumables"], ["machine-consumable-candidates"], ["lending-history"],
    ["operations-report"], ["ledger", 4], ["ledger", "all"],
    ["public-inventory"], ["public-inventory-detail"], ["public-stats", "lab"], ["public-categories", "lab"], ["tenant-bootstrap", "lab"],
  ];

  it("refreshes every stock-derived staff and public view", () => {
    const keys = invalidatedKeys((client) => invalidateInventoryViews(client, 4, "lab"));
    expect(keys).toEqual(expect.arrayContaining(STOCK_VIEWS));
    expect(keys).toHaveLength(STOCK_VIEWS.length);
  });

  it("still refreshes the public catalogue when the caller has no slug", () => {
    const keys = invalidatedKeys((client) => invalidateInventoryViews(client, 4));
    expect(keys).toEqual(expect.arrayContaining([["public-inventory"], ["public-stats"], ["public-categories"], ["dashboard", 4]]));
  });

  it("scopes the public refresh to one catalogue when the slug is known", () => {
    const keys = invalidatedKeys((client) => invalidatePublicInventory(client, "lab"));
    expect(keys).not.toContainEqual(["public-stats"]);
    expect(keys).not.toContainEqual(["public-categories"]);
  });

  it("a request issue or return refreshes the dashboard and the fix shelf", () => {
    const keys = invalidatedKeys((client) => invalidateRequestQueues(client, 4, { inventory: true, needsFix: false, ledger: false }, "lab"));
    expect(keys).toEqual(expect.arrayContaining([["dashboard", 4], ["needs-fix-shelf", 4], ["inventory-assets"], ["public-inventory"]]));
  });

  it("a machine-service transition refreshes queues, print tiles, pools, To Buy and debited stock", () => {
    const keys = invalidatedKeys((client) => void invalidateMachineServiceViews(client, 4));
    expect(keys).toEqual(expect.arrayContaining([
      ["machine-service-requests", 4], ["machine-service-manual", 4], ["machine-service-handover", 4],
      ["dashboard", 4], ["machine-service-pools", 4], ["procurement", 4], ["machines"],
      ["machine-service-report"], ["printer-service-report"], ["inventory", 4], ["machine-consumables"],
    ]));
  });

  it("a pool change refreshes the To Buy list a low-stock flag lands on", () => {
    expect(invalidatedKeys((client) => invalidatePrintingViews(client, 4))).toContainEqual(["procurement", 4]);
  });
});

describe("currency display", () => {
  it("formats amounts with the currency symbol", () => {
    expect(formatMoney("12.5", "inr")).toBe("₹12.50");
  });

  it("labels a price with the upper-case code only when it is known", () => {
    expect(withCurrency("Booking price", "INR")).toBe("Booking price (INR)");
    expect(withCurrency("Booking price", "")).toBe("Booking price");
  });
});
