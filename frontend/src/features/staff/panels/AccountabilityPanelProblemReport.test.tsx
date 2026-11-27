import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ProblemReportCard } from "./AccountabilityPanelProblemReport";
import type { ProblemReport } from "./AccountabilityPanelTypes";
import type { Makerspace } from "./shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});

const makerspace = { id: 7, name: "Lab", slug: "lab", public_code: "lab" } as Makerspace;
const report: ProblemReport = {
  id: 5, requester_username: "asha", label: "Soldering iron", note: "Tip is bent", created_at: "2026-11-20T10:00:00Z",
  items: [{ id: 21, product_name: "Soldering iron", issued_quantity: 2, tracking_mode: "quantity" }],
};

function renderCard() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <ProblemReportCard row={report} makerspace={makerspace} onTriaged={() => {}} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  staffRequest.mockReset().mockResolvedValue({});
});

describe("ProblemReportCard triage", () => {
  it("starts with no outcome chosen and Save disabled", () => {
    renderCard();

    for (const name of ["No issue", "Damaged", "Missing", "Needs fix"]) {
      expect(screen.getByRole("radio", { name })).toHaveAttribute("data-state", "off");
    }
    expect(screen.getByText("Choose an outcome to save triage.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Save triage" })).toBeDisabled();
  });

  it("saves only after an outcome is picked deliberately", async () => {
    renderCard();

    fireEvent.click(screen.getByRole("radio", { name: "No issue" }));
    const save = screen.getByRole("button", { name: "Save triage" });
    expect(save).toBeEnabled();
    fireEvent.click(save);

    await waitFor(() => expect(staffRequest).toHaveBeenCalledTimes(1));
    expect(JSON.parse(String(staffRequest.mock.calls[0][1].body))).toEqual({ outcome: "no_issue", resolutions: [], note: "" });
  });

  it("still asks for unit counts before a damaged outcome can be saved", () => {
    renderCard();

    fireEvent.click(screen.getByRole("radio", { name: "Damaged" }));
    expect(screen.getByRole("button", { name: "Save triage" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Soldering iron (2 issued)"), { target: { value: "1" } });
    expect(screen.getByRole("button", { name: "Save triage" })).toBeEnabled();
  });
});
