import { lazy, Suspense } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { SkipLink } from "../../components/SkipLink";
import { SpaceWorksHomeLink, SpaceWorksLogo } from "../../components/SpaceWorksLogo";
import { ThemeToggle } from "../../components/ThemeToggle";
import { Button, PageHeader, SectionHeading, Skeleton } from "../../components/ui";
import type { StaffAuthUser } from "../../lib/api";
import { documentTitle, useDocumentTitle } from "../../lib/useDocumentTitle";
import { MakerspaceChoices, type MakerspaceChoicesProps } from "./MakerspaceChoices";
import { PlatformSettingsPanels } from "./PlatformSettingsPanels";
import { TenantMigrationSourceCutover } from "./TenantMigrationSourceCutover";

const TenantMigrationPanel = lazy(() => import("./TenantMigrationPanel").then((module) => ({ default: module.TenantMigrationPanel })));

export function StaffPlatformPage({ user, onSignOut, ...choices }: MakerspaceChoicesProps & {
  user: StaffAuthUser;
  onSignOut: () => void;
}) {
  const [params] = useSearchParams();
  const migration = params.get("migration");
  const title = migration === "target" || migration === "source" ? "Tenant migration" : "Platform settings";
  useDocumentTitle(documentTitle(title));
  const source = params.get("source") ?? "";
  const pairing = params.get("pairing") ?? "";
  return (
    <div className="flex min-h-dvh flex-col bg-subtle text-ink">
      <SkipLink />
      <header className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        {/* DS F.3 top bar: the 48px symbol below 768px, the horizontal lockup from there. */}
        <SpaceWorksHomeLink><SpaceWorksLogo withWordmark compactBelowTablet /></SpaceWorksHomeLink>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button asChild variant="secondary" size="sm"><Link to="/admin">Makerspaces</Link></Button>
          <ThemeToggle />
          <Button variant="secondary" size="sm" onClick={onSignOut}>Sign out</Button>
        </div>
      </header>
      <main id="main-content" data-sw-main="" tabIndex={-1} className="mx-auto grid w-full max-w-5xl gap-8 px-4 pb-12 pt-6 sm:px-6">
        <PageHeader kicker="Super Admin" title={title} description={`Signed in as ${user.username}.`} />
        <nav aria-label="Platform tools" className="flex flex-wrap gap-2">
          <Button asChild variant="secondary"><Link to="/admin/platform">Shared settings</Link></Button>
          <Button asChild variant="secondary"><Link to="?migration=target">Tenant migration target</Link></Button>
          <Button asChild variant="secondary"><Link to="?migration=source">Tenant migration source cutover</Link></Button>
        </nav>
        {migration === "source" ? <TenantMigrationSourceCutover key={`${source}:${pairing}`} source={source} pairing={pairing} />
          : migration === "target" ? <Suspense fallback={<Skeleton className="h-40 w-full" />}><TenantMigrationPanel /></Suspense>
          : <>
            <section aria-labelledby="platform-makerspaces" className="grid gap-4">
              <SectionHeading title={<span id="platform-makerspaces">Makerspaces</span>} description="Choose a makerspace to open its staff console." />
              <MakerspaceChoices {...choices} />
            </section>
            <PlatformSettingsPanels user={user} />
          </>}
      </main>
    </div>
  );
}
