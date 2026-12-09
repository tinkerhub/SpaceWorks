import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { UsersTable } from "./UsersTable";
import type { StaffMembershipRow } from "./rolesApi";

it("hides reset for a user outside the actor's reset authority and still opens eligible resets", async () => {
  const pointer = userEvent.setup();
  const membership = (id: number, username: string, can_reset_password: boolean): StaffMembershipRow & { can_reset_password: boolean } => ({
    id, user: { id, username, email: "", access_status: "active" }, makerspace_id: 1, makerspace_slug: "forge",
    role: "inventory_manager", assigned_role: null, created_at: "", can_reset_password,
  });
  const eligible = membership(1, "local-keeper", true);
  const shared = membership(2, "shared-keeper", false);
  const onResetPassword = vi.fn();
  render(<UsersTable rows={[eligible, shared]} makerspaceNames={new Map()} loading={false}
    roles={[]} assignableRoles={[]} currentUsername="manager" isSuperadmin={false} onResetPassword={onResetPassword}
    onRestrict={vi.fn()} onRestore={vi.fn()} onRevoke={vi.fn()} onChangeRole={vi.fn()} />);
  expect(within(screen.getByRole("row", { name: /shared-keeper/ })).queryByRole("button", { name: "Reset password" }))
    .not.toBeInTheDocument();
  await pointer.click(within(screen.getByRole("row", { name: /local-keeper/ })).getByRole("button", { name: "Reset password" }));
  expect(onResetPassword).toHaveBeenCalledExactlyOnceWith(eligible);
});
