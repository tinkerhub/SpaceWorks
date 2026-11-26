import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, ChevronRight } from "lucide-react";

import { Chip, EmptyState } from "../../../components/ui";
import { GROUP_LABELS, type SettingsContext, type SettingsEntry } from "./settingsRegistry";

export const settingsRowClasses =
  "flex w-full min-w-0 items-start gap-3 rounded-lg border border-line bg-canvas px-4 py-3 text-left transition-colors duration-180 ease-standard hover:bg-emphasis focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

function RowBody({ entry, icon }: { entry: SettingsEntry; icon: ReactNode }) {
  return (
    <>
      <span className="grid min-w-0 flex-1 gap-1">
        <span className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="text-label text-ink">{entry.title}</span>
          <Chip size="sm">{GROUP_LABELS[entry.group]}</Chip>
        </span>
        <span className="text-caption text-ink-muted">{entry.description}</span>
      </span>
      <span aria-hidden="true" className="mt-0.5 shrink-0 text-ink-muted [&_svg]:size-4">{icon}</span>
    </>
  );
}

/** Search hits: a card opens its group here; a link goes to the page that owns it. */
export function SettingsSearchResults({ query, results, ctx, onSelectCard }: {
  query: string;
  results: SettingsEntry[];
  ctx: SettingsContext;
  onSelectCard: (entry: SettingsEntry) => void;
}) {
  const summary = results.length === 1 ? "1 setting matches" : `${results.length} settings match`;
  return (
    <div className="grid min-w-0 gap-3 pt-6">
      <p role="status" className="text-caption text-ink-muted">{results.length ? summary : ""}</p>
      {results.length ? (
        <ul aria-label="Matching settings" className="grid min-w-0 gap-2">
          {results.map((entry) => (
            <li key={entry.id}>
              {entry.kind === "link" ? (
                <Link to={entry.href(ctx)} className={settingsRowClasses}>
                  <RowBody entry={entry} icon={<ArrowUpRight />} />
                </Link>
              ) : (
                <button type="button" onClick={() => onSelectCard(entry)} className={settingsRowClasses}>
                  <RowBody entry={entry} icon={<ChevronRight />} />
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState
          title="No settings match"
          description={`Nothing matches “${query.trim()}”. Try a broader word, such as email, domain or roles.`}
        />
      )}
    </div>
  );
}
