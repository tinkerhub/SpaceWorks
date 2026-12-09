import { expect, it } from "vitest";
import { getStaffAccess } from "./staffAccess";

it("opens the request-only API tab for eligible local staff", () => {
  const staff = getStaffAccess(["edit_inventory"], false, false);
  expect(staff.allowedTabs).toContain("api");
  expect(staff.canManageMakerspace).toBe(false);
  expect(getStaffAccess([], false, false).allowedTabs).not.toContain("api");
  expect(getStaffAccess(["manage_events"], false, false, false, true).allowedTabs).not.toContain("api");
});
