import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DirectLoans } from "./DirectLoans";
import type { Makerspace } from "./panels/shared";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});

const CORE = ["public_inventory", "request_workflow", "staff_admin", "scanner", "evidence_uploads", "qr_management", "guest_handover"];
const loan = {
  id: 3, public_token: "t", status: "checked_out", target_label: "Soldering Station", due_at: null,
  issued_by: { username: "desk", role: "custom" }, borrower_name: "Ravi Kumar",
  items: [{ product_name: "Soldering Station", quantity: 1 }],
};

function renderPanel(modules: string[], access: { canIssue?: boolean; canReturn?: boolean } = {}) {
  const makerspace = { id: 7, name: "Lab", public_code: "lab", slug: "lab", enabled_modules: modules } as Makerspace;
  staffRequest.mockImplementation(async (path: string) => {
    if (path.includes("/direct-loan-members")) return { results: [{ membership_id: 1, user_id: 11, display_name: "Ravi Kumar", username: "walkin_ravi", is_walk_in: true }] };
    if (path.includes("/direct-loans")) return { count: 1, next: null, previous: null, results: [loan] };
    if (path.includes("claim-codes")) return [];
    return { results: [] };
  });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DirectLoans makerspace={makerspace} {...access} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("DirectLoans without the membership modules", () => {
  it("names a borrower, not a member, and offers no waiver or claim codes", async () => {
    renderPanel(CORE);

    expect(await screen.findByText("Lend tools to someone at the desk, with a photo of what went out.")).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Borrower" })).toBeVisible();
    expect(screen.queryByText("Borrowing member")).toBeNull();
    expect(screen.queryByText("Member claim code")).toBeNull();
    expect(screen.queryByRole("button", { name: /witnessed waiver/i })).toBeNull();
    expect(staffRequest.mock.calls.some(([path]) => String(path).includes("claim"))).toBe(false);
  });

  it("shows who holds each open handout", async () => {
    renderPanel(CORE);

    const header = await screen.findByRole("columnheader", { name: "Borrower" });
    const table = header.closest("table") as HTMLElement;
    expect(await within(table).findByText("Ravi Kumar")).toBeVisible();
  });
});

describe("DirectLoans with the membership modules", () => {
  it("keeps the member wording and the claim-code card", async () => {
    renderPanel([...CORE, "membership", "member_accounts"]);

    expect(await screen.findByText("Borrowing member")).toBeVisible();
    expect(screen.getByText("Member claim code")).toBeVisible();
  });
});

describe("DirectLoans and the containers module", () => {
  it("offers no container picker and never asks for containers while the module is off", async () => {
    renderPanel(CORE);

    expect(await screen.findByRole("combobox", { name: "Borrower" })).toBeVisible();
    expect(screen.queryByRole("combobox", { name: /container/i })).toBeNull();
    expect(screen.queryByRole("button", { name: "Scan container" })).toBeNull();
    expect(screen.getByText(/add at least one item or QR code/)).toBeVisible();
    expect(staffRequest.mock.calls.some(([path]) => String(path).includes("/containers"))).toBe(false);
  });

  it("keeps the container picker with the module on", async () => {
    renderPanel([...CORE, "containers"]);

    expect(await screen.findByRole("button", { name: "Scan container" })).toBeVisible();
    expect(screen.getByText(/add at least one item, QR code or container/)).toBeVisible();
  });
});

describe("DirectLoans with member accounts but no membership", () => {
  it("calls the claim code an account code, not a membership", async () => {
    renderPanel([...CORE, "member_accounts"]);

    expect(await screen.findByText("Account claim code")).toBeVisible();
    expect(screen.queryByText("Member claim code")).toBeNull();
  });
});

describe("DirectLoans page order", () => {
  const before = (first: HTMLElement, second: HTMLElement) =>
    expect(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

  it("asks for the borrower, then items, QR codes and the container, then the photo", async () => {
    renderPanel([...CORE, "containers"]);

    const container = await screen.findByRole("button", { name: "Scan container" });
    const borrower = screen.getByRole("combobox", { name: "Borrower" });
    const items = screen.getByRole("heading", { name: "Items" });
    const codes = screen.getByRole("heading", { name: "QR codes" });
    const photo = screen.getByLabelText("Issue photo");
    before(borrower, items);
    before(items, codes);
    before(codes, container);
    before(container, photo);
  });

  it("lists handout loans right under the form, with claim codes last and open loans read as on loan", async () => {
    renderPanel([...CORE, "membership", "member_accounts"]);

    const claim = await screen.findByText("Member claim code");
    const loans = screen.getByRole("heading", { name: "Handout loans" });
    before(screen.getByRole("heading", { name: "New handout" }), loans);
    before(loans, claim);
    const table = screen.getByRole("region", { name: "Handout loans" });
    expect(await within(table).findByText("On loan")).toBeVisible();
    expect(within(table).queryByText("Lent")).toBeNull();
  });
});

describe("DirectLoans for a return-only role", () => {
  it("lists the handouts with Return but offers no new-handout form or issue-only lookups", async () => {
    renderPanel([...CORE, "containers", "membership", "member_accounts"], { canIssue: false, canReturn: true });

    const table = await screen.findByRole("region", { name: "Handout loans" });
    expect(await within(table).findByRole("button", { name: "Return" })).toBeVisible();
    expect(screen.getByText("Take back tools lent from the desk.")).toBeVisible();
    expect(screen.queryByRole("heading", { name: "New handout" })).toBeNull();
    expect(screen.queryByText("Member claim code")).toBeNull();
    // Each of these needs ISSUE_DIRECT_LOAN or VIEW_INVENTORY and would only 403.
    const paths = staffRequest.mock.calls.map(([path]) => String(path));
    expect(paths.some((path) => /direct-loan-members|\/inventory|\/containers|claim/.test(path))).toBe(false);
  });
});
