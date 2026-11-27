import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});
vi.mock("./RoleMachineScopeEditor", () => ({ RoleMachineScopeEditor: () => null }));

import { RoleEditor } from "./RoleEditor";
import type { Capability, StaffRole } from "./rolesApi";

const capability = (value: string, label: string, grantable = true): Capability => ({
  value, label, description: "", group: "Inventory", grantable, lock_reason: null,
});
const capabilities = [
  capability("view_inventory", "View inventory"),
  capability("edit_inventory", "Edit inventory"),
  // Held by the role but not grantable by this actor: it must survive an unrelated edit.
  capability("manage_makerspace", "Manage makerspace", false),
];
const role: StaffRole = {
  id: 5, makerspace_id: 7, name: "Front Desk", slug: "front-desk",
  granted_actions: ["view_inventory", "manage_makerspace"], legacy_role: null, is_default: false,
  is_protected: false, member_count: 2, created_at: "", updated_at: "",
};

function renderEditor(editing: StaffRole = role, catalog: Capability[] = capabilities) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RoleEditor msId={7} role={editing} capabilities={catalog} actorActions={["manage_makerspace"]} isSuperadmin={false} onClose={vi.fn()} onSaved={vi.fn()} />
    </QueryClientProvider>,
  );
}

function patchBody() {
  const [, init] = staffRequest.mock.calls[0];
  return JSON.parse(init.body as string);
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockResolvedValue(role);
});

describe("RoleEditor sends changed fields only", () => {
  it("does not save an untouched role", () => {
    renderEditor();
    expect(screen.getByRole("button", { name: "Save role" })).toBeDisabled();
  });

  it("sends only the name when only the name changed", async () => {
    renderEditor();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Front desk team" } });
    fireEvent.click(screen.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledTimes(1));
    expect(staffRequest.mock.calls[0][0]).toBe("/admin/makerspaces/7/roles/5");
    expect(patchBody()).toEqual({ name: "Front desk team" });
  });

  it("sends only the actions when only the actions changed, keeping held non-grantable ones", async () => {
    renderEditor();
    fireEvent.click(screen.getByRole("checkbox", { name: /Edit inventory/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledTimes(1));
    const body = patchBody();
    expect(Object.keys(body)).toEqual(["granted_actions"]);
    expect([...body.granted_actions].sort()).toEqual(["edit_inventory", "manage_makerspace", "view_inventory"]);
  });
});

describe("RoleEditor shows implied view_inventory", () => {
  const bare: StaffRole = { ...role, granted_actions: ["manage_makerspace"] };
  const catalog = [
    ...capabilities,
    capability("manage_qr", "Manage QR"),
    capability("issue_direct_loan", "Issue direct loan"),
  ];
  const view = () => screen.getByRole("checkbox", { name: /View inventory/ });

  it.each([
    ["Edit inventory"],
    ["Manage QR"],
    ["Issue direct loan"],
  ])("ticks and locks it while %s is checked, without storing it", async (source) => {
    renderEditor(bare, catalog);
    expect(view()).toHaveAttribute("aria-checked", "false");
    expect(view()).not.toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox", { name: new RegExp(source) }));
    expect(view()).toHaveAttribute("aria-checked", "true");
    expect(view()).toBeDisabled();
    expect(screen.getByText(`Included with ${source}.`)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledTimes(1));
    // Implied, not granted: the server derives it from the source action.
    expect(patchBody().granted_actions).not.toContain("view_inventory");
  });

  it("releases it when the implying action is unticked", () => {
    renderEditor(bare, catalog);
    const edit = screen.getByRole("checkbox", { name: /Edit inventory/ });
    fireEvent.click(edit);
    fireEvent.click(edit);
    expect(view()).toHaveAttribute("aria-checked", "false");
    expect(view()).not.toBeDisabled();
  });
});

describe("RoleEditor warns when a handover role cannot take its photo", () => {
  const WARNING = "This role can't complete a handover";
  const catalog = [
    ...capabilities,
    capability("issue_request", "Issue requests"),
    capability("return_request", "Take returns"),
    capability("upload_evidence", "Upload evidence"),
  ];
  const bare: StaffRole = { ...role, granted_actions: ["view_inventory"] };

  it.each([["Issue requests"], ["Take returns"]])("warns for %s without Upload evidence, and clears once it is added", (action) => {
    renderEditor(bare, catalog);
    expect(screen.queryByText(WARNING)).toBeNull();

    fireEvent.click(screen.getByRole("checkbox", { name: new RegExp(action) }));
    expect(screen.getByText(WARNING)).toBeInTheDocument();
    expect(screen.getByText(/add Upload evidence or this role can.t complete a handover/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: /Upload evidence/ }));
    expect(screen.queryByText(WARNING)).toBeNull();
  });

  it("only warns: saving stores exactly the ticked actions", async () => {
    renderEditor(bare, catalog);
    fireEvent.click(screen.getByRole("checkbox", { name: /Issue requests/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(staffRequest).toHaveBeenCalledTimes(1));
    expect([...patchBody().granted_actions].sort()).toEqual(["issue_request", "view_inventory"]);
  });
});
