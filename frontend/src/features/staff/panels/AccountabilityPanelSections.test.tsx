import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RepeatOffendersTable, RestrictionsList } from "./AccountabilityPanelSections";

const offender = {
  requester_id: 3, username: "asha", access_status: "active", restriction_reason: "",
  damaged: 1, missing: 0, total_issues: 1, total_quantity: 1,
};

function renderTable(isSuperadmin: boolean) {
  render(
    <RepeatOffendersTable rows={[offender]} truncated={false} isSuperadmin={isSuperadmin} hasAnonymous={false}
      restorePending={false} onRestrict={() => {}} onRestore={() => {}} />,
  );
}

describe("RepeatOffendersTable", () => {
  it("tells staff who cannot restrict that only a platform admin can", () => {
    renderTable(false);

    expect(screen.getByText("Only a platform admin can restrict or restore a requester's access.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Restrict…" })).toBeNull();
  });

  it("shows the actions and no caption to a platform admin", () => {
    renderTable(true);

    expect(screen.getByRole("button", { name: "Restrict…" })).toBeVisible();
    expect(screen.queryByText(/Only a platform admin/)).toBeNull();
  });
});


it("hides restrict and restore for a requester the server says the platform admin cannot manage", () => {
  const protectedRow = { ...offender, can_manage_access: false };
  render(<>
    <RepeatOffendersTable rows={[protectedRow]} truncated={false} isSuperadmin hasAnonymous={false}
      restorePending={false} onRestrict={() => {}} onRestore={() => {}} />
    <RestrictionsList rows={[{ ...protectedRow, access_status: "restricted" }]} isSuperadmin
      restorePending={false} onRestore={() => {}} />
  </>);
  expect(screen.getAllByText("asha")).toHaveLength(2);
  expect(screen.queryByRole("button", { name: "Restrict…" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Restore access" })).toBeNull();
});
