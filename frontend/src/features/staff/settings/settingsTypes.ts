import type { ReactNode } from "react";

import type { Makerspace } from "../panels/shared";

/** Everything a settings entry's gate or card needs, resolved once per render. */
export type SettingsContext = {
  makerspace: Makerspace;
  /** The freshly fetched makerspace row; undefined while it loads. */
  settings?: Makerspace;
  loading: boolean;
  enabledModules: string[];
  on: (moduleKey: string) => boolean;
  /** Any chat channel module is on: telegram, slack, mattermost or discord. */
  chatOn: boolean;
  canManage: boolean;
  canManageMachines: boolean;
  isSuperadmin: boolean;
  isGlobalSuperadmin?: boolean;
  singleTenantLocked: boolean;
  /** The check-in card's own `public_request_mode`; fetched only for non-managers. */
  checkinMode?: string;
  /** The sidebar's tab list, already narrowed by permissions and modules. */
  allowedTabs: readonly string[];
};

export type SettingsGroupId =
  | "profile"
  | "members"
  | "bookings"
  | "machines"
  | "loans"
  | "notifications"
  | "integrations"
  | "domain";

type EntryBase = {
  id: string;
  group: SettingsGroupId;
  title: string;
  description: string;
  keywords: string[];
  /** False hides the entry everywhere: its group's tab content AND search results. */
  gate: (ctx: SettingsContext) => boolean;
};

/** A settings card rendered inline on this page. */
export type SettingsCardEntry = EntryBase & { kind: "card"; render: (ctx: SettingsContext) => ReactNode };

/** A setting that lives on another console page; shown as a link, never inline. */
export type SettingsLinkEntry = EntryBase & { kind: "link"; href: (ctx: SettingsContext) => string };

export type SettingsEntry = SettingsCardEntry | SettingsLinkEntry;
