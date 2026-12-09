export type TenantBootstrap = {
  makerspace: {
    id: number;
    name: string;
    slug: string;
    public_code: string;
    location: string;
    map_url?: string;
    logo_url?: string | null;
    cover_image_url?: string | null;
    geofence_enabled: boolean;
    public_stats_enabled?: boolean;
    membership_policy: "request" | "open" | "invite_only";
    // Present only when the makerspace opted into account-less borrow requests. Absent
    // means an account is required -- the backend omits the key otherwise to keep the
    // bootstrap payload byte-for-byte unchanged for everyone else.
    // `checked_in` is the same idea with a gate: no account, but the requester must be
    // on the upstream check-in roster and working on a project.
    request_access?: "anyone" | "checked_in";
    // Only with `request_access === "checked_in"`: the upstream check-in system's name for
    // borrower copy ("" when unnamed) and the purpose it requires.
    checkin?: { provider: string; purpose: string };
  };
  frontend: {
    type: string;
    hostname: string;
    allowed_origins: string[];
  };
  modules: string[];
  features: string[];
  workflows: string[];
  theme: Record<string, string>;
  branding: Record<string, string>;
  email_enabled: boolean;
  public_api: {
    base_url: string;
    publishable_key: string;
    inventory_path: string;
    submission_eligibility_get?: boolean;
  };
};

export type StaffAuthUser = {
  username: string;
  email_verified: boolean;
  role: string;
  is_superuser: boolean;
  must_change_password: boolean;
  /** Server discovery for a validated browser staff session; absent means unavailable. */
  staff_context?: {
    scope_kind: "platform" | "makerspace";
    makerspace_id: number | null;
    can_manage_platform: boolean;
    platform_hosting: boolean;
    platform_stripe_connect_available: boolean;
  };
  makerspaces: {
    id: number;
    slug: string;
    role: string | null;
    role_id: number | null;
    role_name: string;
    role_slug: string | null;
    source: "membership" | "organization";
    actions: string[];
    can_configure_machine_types: boolean;
    is_machine_only: boolean;
    /** Server-derived `machines.access.can_see_machines`; false for a machine role scoped to nothing. */
    can_see_machines: boolean;
    can_refer: boolean;
    can_verify: boolean;
    verified_at: string | null;
    referrals_enabled: boolean;
    /** Lowercase ISO code every staff member labels prices with. */
    currency: string;
  }[];
  /**
   * Organizations whose console pages this actor may be offered (governance or organizer
   * authority). Navigation only -- every org endpoint re-authorizes. Empty for superadmins
   * and for device, claim and origin-pinned sessions; optional for older servers.
   */
  organizations?: StaffOrganizationRole[];
};

export type StaffOrganizationRole = {
  id: number;
  name: string;
  slug: string;
  governance_actions: string[];
  organizes_events: boolean;
};

export type PasswordLoginRequestedSurface = "member" | "staff";
export type PasswordLoginSurface = PasswordLoginRequestedSurface | "verification_only";
export type PasswordLoginRequest = {
  username: string;
  password: string;
  surface: PasswordLoginRequestedSurface;
};
export type PasswordLoginResponse<TUser = unknown> = {
  access: string;
  surface: PasswordLoginSurface;
  user: TUser;
};
