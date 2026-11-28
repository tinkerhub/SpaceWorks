import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DeactivateSpaceDialog } from "./DeactivateSpaceDialog";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", () => ({ staffRequest }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function counts(pending: number, confirmed: number) {
  staffRequest.mockImplementation((path: string) => {
    const status = new URLSearchParams(path.split("?")[1]).get("status");
    return Promise.resolve({ count: status === "pending" ? pending : confirmed, next: null, previous: null, results: [] });
  });
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("DeactivateSpaceDialog", () => {
  it("counts upcoming bookings and offers to close them in the same request", async () => {
    counts(1, 2);
    const confirm = vi.fn();
    render(<DeactivateSpaceDialog open spaceId={5} pending={false} onCancel={vi.fn()} onConfirm={confirm} />, { wrapper });

    expect(await screen.findByText(/2 confirmed bookings and 1 pending request have/)).toBeVisible();
    const [pendingCall] = staffRequest.mock.calls;
    expect(pendingCall[0]).toMatch(/^\/admin\/spaces\/5\/bookings\/\?status=pending&starts_at=/);
    fireEvent.click(screen.getByRole("checkbox", { name: /Also close those 3 bookings/ }));
    fireEvent.click(screen.getByRole("button", { name: "Deactivate and close 3 bookings" }));

    expect(confirm).toHaveBeenCalledWith(true);
  });

  it("deactivates alone by default and says when nothing is upcoming", async () => {
    counts(0, 0);
    const confirm = vi.fn();
    render(<DeactivateSpaceDialog open spaceId={5} pending={false} onCancel={vi.fn()} onConfirm={confirm} />, { wrapper });

    expect(await screen.findByText("No upcoming bookings are pending or confirmed.")).toBeVisible();
    expect(screen.queryByRole("checkbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));

    expect(confirm).toHaveBeenCalledWith(false);
  });
});
