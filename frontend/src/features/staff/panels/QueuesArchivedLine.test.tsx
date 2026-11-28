import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { HardwareRequest } from "./Queues";
import { AcceptRequestModal } from "./QueuesAcceptModal";
import { RequestList } from "./QueuesList";

const line = {
  storage_location: "", tracking_mode: "quantity", requires_asset_qr: false, accepted_quantity: 0,
  issued_quantity: 0, returned_quantity: 0, damaged_quantity: 0, missing_quantity: 0, needs_fix_quantity: 0,
};
const pending: HardwareRequest = {
  id: 31,
  status: "pending_approval",
  requester_username: "member_31",
  requested_for: "Robot arm",
  return_due_at: null,
  return_reminder_sent_at: null,
  items: [
    { ...line, id: 1, product_id: 3, product_name: "Servo kit", requested_quantity: 2 },
    { ...line, id: 2, product_id: 4, product_name: "Old soldering station", requested_quantity: 1, product_is_archived: true },
  ],
};

beforeEach(() => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: false, media: query, onchange: null,
    addEventListener: () => undefined, removeEventListener: () => undefined,
    addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("archived item on a pending request", () => {
  it("marks only the archived line in Pending review", () => {
    render(<RequestList rows={[pending]} label="Pending review" actions={() => null} />);

    const table = screen.getByRole("table");
    expect(within(table).getAllByText("Archived")).toHaveLength(1);
    expect(within(table).getByText("Old soldering station").parentElement).toHaveTextContent("Archived");
    expect(within(table).getByText("Servo kit").parentElement).not.toHaveTextContent("Archived");
  });

  it("declines the archived line in the accept dialog and accepts the rest", () => {
    const onSubmit = vi.fn();
    render(<AcceptRequestModal row={pending} open pending={false} error="" onClose={() => undefined} onSubmit={onSubmit} />);

    const archived = screen.getByRole("spinbutton", { name: /Old soldering station/ });
    expect(archived).toHaveValue(0);
    expect(archived).toBeDisabled();
    expect(screen.getByText(/Archived items can't be accepted/)).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: /Servo kit/ })).toHaveValue(2);

    expect(screen.getByRole("button", { name: "Accept" })).toBeEnabled();
    fireEvent.submit(document.getElementById("accept-request-form") as HTMLFormElement);

    expect(onSubmit).toHaveBeenCalledWith([{ item_id: 1, quantity: 2 }, { item_id: 2, quantity: 0 }]);
  });

  it("cannot accept a request whose only line is archived", () => {
    const onlyArchived = { ...pending, items: [pending.items[1]] };
    render(<AcceptRequestModal row={onlyArchived} open pending={false} error="" onClose={() => undefined} onSubmit={vi.fn()} />);

    expect(screen.getByRole("button", { name: "Accept" })).toBeDisabled();
    expect(screen.getByText("Accept at least one unit, or reject the request instead.")).toBeInTheDocument();
  });
});
