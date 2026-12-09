import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ToastProvider } from "../../components/ui";
import { BackupRestoreOperation } from "./BackupRestoreOperation";
import type { RestoreOperation } from "./backupApi";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({ ...await importOriginal<typeof import("../../lib/api")>(), staffRequest }));

const id = "11111111-1111-1111-1111-111111111111";
const detailPath = `/admin/platform/restores/${id}`;
const deadlineError = "The bounded decision window expired.";

function quiesced(deadline: number): RestoreOperation {
  return { id, archive: "archive", kind: "rollback_in_place", stage: "quiesced", decision: "pending",
    decision_deadline_at: new Date(deadline).toISOString(), error_detail: "", requested_at: "2026-01-01T00:00:00Z",
    restore_diff: { tables_compared: 204, tables_changed: 1 } };
}

function installApi(initial: RestoreOperation, result: RestoreOperation) {
  let current = initial;
  staffRequest.mockImplementation(async (path: string) => {
    if (path === detailPath) return current;
    if (path === `${detailPath}/decision`) return (current = result);
    throw new Error("Only the restore detail and decision routes are available");
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><ToastProvider><BackupRestoreOperation id={id} /></ToastProvider></QueryClientProvider>);
  return client;
}

beforeEach(() => { staffRequest.mockReset(); });
afterEach(() => { vi.restoreAllMocks(); });

it.each([
  { value: "proceed", opener: "Proceed", confirm: "", stage: "quiesced" },
  { value: "reset", opener: "Proceed and reset authority…", confirm: "Proceed and reset", stage: "quiesced" },
  { value: "abort", opener: "Abort safely…", confirm: "Abort restore", stage: "aborted" },
] as const)("submits $value by ID using only the permitted restore routes", async ({ value, opener, confirm, stage }) => {
  const initial = quiesced(Date.now() + 60_000);
  const client = installApi(initial, { ...initial, stage, decision: value });
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: opener }));
  if (confirm) await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: confirm }));
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(`${detailPath}/decision`, {
    method: "POST", body: JSON.stringify({ decision: value }),
  }));
  await waitFor(() => expect(client.getQueryData(["restore-operation", id])).toMatchObject({ stage, decision: value }));
  expect(staffRequest.mock.calls.every(([path]) => path === detailPath || path === `${detailPath}/decision`)).toBe(true);
});

it("closes a reset confirmation and disables decisions at the deadline", async () => {
  const now = Date.now();
  const clock = vi.spyOn(Date, "now").mockReturnValue(now);
  const initial = quiesced(now + 30_000);
  installApi(initial, initial);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Proceed and reset authority…" }));
  expect(screen.getByRole("alertdialog")).toBeVisible();

  clock.mockReturnValue(now + 30_000);
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(screen.getByRole("button", { name: "Proceed" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Proceed and reset authority…" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Abort safely…" })).toBeDisabled();
  expect(staffRequest.mock.calls.some(([path]) => path.endsWith("/decision"))).toBe(false);
});

it("reports the server's aborted outcome when a Proceed request arrives too late", async () => {
  const initial = quiesced(Date.now() + 60_000);
  const client = installApi(initial, { ...initial, decision: "abort", stage: "aborted", error_detail: deadlineError });
  const refresh = vi.spyOn(client, "invalidateQueries");
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Proceed" }));
  expect(await screen.findByRole("heading", { name: "Restore aborted" })).toBeVisible();
  expect(screen.getAllByText(deadlineError).length).toBeGreaterThan(0);
  expect(screen.queryByText("Restore decision recorded.")).toBeNull();
  await waitFor(() => {
    expect(refresh).toHaveBeenCalledWith({ queryKey: ["restore-operation", id] });
    expect(refresh).toHaveBeenCalledWith({ queryKey: ["restore-operations"] });
  });
});
