import type { QueryClient, QueryKey } from "@tanstack/react-query";

import { machineKeys } from "./machinesApi";
import { poolQueryKey } from "./panels/machine/servicePools";

/**
 * Every staff query whose numbers come from product stock buckets or unit status.
 *
 * This list is the single source of truth: any mutation that changes stock (adjust,
 * set available, convert, add/retire units, fix shelf, archive, receive, transfer,
 * stocktake apply, import, QR rebind, issue/return, consumable logging...) calls
 * `invalidateInventoryViews`, and a new screen that shows stock adds its key HERE rather
 * than at each call site. `staleViewInvalidation.test.ts` pins the list, and
 * `stockMutationGuard.test.ts` fails a file that hits a stock endpoint without it.
 * Keys keyed by product/container/machine id are invalidated by prefix; only mounted
 * queries refetch, the rest are just marked stale.
 */
export function inventoryViewKeys(makerspaceId: number): QueryKey[] {
  return [
    ["inventory", makerspaceId], // the list and the edit modal's live product
    ["inventory-all", makerspaceId], // product pickers (direct loans, stocktake, scanner)
    ["inventory-assets"], // unit lists, keyed by product id
    ["needs-fix-shelf", makerspaceId],
    ["dashboard", makerspaceId], // "Out of stock" and the other stock tiles
    ["containers", makerspaceId],
    ["containers-all", makerspaceId],
    ["container-contents"], // per-container stock, keyed by container id
    ["container-history"],
    ["machine-consumables"], // count consumables show their product's available units
    ["machine-consumable-candidates"],
    ["lending-history"],
    ["operations-report"],
    ["ledger", makerspaceId],
    ["ledger", "all"],
  ];
}

export function invalidateInventoryViews(queryClient: QueryClient, makerspaceId: number, slug?: string) {
  for (const queryKey of inventoryViewKeys(makerspaceId)) queryClient.invalidateQueries({ queryKey });
  // The public catalogue shows the same counts. Without a slug every mounted public
  // catalogue refetches, which is still correct, just less targeted.
  invalidatePublicInventory(queryClient, slug);
}

export function invalidatePublicInventory(queryClient: QueryClient, slug?: string) {
  queryClient.invalidateQueries({ queryKey: ["public-inventory"] });
  queryClient.invalidateQueries({ queryKey: ["public-inventory-detail"] });
  queryClient.invalidateQueries({ queryKey: slug ? ["public-stats", slug] : ["public-stats"] });
  queryClient.invalidateQueries({ queryKey: slug ? ["public-categories", slug] : ["public-categories"] });
  if (slug) queryClient.invalidateQueries({ queryKey: ["tenant-bootstrap", slug] });
}

export function invalidatePrintingViews(queryClient: QueryClient, makerspaceId: number | "all") {
  if (makerspaceId !== "all") {
    // Printing now lives on machines: a spool joins a consumable pool on a printer.
    queryClient.invalidateQueries({ queryKey: poolQueryKey(makerspaceId) });
    queryClient.invalidateQueries({ queryKey: ["printer-machines", makerspaceId] });
    // A pool drawn below its threshold queues a restock on the To Buy list.
    queryClient.invalidateQueries({ queryKey: ["procurement", makerspaceId] });
  }
  queryClient.invalidateQueries({ queryKey: machineKeys.all });
  // Report prefixes, so the all-makerspaces aggregate refreshes as well.
  queryClient.invalidateQueries({ queryKey: ["printer-service-report"] });
  queryClient.invalidateQueries({ queryKey: ["machine-service-report"] });
  queryClient.invalidateQueries({ queryKey: ["operations-report"] });
}

export function invalidateAuditViews(queryClient: QueryClient, makerspaceId: number) {
  return queryClient.invalidateQueries({
    queryKey: ["audit"],
    predicate: ({ queryKey }) => {
      const scope = new URLSearchParams(String(queryKey[1] ?? "")).get("makerspace");
      return scope === null || scope === String(makerspaceId);
    },
  });
}

/**
 * A machine-service job moved (accept/start/complete/collect, manual usage). It changes
 * the queues, the front-desk handover list, the print tiles on the dashboard, pool stock
 * (and so the To Buy list), the audit log, and product stock when a count consumable is debited.
 */
export function invalidateMachineServiceViews(queryClient: QueryClient, makerspaceId: number) {
  invalidatePrintingViews(queryClient, makerspaceId);
  invalidateInventoryViews(queryClient, makerspaceId);
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: ["machine-service-requests", makerspaceId] }),
    queryClient.invalidateQueries({ queryKey: ["machine-service-manual", makerspaceId] }),
    queryClient.invalidateQueries({ queryKey: ["machine-service-handover", makerspaceId] }),
    queryClient.invalidateQueries({ queryKey: ["dashboard", makerspaceId] }),
    invalidateAuditViews(queryClient, makerspaceId),
  ]);
}

export function invalidateContainerViews(queryClient: QueryClient, makerspaceId: number, containerId?: number) {
  queryClient.invalidateQueries({ queryKey: ["containers", makerspaceId] });
  queryClient.invalidateQueries({ queryKey: ["containers-all", makerspaceId] });
  if (containerId) {
    queryClient.invalidateQueries({ queryKey: ["container-contents", containerId] });
    queryClient.invalidateQueries({ queryKey: ["container-history", containerId] });
  }
}

export function invalidateQrViews(queryClient: QueryClient, makerspaceId: number, qrId?: number) {
  invalidateContainerViews(queryClient, makerspaceId);
  queryClient.invalidateQueries({ queryKey: ["qr-batches", makerspaceId] });
  if (qrId) queryClient.invalidateQueries({ queryKey: ["qr-image", qrId] });
}
