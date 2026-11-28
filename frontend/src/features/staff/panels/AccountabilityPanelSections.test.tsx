import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RepeatOffendersTable } from "./AccountabilityPanelSections";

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
