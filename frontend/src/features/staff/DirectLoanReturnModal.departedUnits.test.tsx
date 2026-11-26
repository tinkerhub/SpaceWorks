import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import type { DirectLoan } from "./DirectLoanList";
import { DirectLoanReturnModal } from "./DirectLoanReturnModal";

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest: vi.fn(async () => ({})) };
});

function loanWith(returnItem: Record<string, unknown>): DirectLoan {
  return {
    id: 3, public_token: "t", status: "checked_out", target_label: "Scope loan", due_at: null, issued_by: null,
    items: [{ product_name: "Oscilloscope", quantity: 2 }],
    return_items: [{ item_id: 21, product_name: "Oscilloscope", tracking_mode: "individual", ...returnItem }] as DirectLoan["return_items"],
  };
}

function renderModal(loan: DirectLoan) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DirectLoanReturnModal
        loan={loan} makerspaceId={7} evidenceId={null} notes="" qrPayload="" pending={false} error=""
        onEvidenceUploaded={() => {}} onNotesChange={() => {}} onQrPayloadChange={() => {}} onCancel={() => {}} onSubmit={() => {}}
      />
    </QueryClientProvider>,
  );
}

it("lists units staff already moved off the loan as recorded automatically", () => {
  renderModal(loanWith({
    remaining_quantity: 1,
    assets: [{ asset_id: 61, asset_tag: "UNIT-A" }],
    departed_assets: [{ asset_id: 62, asset_tag: "UNIT-B", status: "maintenance" }],
  }));

  expect(screen.getByText(/No longer out on this loan, recorded automatically: UNIT-B \(on the to-be-fixed shelf\)/)).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("explains a unit still owed that no longer reads as issued", () => {
  renderModal(loanWith({ remaining_quantity: 2, assets: [{ asset_id: 61, asset_tag: "UNIT-A" }], departed_assets: [] }));

  expect(screen.getByRole("alert")).toHaveTextContent(/1 unit is still owed on this loan but no longer recorded as issued/);
});
