import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { EmailLogPanel } from "./EmailLogPanel";
import type { Makerspace } from "./shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../../lib/api", () => ({ staffRequest }));

it("shows safe reasons for unavailable retries and queues a retry for an eligible row", async () => {
  const pointer = userEvent.setup();
  const makerspace = { id: 2, name: "Forge" } as Makerspace;
  const row = { event: "test", stream: "general", error: "", created_at: "2026-01-01T12:00:00Z" };
  staffRequest.mockImplementation((path: string) => Promise.resolve(path.endsWith("/retry")
    ? { id: 3, status: "pending" }
    : {
      count: 4, next: null, previous: null,
      results: [
        { ...row, id: 1, to_email: "sending@example.test", status: "sending", retryable: false, retry_block_reason: "Still sending." },
        { ...row, id: 2, to_email: "limited@example.test", status: "failed", retryable: false, retry_block_reason: "Daily limit reached." },
        { ...row, id: 3, to_email: "failed@example.test", status: "failed", retryable: true },
        { ...row, id: 4, to_email: "empty@example.test", status: "failed", retryable: false, retry_block_reason: "No stored content." },
      ],
    }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><EmailLogPanel makerspace={makerspace} /></QueryClientProvider>);
  expect(await screen.findByText("Still sending.")).toBeVisible();
  expect(screen.getByText("Daily limit reached.")).toBeVisible();
  expect(screen.getByText("No stored content.")).toBeVisible();
  const buttons = screen.getAllByRole("button", { name: "Retry" });
  expect(buttons).toHaveLength(1);
  await pointer.click(buttons[0]);
  await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
    "/admin/makerspace/2/email-logs/3/retry", { method: "POST" },
  ));
});
