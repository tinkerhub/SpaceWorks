import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BookableSpaceForm, EMPTY_SPACE_FORM } from "./BookableSpaceForm";
import type { BookableSpace } from "./bookingsApi";
import { SpaceApprovalMode } from "./SpaceApprovalMode";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", () => ({ staffRequest }));

const RULES_PATH = "/admin/spaces/5/booking-rules/";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const space = {
  id: 5,
  makerspace_id: 7,
  name: "Laser room",
  approval_mode: "instant",
  is_active: true,
} as BookableSpace;

beforeEach(() => {
  staffRequest.mockReset();
});

describe("approval mode in the space editor", () => {
  it("never sends approval_mode with the space and says new spaces start instant", () => {
    const submit = vi.fn();
    render(<BookableSpaceForm initialValues={EMPTY_SPACE_FORM} onSubmit={submit} pending={false} submitLabel="Create" />);

    expect(screen.getByRole("textbox", { name: "Approval mode" })).toHaveValue("Instant confirmation");
    expect(screen.getByText(/A Space Manager can require staff approval afterwards in Booking rules/)).toBeVisible();
    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "Studio" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(submit).toHaveBeenCalledTimes(1);
    expect(submit.mock.calls[0][0]).not.toHaveProperty("approval_mode");
  });

  it("saves through the booking-rules endpoint for someone allowed to read it", async () => {
    staffRequest.mockImplementation((path: string, init?: RequestInit) => {
      if (path === RULES_PATH && init?.method === "PATCH") return Promise.resolve({ approval_mode: "approve" });
      if (path === RULES_PATH) return Promise.resolve({ approval_mode: "instant" });
      return Promise.resolve({});
    });
    const { container } = render(<SpaceApprovalMode makerspaceId={7} space={space} />, { wrapper });

    const save = await screen.findByRole("button", { name: "Save approval mode" });
    expect(save).toBeDisabled();
    fireEvent.change(container.querySelector("select") as HTMLSelectElement, { target: { value: "approve" } });
    fireEvent.click(save);

    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(RULES_PATH, {
      method: "PATCH", body: JSON.stringify({ approval_mode: "approve" }),
    }));
  });

  it("is read-only with a hint when the rules endpoint refuses the reader", async () => {
    staffRequest.mockImplementation((path: string) => (
      path === RULES_PATH ? Promise.reject(new Error("Not found.")) : Promise.resolve({})
    ));
    render(<SpaceApprovalMode makerspaceId={7} space={space} />, { wrapper });

    expect(await screen.findByText("Changed by a Space Manager in Booking rules.")).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Approval mode" })).toHaveValue("Instant confirmation");
    expect(screen.queryByRole("button", { name: "Save approval mode" })).toBeNull();
  });
});
