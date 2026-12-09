import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import type { StaffAuthUser } from "../../../lib/api";
import type { Makerspace } from "../panels/shared";
import { staffMeKey } from "../paymentsApi";
import { CONNECT_CARDS } from "./settingsCardsConnect";
import { SPACE_CARDS } from "./settingsCardsSpace";
import type { SettingsContext } from "./settingsTypes";
import { useSettingsContext } from "./useSettingsContext";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../../lib/api", () => ({ staffRequest }));

const makerspace = { id: 5, name: "Forge", superadmin_access_enabled: false } as Makerspace;

it("offers notification mutes on a push-only site while the mobile push feature is effective", () => {
  const entry = CONNECT_CARDS.find(({ id }) => id === "mute-matrix")!;
  const ctx: SettingsContext = {
    makerspace: { ...makerspace, enabled_features: ["mobile.push"] }, on: (key) => key === "mobile",
    enabledModules: ["mobile"], chatOn: false, loading: false, canManage: true,
    canManageMachines: false, isSuperadmin: false, singleTenantLocked: false, allowedTabs: [],
  };
  expect(entry.gate(ctx)).toBe(true);
  expect(entry.gate({ ...ctx, on: () => false })).toBe(false);
  expect(entry.gate({ ...ctx, settings: { ...makerspace, enabled_features: [] } })).toBe(false);
});

it("blocks a global superadmin with local management from re-enabling platform access", async () => {
  const pointer = userEvent.setup();
  staffRequest.mockResolvedValue(makerspace);
  const entry = SPACE_CARDS.find(({ id }) => id === "superadmin-access")!;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData<Partial<StaffAuthUser>>(staffMeKey, { role: "superadmin", is_superuser: false });
  function Setting() {
    const ctx = useSettingsContext({
      makerspace, isSuperadmin: false, canManage: true, canManageMachines: false,
      singleTenantLocked: false, allowedTabs: [],
    });
    return entry.render(ctx);
  }
  render(<QueryClientProvider client={client}><Setting /></QueryClientProvider>);
  await screen.findByText("Re-enable is controlled by the makerspace admin.");
  const toggle = screen.getByRole("switch", { name: "Allow superadmin access" });
  expect(toggle).toBeDisabled();
  await pointer.click(toggle);
  expect(staffRequest).not.toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ method: "PATCH" }));
});
