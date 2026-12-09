import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { DirectLoanList, type DirectLoan } from "./DirectLoanList";
import { StaffWorkspace } from "./StaffWorkspace";
import { ProblemReportCard } from "./panels/AccountabilityPanelProblemReport";
import type { Makerspace } from "./panels/shared";
import type { StaffAuthUser } from "../../lib/api";
import {
  endHardwareTest, hardwareHttp, maker, mountHardware, requestA, startHardwareTest,
} from "../../test/hardwareOwnershipHarness";

// In-panel controls the role matrix (rolePlacementMatrix.test.ts) cannot see from flags
// alone: each one is hidden exactly when its endpoint would refuse the role.
vi.mock("./shell/StaffShell", () => ({ StaffShell: ({ children }: { children: ReactNode }) => <main>{children}</main> }));
beforeAll(async () => { await import("./panels/RequestsPanel"); });

function mountRequests(actions: string[]) {
  const user: StaffAuthUser = {
    username: "custom-staff", email_verified: true, role: "custom", is_superuser: false,
    must_change_password: false, makerspaces: [{
      id: maker.id, slug: maker.slug, role: null, role_id: 91, role_name: "Custom", role_slug: "custom",
      source: "membership", actions, can_configure_machine_types: false, is_machine_only: false, can_see_machines: false,
      can_refer: false, can_verify: false, verified_at: null, referrals_enabled: false, currency: "inr",
    }],
  };
  const net = hardwareHttp(undefined, [requestA, { ...requestA, id: 3, status: "pending_approval", requester_username: "Pending borrower" }]);
  mountHardware(<MemoryRouter initialEntries={["/m/workshop/admin/requests"]}><StaffWorkspace
    activeMakerspace={maker} actions={actions} isMachineOnly={false} canConfigureMachineTypes={false}
    guestOnly={false} isSuperadmin={false} makerspaces={[maker]} onAuthRefresh={() => {}}
    selected={maker.id} setSelected={() => {}} setTab={() => {}} signOut={async () => {}}
    singleTenantLocked={false} user={user}
  /></MemoryRouter>);
  return net;
}

describe("request queues", () => {
  beforeEach(startHardwareTest);
  afterEach(endHardwareTest);

  it("shows Pending review only to a role that can accept or reject", async () => {
    // issue + edit is not handover-only, so the queue is not on the guest surface -- but the
    // pending list needs accept or reject and would only 403.
    const net = mountRequests(["issue_request", "edit_inventory", "upload_evidence"]);
    expect(await screen.findByRole("heading", { name: "Ready for handover" }, { timeout: 10000 })).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Pending review" })).not.toBeInTheDocument();
    expect(net.calls.some((call) => call.path.includes("/pending-requests"))).toBe(false);
  });

  it("shows only the accepted queue and assignment action to an assign-only role", async () => {
    const net = mountRequests(["assign_box"]);
    expect(await screen.findByRole("button", { name: "Assign container" }, { timeout: 10000 })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Issue" })).not.toBeInTheDocument();
    expect(net.calls.some((call) => call.path.includes("accepted-requests"))).toBe(true);
    expect(net.calls.some((call) => /(pending-requests|active-loans|request-history)/.test(call.path))).toBe(false);
  });
});

describe("direct handout returns", () => {
  const loan: DirectLoan = {
    id: 11, public_token: "tok", status: "checked_out", target_label: "Handout #11", container_label: null, due_at: null,
    issued_by: { username: "desk", role: "staff" }, borrower_name: "Borrower", issue_evidence_id: null,
    items: [{ product_name: "Multimeter", quantity: 1 }],
  };

  it("offers Return only when the role holds return_request", () => {
    const { unmount } = render(<DirectLoanList loans={[loan]} onReturn={() => {}} />);
    expect(screen.getAllByRole("button", { name: "Return" }).length).toBeGreaterThan(0);
    unmount();
    render(<DirectLoanList loans={[loan]} />);
    expect(screen.getAllByText(/Multimeter/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Return" })).not.toBeInTheDocument();
  });
});

describe("problem report triage", () => {
  const space = { id: 7, name: "Lab", slug: "lab", public_code: "lab" } as Makerspace;
  const report = {
    id: 5, requester_username: "asha", label: "Soldering iron", note: "Tip is bent", created_at: "2026-11-20T10:00:00Z",
    items: [{ id: 21, product_name: "Soldering iron", issued_quantity: 2, tracking_mode: "quantity" }],
  };
  const renderCard = (canTriage: boolean) => render(
    <QueryClientProvider client={new QueryClient()}>
      <ProblemReportCard row={report} makerspace={space} canTriage={canTriage} onTriaged={() => {}} />
    </QueryClientProvider>,
  );

  it("shows the report to an auditor but keeps triage for inventory editors", () => {
    const { unmount } = renderCard(true);
    expect(screen.getByRole("button", { name: "Save triage" })).toBeInTheDocument();
    unmount();
    renderCard(false);
    expect(screen.getByText("Tip is bent")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save triage" })).not.toBeInTheDocument();
    expect(screen.getByText("Triage needs inventory edit access.")).toBeInTheDocument();
  });
});
