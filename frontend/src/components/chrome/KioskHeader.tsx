import type { ReactNode } from "react";

import { documentTitle, useDocumentTitle } from "../../lib/useDocumentTitle";
import { MakerspaceBrand } from "../MakerspaceBrand";
import { ThemeToggle } from "../ThemeToggle";

/**
 * Header of a kiosk screen (DS L10 KioskLayout, ux-spec §2.0 rule 1): the makerspace's brand and the
 * station's context, and no site navigation, so a shared device cannot be walked off into the rest of
 * the site. Opaque and sticky like the public header, clear of the notch.
 */
export function KioskHeader({ name, logoUrl, context, page, actions }: {
  name: string;
  logoUrl?: string | null;
  /** What this station is ("Door station"). */
  context: string;
  /** This page's name, for the document title. */
  page: string;
  actions?: ReactNode;
}) {
  useDocumentTitle(documentTitle(page, name));
  return (
    <header className="sticky top-0 z-40 -mt-[env(safe-area-inset-top)] border-b border-line bg-canvas pt-[env(safe-area-inset-top)]">
      <div className="mx-auto flex min-h-[72px] max-w-[1200px] items-center gap-4 px-4 py-3 sm:px-6">
        <MakerspaceBrand name={name} logoUrl={logoUrl} size="sm" />
        <p className="min-w-0 flex-1 border-l border-line pl-4 text-body-ui font-semibold text-ink [overflow-wrap:anywhere]">{context}</p>
        <div className="flex shrink-0 items-center gap-2">
          {actions}
          <ThemeToggle variant="icon" />
        </div>
      </div>
    </header>
  );
}

/** DS L10: every target on a kiosk is at least 56px (UX-2.1); applied to the station's work area.
 *  Links count too (the "Catalogue" button-link, header nav): min-height only, and it takes effect only on
 *  links laid out as boxes, so inline links inside prose keep their line height. */
export const KIOSK_TARGETS = "[&_button]:min-h-14 [&_button]:min-w-14 [&_a]:min-h-14 [&_input]:min-h-14 [&_select]:min-h-14";
