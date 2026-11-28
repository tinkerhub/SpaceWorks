import { describe, expect, it } from "vitest";

import type { Makerspace } from "../panels/shared";
import {
  GROUP_LABELS, searchSettingsEntries, visibleSettingsEntries, type SettingsContext,
} from "./settingsRegistry";

const makerspace = { id: 1, name: "Forge", slug: "forge", public_code: "FRG1" } as Makerspace;

function ctx(overrides: Partial<SettingsContext> = {}): SettingsContext {
  return {
    makerspace, settings: makerspace, loading: false, enabledModules: [], on: () => false, chatOn: false,
    canManage: true, canManageMachines: false, isSuperadmin: false, singleTenantLocked: false,
    allowedTabs: [], ...overrides,
  };
}

const ids = (entries: { id: string }[]) => entries.map((entry) => entry.id);

// The Check-in card is also where a space picks "account required" or "anyone, no
// account", so after the settings regroup it has to stay reachable and findable by all
// three request modes, not only by the word "check-in".
describe("the request-access (Check-in) settings card", () => {
  it("sits under Members & access for a manager, with or without membership", () => {
    for (const on of [() => false, (key: string) => key === "membership"]) {
      const entry = visibleSettingsEntries(ctx({ on })).find((item) => item.id === "checkin");
      expect(entry?.group).toBe("members");
      expect(GROUP_LABELS[entry!.group]).toBe("Members & access");
    }
  });

  it.each([
    "check-in", "check in", "checkin", "roster", "who can borrow", "anyone", "no account",
    "account-less", "anonymous", "public requests", "borrow requests",
  ])("is found by searching %s", (query) => {
    expect(ids(searchSettingsEntries(visibleSettingsEntries(ctx()), query))).toContain("checkin");
  });

  it("is offered to a non-manager only while the space runs check-in", () => {
    const visible = (checkinMode?: string) =>
      ids(visibleSettingsEntries(ctx({ canManage: false, checkinMode })));
    expect(visible(undefined)).not.toContain("checkin");
    expect(visible("anyone")).not.toContain("checkin");
    expect(visible("checked_in")).toContain("checkin");
    expect(ids(searchSettingsEntries(visibleSettingsEntries(ctx({ canManage: false })), "roster"))).not.toContain("checkin");
  });
});
