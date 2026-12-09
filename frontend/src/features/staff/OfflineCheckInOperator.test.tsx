import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ToastProvider } from "../../components/ui";
import { OfflineCheckInOperator } from "./OfflineCheckInOperator";
import type { OfflineRoster, QueuedCheckIn } from "./eventCheckInOfflineApi";
import { loadOfflineState, offlineCheckInWindowError, saveOfflineRoster } from "./eventCheckInOfflineStore";

vi.mock("../../components/ui/QrScanner", () => ({
  default: ({ onScan }: { onScan: (value: string) => void }) =>
    <button type="button" onClick={() => onScan("guest-code")}>Read guest code</button>,
}));

// Exercise the real store read/write and Web Crypto path with just the IndexedDB
// operations used by the offline store. The data survives component remounts.
function installIndexedDb() {
  const stores = { keys: new Map<string, unknown>(), blobs: new Map<string, unknown>() };
  function request<T>(result: T) {
    const value = { result, onsuccess: () => {}, onupgradeneeded: () => {} };
    queueMicrotask(() => value.onsuccess());
    return value;
  }
  const db = {
    name: "test-rosters",
    close: () => {},
    transaction() {
      const transaction = {
        oncomplete: () => {},
        objectStore(name: keyof typeof stores) {
          const store = stores[name];
          const complete = () => queueMicrotask(() => transaction.oncomplete());
          return {
            get: (key: string) => request(store.get(key)),
            getAll: () => request([...store.values()]),
            put(value: { scope?: string }, key = value.scope!) { store.set(key, value); complete(); },
            delete(key: string) { store.delete(key); complete(); },
          };
        },
      };
      return transaction;
    },
  };
  vi.stubGlobal("indexedDB", { open: () => request(db) });
}

const HOUR = 60 * 60 * 1000;
const SCOPE = "staff:5";

function roster(leaseToken: string, serverTime: number): OfflineRoster {
  const iso = (offset: number) => new Date(serverTime + offset).toISOString();
  return {
    lease_token: leaseToken, lease_id: leaseToken, server_time: iso(0), issued_at: iso(0),
    expires_at: iso(HOUR), scan_opens_at: iso(-HOUR), scan_closes_at: iso(30_000),
    sync_deadline: iso(HOUR),
    event: { id: 5, title: "Studio", starts_at: iso(0), ends_at: iso(30_000) },
    registrations: [{ registration_id: 1, checkin_token: "guest-code", name: "Lee", host_waiver_state: "on_file" }],
  };
}

beforeEach(installIndexedDb);
afterEach(() => vi.unstubAllGlobals());

it("keeps queued rows on their original lease through reload, offsets a slow clock, and reports mixed sync results", async () => {
  const serverNow = Date.now() + HOUR;
  const original = roster("original", serverNow);
  const updated = roster("updated", serverNow + 1_000);
  const user = userEvent.setup();
  const download = vi.fn().mockResolvedValueOnce(original).mockResolvedValueOnce(updated);
  const synchronize = vi.fn(async (_roster: OfflineRoster, operations: QueuedCheckIn[]) => ({
    recorded_at: updated.issued_at,
    results: [
      { operation_id: operations[0].operation_id, outcome: "applied" as const },
      { operation_id: operations[1].operation_id, outcome: "already_attended" as const },
    ],
  }));
  const panel = () => <ToastProvider>
    <OfflineCheckInOperator scope={SCOPE} autoDownload download={download} synchronize={synchronize} />
  </ToastProvider>;

  const { unmount } = render(panel());
  for (let index = 0; index < 2; index++) {
    await user.click(await screen.findByRole("button", { name: "Scan offline" }));
    await user.click(screen.getByRole("button", { name: "Read guest code" }));
    await user.click(screen.getByRole("button", { name: "Confirm attendance" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Confirm attendance" })).toBeNull());
  }
  await expect(saveOfflineRoster(SCOPE, updated)).rejects.toThrow("Sync queued check-ins");
  unmount();

  render(panel());
  const refresh = await screen.findByRole("button", { name: "Refresh roster" });
  expect(refresh).toBeDisabled();
  await user.click(refresh);
  expect(download).toHaveBeenCalledTimes(1);
  const pending = await loadOfflineState(SCOPE);
  expect(pending?.operations).toHaveLength(2);
  for (const operation of pending!.operations) {
    expect(Date.parse(operation.reported_occurred_at)).toBeGreaterThanOrEqual(serverNow);
    expect(Date.parse(operation.reported_occurred_at)).toBeLessThan(serverNow + 30_000);
  }
  await user.click(screen.getByRole("button", { name: "Sync now" }));
  expect(await screen.findByText("1 synced, 1 need review")).toBeVisible();
  expect(synchronize).toHaveBeenCalledExactlyOnceWith(original, pending!.operations);
  await user.click(await screen.findByRole("button", { name: "Refresh roster" }));
  await waitFor(() => expect(download).toHaveBeenCalledTimes(2));
  await waitFor(async () => expect(await loadOfflineState(SCOPE)).toMatchObject({
    roster: { lease_token: "updated" }, operations: [],
    lastSyncedAt: updated.issued_at,
    conflicts: [{ outcome: "already_attended" }],
  }));
});

it("checks both lower boundaries and both upper boundaries on the server clock", async () => {
  const now = Date.now();
  const original = roster("original", now);
  const state = await saveOfflineRoster(SCOPE, original, now);
  expect(offlineCheckInWindowError(state, now - 1)).toMatch(/not opened/);
  expect(offlineCheckInWindowError(state, now)).toBeNull();
  const opensLater = { ...state, roster: { ...original, scan_opens_at: new Date(now + 1).toISOString() } };
  expect(offlineCheckInWindowError(opensLater, now)).toMatch(/not opened/);
  expect(offlineCheckInWindowError(state, now + 30_001)).toMatch(/closed/);
  expect(offlineCheckInWindowError(state, now + HOUR + 1)).toMatch(/expired/);
});
