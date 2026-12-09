import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AccountabilityPanel } from "./AccountabilityPanel";
import { StructuredApiError } from "../../../lib/apiErrors";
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

function renderCard(canUploadEvidence = false) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <ProblemReportCard row={report} makerspace={makerspace} canUploadEvidence={canUploadEvidence} onTriaged={() => {}} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  staffRequest.mockReset().mockResolvedValue({});
});

afterEach(() => vi.unstubAllGlobals());

describe("ProblemReportCard triage", () => {
  it("starts with no outcome chosen and Save disabled", () => {
    renderCard();

    for (const name of ["No issue", "Damaged", "Missing", "Needs fix"]) {
      expect(screen.getByRole("radio", { name })).toHaveAttribute("data-state", "off");
    }
    expect(screen.queryByLabelText("Triage photo (optional)")).not.toBeInTheDocument();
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

  it.each(["1.5", "3", "-1"])("blocks an invalid triage count of %s", (quantity) => {
    renderCard();
    fireEvent.click(screen.getByRole("radio", { name: "Damaged" }));
    fireEvent.change(screen.getByLabelText("Soldering iron (2 issued)"), { target: { value: quantity } });
    expect(screen.getByText("Enter whole numbers between zero and the issued quantity.")).toBeVisible();
    const button = screen.getByRole("button", { name: "Save triage" });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(staffRequest).not.toHaveBeenCalled();
  });

  it("only offers a photo to staff with evidence access and submits the uploaded ID", async () => {
    staffRequest.mockImplementation(async (path: string) => path.includes("/uploads/evidence-url")
      ? { evidence_id: 94, upload_url: "http://storage.test/evidence", fields: { key: "k" } } : {});
    let completeUpload!: (response: Response) => void;
    const upload = new Promise<Response>((resolve) => { completeUpload = resolve; });
    vi.stubGlobal("fetch", vi.fn(() => upload));
    renderCard(true);
    fireEvent.click(screen.getByRole("radio", { name: "No issue" }));
    const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], "triage.jpg", { type: "image/jpeg" });
    fireEvent.change(screen.getByLabelText("Triage photo (optional)"), { target: { files: [file] } });
    expect(screen.getByRole("button", { name: "Save triage" })).toBeDisabled();
    completeUpload(new Response(null, { status: 204 }));
    expect(await screen.findByText("Photo uploaded")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Save triage" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/makerspace/7/problem-reports/5/triage",
      expect.objectContaining({ body: JSON.stringify({ outcome: "no_issue", resolutions: [], note: "", evidence_id: 94 }) }),
    ));
  });

  it("still asks for unit counts before a damaged outcome can be saved", () => {
    renderCard();

    fireEvent.click(screen.getByRole("radio", { name: "Damaged" }));
    expect(screen.getByRole("button", { name: "Save triage" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Soldering iron (2 issued)"), { target: { value: "1" } });
    expect(screen.getByRole("button", { name: "Save triage" })).toBeEnabled();
  });
});


it("settles reports with Reports off and refreshes workflow history and the scoped audit log", async () => {
  const user = userEvent.setup();
  const client = new QueryClient();
  const keys = [["request-timeline", 14], ["chain-of-custody", 27], ["audit", "makerspace=7&page=1"], ["audit", "page=1"]];
  const foreignAudit = ["audit", "makerspace=8&page=1"];
  for (const key of [...keys, foreignAudit]) client.setQueryData(key, {});
  let resolved = false;
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/admin/makerspace/7/problem-reports/5/triage") {
      resolved = true;
      return { resolved: true };
    }
    if (path.startsWith("/admin/makerspace/7/problem-reports?")) {
      return { count: resolved ? 0 : 1, next: null, previous: null, results: resolved ? [] : [report] };
    }
    throw new Error(`Unexpected request ${path}`);
  });
  render(<QueryClientProvider client={client}>
    <AccountabilityPanel makerspace={{ ...makerspace, enabled_modules: [] }} isSuperadmin={false} canViewAudit={false} canTriage />
  </QueryClientProvider>);
  await user.click(await screen.findByRole("radio", { name: "No issue" }));
  await user.click(screen.getByRole("button", { name: "Save triage" }));
  expect(await screen.findByText("No open problem reports from public returns.")).toBeVisible();
  for (const key of keys) expect(client.getQueryState(key)?.isInvalidated).toBe(true);
  expect(client.getQueryState(foreignAudit)?.isInvalidated).toBe(false);
  expect(staffRequest.mock.calls.every(([path]) => path.includes("/problem-reports"))).toBe(true);
});

it("uses the 1.0.0 accountability response for problem triage when the separate list is absent", async () => {
  let resolved = false;
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/admin/makerspace/7/problem-reports/5/triage") {
      resolved = true;
      return { resolved };
    }
    if (path.startsWith("/admin/makerspace/7/problem-reports?")) throw new StructuredApiError(404, {});
    if (path === "/admin/makerspace/7/accountability") return {
      repeat_offenders: [], overdue: [], restrictions: [], problem_reports: resolved ? [] : [report],
      truncated: { repeat_offenders: false, overdue: false, problem_reports: false },
    };
    throw new Error(`Unexpected request ${path}`);
  });
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <AccountabilityPanel makerspace={{ ...makerspace, enabled_modules: ["reports"] }} isSuperadmin={false} canTriage />
  </QueryClientProvider>);
  fireEvent.click(await screen.findByRole("radio", { name: "No issue" }));
  fireEvent.click(screen.getByRole("button", { name: "Save triage" }));
  expect(await screen.findByText("No open problem reports from public returns.")).toBeVisible();
  expect(staffRequest).toHaveBeenCalledWith("/admin/makerspace/7/problem-reports/5/triage", {
    method: "POST", body: JSON.stringify({ outcome: "no_issue", resolutions: [], note: "" }),
  });
});

it("does not fetch the legacy audit report for an editor without audit access", async () => {
  staffRequest.mockRejectedValue(new StructuredApiError(404, {}));
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <AccountabilityPanel makerspace={{ ...makerspace, enabled_modules: ["reports"] }} isSuperadmin={false} canViewAudit={false} canTriage />
  </QueryClientProvider>);

  expect(await screen.findByText("Problem reports are unavailable in this makerspace.")).toBeVisible();
  expect(staffRequest).toHaveBeenCalledTimes(1);
  expect(staffRequest.mock.calls[0][0]).toMatch(/^\/admin\/makerspace\/7\/problem-reports\?/);
});
