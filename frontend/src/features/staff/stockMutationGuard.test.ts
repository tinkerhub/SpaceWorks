import { describe, expect, it } from "vitest";

/**
 * Guard: every file that calls an endpoint which changes stock or unit status must refresh
 * the screens that show those numbers, through one of the shared invalidation helpers.
 *
 * A new mutation that forgets this compiles and passes its own tests, and the staff see
 * stale "available" counts until the 30s staleTime runs out (the bug this was written
 * for: marking units broken or archiving "didn't change anything"). When this fails, call
 * `invalidateInventoryViews` (or a domain helper in HELPERS) from the mutation's onSuccess,
 * or -- if the file hands the refresh to its parent through a callback prop -- list it in
 * DELEGATES with the file that does the invalidating. Transport modules need nothing:
 * their stock-changing functions are found automatically and checked at each call site.
 */
const sources = import.meta.glob(["../../**/*.ts", "../../**/*.tsx", "!../../**/*.test.ts", "!../../**/*.test.tsx"], { query: "?raw", import: "default", eager: true }) as Record<string, string>;
// Glob keys are relative to this file; resolve them to paths under src/.
function fromSrc(relative: string) {
  const parts = ["features", "staff"];
  for (const part of relative.split("/")) {
    if (part === "..") parts.pop();
    else if (part !== ".") parts.push(part);
  }
  return parts.join("/");
}
const files = Object.fromEntries(
  Object.entries(sources)
    .map(([path, text]) => [fromSrc(path), text] as const)
    .filter(([path]) => !/\.test\.tsx?$|^test\/|^generated\/|TestUtils|TestFixtures|TestQueries|Harness/.test(path)),
);

const STOCK_CHANGES: [string, RegExp][] = [
  ["product create", /\/admin\/makerspace\/\$\{[^}]+\}\/inventory`/],
  ["quantity adjustment / set available", /\/adjust-quantity`/],
  ["fix shelf shelve / repair / scrap", /\/needs-fix`/],
  ["unit fix status", /\/fix-status`/],
  ["unit retire", /\/assets\/\$\{[^}]+\}\/retire`/],
  ["add units / generate unit QRs", /\/assets\/generate`/],
  ["tracking conversion", /convert-to-(?:units|quantity)/],
  ["archive / unarchive", /is_archived:\s*(?:true|false)/],
  ["stocktake apply", /\/apply-adjustments`/],
  ["stock transfer", /\/stock-transfers`,\s*\{/], // the POST, not the list read
  ["procurement receive", /\/move-to-inventory`/],
  ["bulk import", /\/inventory\/import\//],
  ["QR rebind", /\/rebind-target`/],
  ["request accept / cancel / issue / return", /\/admin\/requests\/\$\{[^}]+\}\/(?:accept|cancel|issue|return)`/],
  ["direct loan issue / return", /\/direct-loans(?:\/\$\{[^}]+\}\/return)?`/],
  ["problem report triage", /\/triage`/],
  ["machine consumable logging", /\/consumables\/\$\{[^}]+\}\/log`/],
  ["machine service usage / transitions", /typed-manual-usage`|\/machine-service\/requests\/\$\{[^}]+\}\/(?:\$\{|collect)/],
  ["public tool checkout / return", /\/tools\/(?:checkout|return)`/],
];

const HELPERS = /\b(?:invalidateInventoryViews|invalidateRequestQueues|invalidateMachineServiceViews|invalidatePublicInventory|useDirectLoanMutation)\b|queryClient\.invalidateQueries\(\)/;

// file -> the file that refreshes for it (one of the two must import the other).
const DELEGATES: Record<string, string> = {
  "features/staff/panels/InventoryEditModal.tsx": "features/staff/panels/Inventory.tsx", // refresh prop
  "features/staff/panels/InventoryAssets.tsx": "features/staff/panels/Inventory.tsx", // refreshInventory prop
  "features/staff/panels/InventoryAddUnits.tsx": "features/staff/panels/InventoryEditModal.tsx", // onAdded prop
  "features/staff/panels/InventoryTrackingMode.tsx": "features/staff/panels/InventoryEditModal.tsx", // onConverted prop
  "features/staff/panels/AccountabilityPanelProblemReport.tsx": "features/staff/panels/AccountabilityPanel.tsx", // onTriaged prop
  "features/staff/panels/Queues.tsx": "features/staff/panels/useQueueActions.ts", // runAction
};

// Transport modules (`api.ts`, `*Api.ts`) only wrap staffRequest; their exported functions
// that hit a stock route are checked at every call site instead, by name.
const isTransport = (path: string) => /(?:^|\/)(?:api|[a-zA-Z]+Api)\.ts$/.test(path);
function stockFunctions() {
  const names: string[] = [];
  for (const [path, text] of Object.entries(files)) {
    if (!isTransport(path)) continue;
    const chunks = text.split(/(?=export (?:async )?function )/);
    for (const chunk of chunks) {
      const name = chunk.match(/^export (?:async )?function (\w+)/)?.[1];
      if (name && hitsStock(chunk).length && !HELPERS.test(chunk)) names.push(name);
    }
  }
  return names;
}

const basename = (path: string) => path.split("/").pop()!.replace(/\.tsx?$/, "");
const imports = (from: string, target: string) => files[from]?.includes(`/${basename(target)}"`) ?? false;
function hitsStock(text: string) {
  return STOCK_CHANGES.filter(([, pattern]) => pattern.test(text)).map(([label]) => label);
}

describe("stock-changing mutations refresh every stock view", () => {
  it("finds the source tree", () => {
    expect(Object.keys(files)).toContain("features/staff/queryInvalidation.ts");
    expect(Object.keys(files).length).toBeGreaterThan(200);
  });

  it("every file that changes stock calls a shared invalidation helper, directly or through its delegate", () => {
    const calls = stockFunctions().map((name) => [`${name}()`, new RegExp(`\\b${name}\\(`)] as const);
    expect(calls.map(([name]) => name)).toEqual(expect.arrayContaining(["logMachineConsumption()", "publicToolCheckout()"]));
    const offenders: string[] = [];
    for (const [path, text] of Object.entries(files)) {
      if (isTransport(path)) continue;
      const hits = [...hitsStock(text), ...calls.filter(([, pattern]) => pattern.test(text)).map(([name]) => name)];
      if (!hits.length || HELPERS.test(text)) continue;
      let current = path;
      let via = DELEGATES[path];
      let ok = false;
      const seen = new Set([path]);
      while (via && !seen.has(via) && (imports(via, current) || imports(current, via))) {
        if (HELPERS.test(files[via])) { ok = true; break; }
        seen.add(via);
        current = via;
        via = DELEGATES[via];
      }
      if (!ok) offenders.push(`${path} (${hits.join(", ")})`);
    }
    expect(offenders).toEqual([]);
  });

  it("keeps the delegate list honest", () => {
    const stale = Object.keys(DELEGATES).filter((path) => !files[path] || !hitsStock(files[path]).length);
    expect(stale).toEqual([]);
  });
});
