import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { StaffApp } from "./StaffApp";

const { useStaffSession, staffRequest } = vi.hoisted(() => ({ useStaffSession: vi.fn(), staffRequest: vi.fn() }));
vi.mock("./useStaffSession", () => ({ useStaffSession }));
vi.mock("../../lib/api", async () => ({
  ...await vi.importActual<typeof import("../../lib/api")>("../../lib/api"), staffRequest,
}));

const restoreId = "49b7b30e-c574-4d9b-9baa-f27abac343d4";
const path = `/admin/platform/restores/${restoreId}`;

it("opens a known restore directly and submits its decision without normal staff bootstrap", async () => {
  const user = userEvent.setup();
  const operation = { id: restoreId, stage: "quiesced", decision: "pending", restore_diff: {}, decision_deadline_at: new Date(Date.now() + 60_000).toISOString() };
  staffRequest.mockImplementation(async (url: string) => {
    if (url === path) return operation;
    if (url === `${path}/decision`) {
      Object.assign(operation, { stage: "aborted", decision: "abort" });
      return operation;
    }
    throw new Error(`Unexpected request ${url}`);
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[`/admin/platform?restore=${restoreId}`]}>
        <StaffApp />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await user.click(await screen.findByRole("button", { name: "Abort safely…" }));
  await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Abort restore" }));
  expect(await screen.findByRole("heading", { name: "Restore aborted" })).toBeVisible();
  expect(staffRequest).toHaveBeenCalledWith(`${path}/decision`, { method: "POST", body: JSON.stringify({ decision: "abort" }) });
  expect(useStaffSession).not.toHaveBeenCalled();
});
