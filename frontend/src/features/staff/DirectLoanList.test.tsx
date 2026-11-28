import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DirectLoanList, type DirectLoan } from "./DirectLoanList";

const loan: DirectLoan = {
  id: 11,
  public_token: "tok",
  status: "checked_out",
  target_label: "Handout #11",
  container_label: "Bin A",
  due_at: null,
  issued_by: { username: "desk_anna", role: "staff" },
  borrower_name: "Test Borrower",
  issue_evidence_id: 5,
  items: [{ product_name: "Multimeter", quantity: 2 }],
};

function stubPhone(matches: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches, media: query, onchange: null,
    addEventListener: () => undefined, removeEventListener: () => undefined,
    addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
  }));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DirectLoanList", () => {
  it("shows the handout table on wider screens", () => {
    stubPhone(false);
    render(<DirectLoanList loans={[loan]} onReturn={() => undefined} />);

    const table = screen.getByRole("table");
    expect(within(table).getByText("Test Borrower")).toBeInTheDocument();
    expect(within(table).getByRole("button", { name: "Return" })).toBeInTheDocument();
  });

  it("shows one card per handout on phones, keeping every field and action", () => {
    stubPhone(true);
    const onReturn = vi.fn();
    render(<DirectLoanList loans={[loan]} onReturn={onReturn} />);

    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    const card = within(screen.getByRole("list", { name: "Handout loans" })).getAllByRole("listitem")[0];
    expect(within(card).getByText("Handout #11")).toBeInTheDocument();
    expect(within(card).getByText(/Multimeter ×2/)).toBeInTheDocument();
    expect(within(card).getByText("Test Borrower")).toBeInTheDocument();
    expect(within(card).getByText("On loan")).toBeInTheDocument();
    expect(within(card).getByText("No due date")).toBeInTheDocument();
    expect(within(card).getByText("desk_anna")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "View issue photo" })).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Return" }));
    expect(onReturn).toHaveBeenCalledWith(loan);
  });
});
