import { useEffect, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";

import { settingsRowClasses } from "./SettingsSearchResults";
import type { SettingsContext, SettingsEntry, SettingsLinkEntry } from "./settingsRegistry";
import { revealSection, sectionAnchorId } from "./useSettingsUrlState";

function RelatedPages({ links, ctx }: { links: SettingsLinkEntry[]; ctx: SettingsContext }) {
  return (
    <nav aria-label="Settings on other pages" className="grid min-w-0 gap-2">
      <h3 className="text-label text-ink-muted">On other pages</h3>
      <ul className="grid min-w-0 gap-2 md:grid-cols-2">
        {links.map((entry) => (
          <li key={entry.id} id={sectionAnchorId(entry.id)} className="min-w-0">
            <Link to={entry.href(ctx)} className={settingsRowClasses}>
              <span className="grid min-w-0 flex-1 gap-1">
                <span className="text-label text-ink">{entry.title}</span>
                <span className="text-caption text-ink-muted">{entry.description}</span>
              </span>
              <ArrowUpRight aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ink-muted" />
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/**
 * One group's entries in registry order. Each card gets an anchor so search and deep links
 * can scroll to it; consecutive links collapse into one "On other pages" block, which the
 * registry places before the archive request so the danger zone stays last.
 *
 * The focused card is revealed from here because this component mounts only once its tab
 * is present, so the effect runs after the anchor exists -- including on a group switch.
 */
export function SettingsGroupContent({ entries, ctx, focused, revealRequest }: {
  entries: SettingsEntry[]; ctx: SettingsContext; focused: string | null; revealRequest: number;
}) {
  const target = focused && entries.some((entry) => entry.kind === "card" && entry.id === focused) ? focused : null;
  useEffect(() => {
    if (target) revealSection(target);
  }, [target, revealRequest]);
  const blocks: ReactNode[] = [];
  let links: SettingsLinkEntry[] = [];
  const flushLinks = () => {
    if (links.length) blocks.push(<RelatedPages key={`links-${links[0].id}`} links={links} ctx={ctx} />);
    links = [];
  };
  for (const entry of entries) {
    if (entry.kind === "link") {
      links.push(entry);
      continue;
    }
    flushLinks();
    blocks.push(
      <div key={entry.id} id={sectionAnchorId(entry.id)} tabIndex={-1} className="min-w-0 scroll-mt-6 outline-none">
        {entry.render(ctx)}
      </div>,
    );
  }
  flushLinks();
  return <>{blocks}</>;
}
