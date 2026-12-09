import { useState } from "react";

import { Button, Card, CardHeader, EmptyState, ErrorText, Pagination, SkeletonRows, StatusChip, Table, TBody, TD, TH, THead, TR } from "../../components/ui";
import { errorText } from "../staff/panels/shared";
import { useOrganizedEvents } from "../staff/organizedEventsApi";
import { formatDateTime } from "../../lib/format";

import { OrganizedEventEditor } from "./OrganizedEventEditor";

const PAGE_SIZE = 50;

function humanize(value: string) {
  const words = value.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * The events this person's organizations organize, across every host makerspace.
 *
 * Organizer authority is per event and grants nothing over the venue, so an org-only event
 * manager has no makerspace console in which these events would ever appear. This is the
 * list `GET /admin/organized-events/` already served with nothing calling it.
 */
export function OrganizedEventsCard() {
  const [page, setPage] = useState(1);
  const [eventId, setEventId] = useState<number | null>(null);
  const events = useOrganizedEvents(page, PAGE_SIZE);
  const rows = events.data?.results ?? [];
  const totalPages = Math.max(1, Math.ceil((events.data?.count ?? 0) / PAGE_SIZE));

  return (
    <Card as="section">
      <CardHeader title="Organised events" description="Events your organisations organise, at every host makerspace." />
      <ErrorText message={events.error ? errorText(events.error, "Couldn't load organised events.") : undefined} />
      {!events.isLoading && !events.isError && rows.length === 0 ? (
        <EmptyState title="No organised events" description="Events a host makerspace attributes to your organisation appear here." />
      ) : (
        <Table label="Organised events">
          <THead>
            <tr><TH>Event</TH><TH>Starts</TH><TH>Status</TH><TH>Registered</TH></tr>
          </THead>
          <TBody>
            {events.isLoading ? <SkeletonRows rows={3} cols={4} /> : rows.map((row) => (
              <TR key={row.id}>
                <TD>
                  <Button variant="quiet" size="sm" onClick={() => setEventId(row.id)}>{row.title}</Button>
                  {row.location ? <span className="block text-caption text-ink-muted">{row.location}</span> : null}
                </TD>
                <TD>{formatDateTime(row.starts_at)}</TD>
                <TD><StatusChip size="sm" tone={row.status === "published" ? "success" : "neutral"}>{humanize(row.status)}</StatusChip></TD>
                <TD>{row.registration_counts?.registered ?? 0}{row.capacity ? ` / ${row.capacity}` : ""}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
      <Pagination page={page} totalPages={totalPages} onChange={setPage} count={events.data?.count} pageSize={PAGE_SIZE} disabled={events.isFetching} />
      {eventId !== null ? <OrganizedEventEditor eventId={eventId} onClose={() => setEventId(null)} /> : null}
    </Card>
  );
}
