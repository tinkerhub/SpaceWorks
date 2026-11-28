import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { KIOSK_TARGETS } from "../../components/chrome/KioskHeader";
import { SkipLink } from "../../components/SkipLink";
import { SpaceWorksHomeLink, SpaceWorksLogo } from "../../components/SpaceWorksLogo";
import { ThemeToggle } from "../../components/ThemeToggle";
import { Button, Card, Chip, ErrorText, Field, Input, PageHeader, SectionHeading, buttonClasses } from "../../components/ui";
import { staffRequest } from "../../lib/api";
import { qrResolveErrorText } from "./evidenceUi";
import { PublicInventoryPage } from "../inventory/PublicInventoryPage";
import { StaffApp } from "./StaffApp";

type ResolveResult = {
  target: Record<string, string | number>;
  allowed_actions: string[];
};

export function KioskPage() {
  const { slug } = useParams();
  return (
    // PublicInventoryPage brings its own main landmark and skip link; this only adds the kiosk bar.
    // `sw-kiosk` (DS motion/kiosk-display) zeroes the motion distances: a shared screen only fades.
    // DS L10: 56px targets throughout the shared desk screen (UX-2.1).
    <div className={`sw-kiosk min-h-dvh bg-subtle text-ink ${KIOSK_TARGETS}`}>
      <header className="border-b border-line bg-canvas">
        <div className="mx-auto flex max-w-[1200px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-4">
            {/* DS F.3 top bar: the 48px symbol below 768px, the horizontal lockup from there. */}
            <SpaceWorksHomeLink><SpaceWorksLogo withWordmark compactBelowTablet /></SpaceWorksHomeLink>
            <div className="min-w-0 border-l border-line pl-4">
              <p className="text-caption text-ink-muted">Kiosk</p>
              {/* Context, not a heading: the catalogue below owns the page's one h1 (DS UX-1.5). */}
              <p className="text-h4 text-ink">Public desk</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <Link className={buttonClasses({ variant: "secondary", size: "sm" })} to={`/m/${slug ?? ""}`}>
              Catalogue
            </Link>
          </div>
        </div>
      </header>
      <PublicInventoryPage />
    </div>
  );
}

export function ScannerPage() {
  const [payload, setPayload] = useState("");
  const resolve = useMutation({
    mutationFn: () =>
      staffRequest<ResolveResult>("/admin/qr/resolve", {
        method: "POST",
        body: JSON.stringify({ payload: payload.trim() }),
      }),
  });
  return (
    // A shared scanning station: DS kiosk motion (distances zeroed, fades only).
    <div className="sw-kiosk flex min-h-dvh flex-col bg-subtle text-ink">
      <SkipLink />
      <header className="flex items-center justify-between gap-3 px-4 py-3 sm:px-6">
        {/* DS F.3 top bar: the 48px symbol below 768px, the horizontal lockup from there. */}
        <SpaceWorksHomeLink><SpaceWorksLogo withWordmark compactBelowTablet /></SpaceWorksHomeLink>
        <ThemeToggle />
      </header>
      <main id="main-content" data-sw-main="" tabIndex={-1} className={`mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-4 pb-12 pt-6 sm:px-6 ${KIOSK_TARGETS}`}>
        <PageHeader kicker="Scanner" title="QR resolution" description="Scan or paste a QR payload to see what it points to and what you can do with it." />
        <Card>
          <form
            className="flex flex-col gap-3 sm:flex-row sm:items-end"
            onSubmit={(event) => {
              event.preventDefault();
              if (payload.trim() && !resolve.isPending) resolve.mutate();
            }}
          >
            <Field className="flex-1" label="QR payload">
              <Input
                className="font-mono"
                placeholder="Scan or paste QR payload"
                value={payload}
                onChange={(event) => setPayload(event.target.value)}
              />
            </Field>
            <Button variant="primary" type="submit" disabled={!payload.trim()} loading={resolve.isPending}>
              Resolve
            </Button>
          </form>
          {resolve.isError ? <div className="mt-4"><ErrorText message={qrResolveErrorText(resolve.error, "Couldn't resolve that QR code.")} /></div> : null}
          {resolve.data ? (
            <div className="mt-6 grid gap-4 border-t border-line pt-5">
              <SectionHeading as="h2" title="Target" />
              <pre className="overflow-auto rounded-md border border-line bg-subtle p-3 font-mono text-xs text-ink-secondary">
                {JSON.stringify(resolve.data.target, null, 2)}
              </pre>
              <SectionHeading as="h2" title="Allowed actions" />
              <div className="flex flex-wrap gap-2">
                {resolve.data.allowed_actions.map((action) => (
                  <Chip key={action} tone="neutral" className="font-mono">{action}</Chip>
                ))}
              </div>
            </div>
          ) : null}
        </Card>
      </main>
    </div>
  );
}

export function SuperadminPage() {
  return <StaffApp />;
}
