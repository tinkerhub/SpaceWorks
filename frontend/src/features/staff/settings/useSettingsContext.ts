import { moduleEnabled } from "../../../lib/modules";
import type { CheckinSettings } from "../MakerspaceCheckinSettings";
import { type Makerspace, useStaffGet } from "../panels/shared";
import { isGlobalStaffAdmin } from "../staffSelection";
import { useStaffIdentity } from "../paymentsApi";
import type { SettingsContext } from "./settingsTypes";

const CHAT_MODULES = ["telegram", "slack", "mattermost", "discord"];

type Options = {
  makerspace: Makerspace;
  isSuperadmin: boolean;
  canManage: boolean;
  canManageMachines: boolean;
  singleTenantLocked: boolean;
  allowedTabs: readonly string[];
};

/** Resolves the inputs every settings gate reads, from the same queries the cards use. */
export function useSettingsContext({ makerspace, isSuperadmin, canManage, canManageMachines, singleTenantLocked, allowedTabs }: Options): SettingsContext {
  const identity = useStaffIdentity();
  const settings = useStaffGet<Makerspace>(["makerspace-settings", makerspace.id], `/admin/makerspaces/${makerspace.id}`);
  // Same key and path as the check-in card, so the card reuses this response. A manager
  // always sees that card, so only a non-manager needs the mode to decide.
  const checkin = useStaffGet<CheckinSettings>(
    ["checkin-settings", makerspace.id],
    `/admin/makerspaces/${makerspace.id}/checkin-settings`,
    !canManage,
  );
  const enabledModules = settings.data?.enabled_modules ?? makerspace.enabled_modules ?? [];
  // A card for a switched-off module is not rendered at all: its endpoints refuse, and a
  // settings form for a feature the space does not run is noise.
  const on = (key: string) => moduleEnabled(enabledModules, key);
  return {
    makerspace,
    settings: settings.data,
    loading: settings.isLoading,
    enabledModules,
    on,
    chatOn: CHAT_MODULES.some(on),
    canManage,
    canManageMachines,
    isSuperadmin,
    isGlobalSuperadmin: identity ? isGlobalStaffAdmin(identity) : isSuperadmin,
    singleTenantLocked,
    checkinMode: canManage ? undefined : checkin.data?.public_request_mode,
    allowedTabs,
  };
}
