import { Link } from "react-router-dom";

import { SkipLink } from "../../components/SkipLink";
import { SpaceWorksHomeLink, SpaceWorksLogo } from "../../components/SpaceWorksLogo";
import { ThemeToggle } from "../../components/ThemeToggle";
import { Button, Card, ErrorText, PageHeader, Skeleton } from "../../components/ui";
import type { StaffAuthUser, StaffOrganizationRole } from "../../lib/apiTypes";
import { documentTitle, useDocumentTitle } from "../../lib/useDocumentTitle";
import { errorText } from "../staff/panels/shared";
import { useOrganizationDetail } from "./organizationConsoleApi";
import { OrganizationInvitationsCard } from "./OrganizationInvitationsCard";
import { OrganizationMembersCard } from "./OrganizationMembersCard";
import { OrganizationProfileCard } from "./OrganizationProfileCard";
import { OrganizedEventsCard } from "./OrganizedEventsCard";

export const ORGANIZATION_CONSOLE_PATH = "/admin/organization";

/**
 * Whether the staff console offers the Organization page to this actor at all.
 *
 * Read straight off the auth payload's `organizations`, which the server fills only for
 * an actor holding organization governance or organizer authority -- so ordinary staff
 * see no new navigation. Never on a makerspace-pinned (single-tenant) site: organizations
 * span makerspaces, and a pinned staff session cannot reach the cross-tenant endpoints.
 */
export function organizationConsoleAvailable(user: StaffAuthUser, singleTenantLocked: boolean) {
  return !singleTenantLocked && (user.organizations?.length ?? 0) > 0;
}

function OrganizationSection({ role }: { role: StaffOrganizationRole }) {
  const detail = useOrganizationDetail(role.id);
  const canManageMembers = role.governance_actions.includes("manage_organization_members");
  return (
    <section aria-labelledby={`organization-${role.id}`} className="grid gap-4">
      <h2 id={`organization-${role.id}`} className="text-h4 text-ink">{detail.data?.name ?? role.name}</h2>
      {/* Block skeletons, not SkeletonRows: those are <tr>s, invalid inside a Card's <div>. */}
      {detail.isLoading ? <Card><div className="grid gap-3">{[0, 1, 2].map((row) => <Skeleton key={row} className="h-4 w-full" />)}</div></Card> : null}
      <ErrorText message={detail.error ? errorText(detail.error, "Couldn't load this organisation.") : undefined} />
      {detail.data ? <OrganizationProfileCard detail={detail.data} /> : null}
      {detail.data && canManageMembers ? <OrganizationInvitationsCard detail={detail.data} /> : null}
      {canManageMembers ? <OrganizationMembersCard organizationId={role.id} /> : null}
    </section>
  );
}

/**
 * The staff console's cross-makerspace page for organization admins and org-only event
 * managers. Like Platform settings it is not inside a makerspace workspace, because an
 * organization is not owned by one: an org admin may hold no makerspace role at all.
 */
export function StaffOrganizationPage({ user, onSignOut }: { user: StaffAuthUser; onSignOut: () => void }) {
  useDocumentTitle(documentTitle("Organisation"));
  const roles = user.organizations ?? [];
  const governed = roles.filter((role) => role.governance_actions.length > 0);
  const organizesEvents = roles.some((role) => role.organizes_events);
  return (
    <div className="flex min-h-dvh flex-col bg-subtle text-ink">
      <SkipLink />
      <header className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <SpaceWorksHomeLink><SpaceWorksLogo withWordmark compactBelowTablet /></SpaceWorksHomeLink>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button asChild variant="secondary" size="sm"><Link to="/admin">Makerspaces</Link></Button>
          <ThemeToggle />
          <Button variant="secondary" size="sm" onClick={onSignOut}>Sign out</Button>
        </div>
      </header>
      <main id="main-content" data-sw-main="" tabIndex={-1} className="mx-auto grid w-full max-w-5xl gap-8 px-4 pb-12 pt-6 sm:px-6">
        <PageHeader kicker="Organisation" title={governed.length === 1 ? governed[0].name : "Your organisations"}
          description={`Signed in as ${user.username}. Manage what your organisation role allows.`} />
        {governed.map((role) => <OrganizationSection key={role.id} role={role} />)}
        {organizesEvents ? <OrganizedEventsCard /> : null}
      </main>
    </div>
  );
}
