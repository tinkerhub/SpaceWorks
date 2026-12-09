import { useState, type ReactNode } from "react";
import { ImageIcon } from "lucide-react";

import { Button, Chip, DetailDrawer, ErrorBlock, SectionHeading, type StatusTone } from "../../../components/ui";
import { StatusStepper } from "../../../components/ui/StatusStepper";
import { staffRequest } from "../../../lib/api";
import { useAuthActionOwner, type AuthAction } from "../../auth/useAuthActionOwner";
import { httpUrl } from "./machine/machineUi";
import { evidenceErrorText } from "../evidenceUi";
import type { HardwareRequest, RequestItem } from "./Queues";
import { ArchivedItemChip } from "./QueuesArchivedChip";
import { remainingCount } from "./QueuesReturnRequestModal";
import { RequestTimelineBlock } from "./LoanTimeline";
import { StatusWord } from "./shared";
import { formatActor } from "./actorLabel";
import { formatDateTime } from "../../../lib/format";

type RequestActor = { username: string; role: string };
type RequestAttributionFields = {
  accepted_by?: RequestActor | null;
};

const REQUEST_STATUS: Record<string, { label: string; tone: StatusTone }> = {
  draft: { label: "Draft", tone: "neutral" },
  pending_approval: { label: "Pending review", tone: "warning" },
  accepted: { label: "Accepted", tone: "info" },
  issued: { label: "On loan", tone: "info" },
  partially_returned: { label: "Partly returned", tone: "warning" },
  returned: { label: "Returned", tone: "success" },
  rejected: { label: "Rejected", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
  closed_with_issue: { label: "Closed with issue", tone: "danger" },
};

/** The request's workflow status as a word + icon chip. */
export function RequestStatus({ status }: { status: string }) {
  const known = REQUEST_STATUS[status];
  return <StatusWord status={status} label={known?.label} tone={known?.tone ?? "neutral"} />;
}

/** Date + time without seconds, in the viewer's locale. */
export function formatWhen(value: string) {
  return formatDateTime(value);
}

/**
 * The count that matters at this stage of the request: what was asked for while it waits
 * for review, what was accepted once approved, and what is still out once handed over.
 */
export function itemQuantityText(item: RequestItem, status: string) {
  if (status === "accepted") {
    return item.accepted_quantity === item.requested_quantity
      ? `×${item.accepted_quantity}`
      : `×${item.accepted_quantity} of ${item.requested_quantity} requested`;
  }
  if (status === "issued" || status === "partially_returned") {
    const out = remainingCount(item);
    return out === item.issued_quantity ? `×${out} out` : `×${out} of ${item.issued_quantity} still out`;
  }
  return `×${item.requested_quantity}`;
}

export function hasItemIssues(item: RequestItem) {
  return Boolean(item.damaged_quantity || item.missing_quantity || item.needs_fix_quantity);
}

/**
 * An account-less submission whose typed email/phone nobody has confirmed. Check-in requests are
 * unverified too, but their identity is the roster match (shown as "Checked in"), so they are excluded.
 */
export function hasUnverifiedContact(row: HardwareRequest) {
  return row.requester_contact_verified === false && !row.checkin_verified_at && !row.checkin_purpose;
}

/** A `checked_in` submission: the requester's identity is a roster match, not an account. */
export function isCheckedInRequest(row: HardwareRequest) {
  return Boolean(row.checkin_verified_at || row.checkin_purpose || row.checkin_project_name);
}

/** Neutral word pill, so staff know a reply may not reach this requester before relying on it. */
export function UnverifiedContactChip({ row }: { row: HardwareRequest }) {
  return hasUnverifiedContact(row) ? <Chip tone="neutral" size="sm">Unverified contact</Chip> : null;
}

/** Everything about one request that does not fit a table row: progress, people, evidence, timeline. */
export function RequestDetailDrawer({ row, canViewAudit, canViewEvidence = true, onClose }: {
  row: HardwareRequest | null; canViewAudit: boolean; onClose: () => void;
  /** Opening a photo needs UPLOAD_EVIDENCE; without it the buttons would only fail. */
  canViewEvidence?: boolean;
}) {
  const returnIds = row?.return_evidence_ids ?? [];
  const evidenceOwner = useAuthActionOwner(`${row?.id}:${canViewEvidence}:${row?.issue_evidence_id}:${returnIds.join(",")}`);
  const [evidence, setEvidence] = useState<{ action: AuthAction; id: number; url?: string; error?: string }>();
  const currentEvidence = evidence && evidenceOwner.isCurrent(evidence.action) ? evidence : undefined;

  const fetchEvidenceLink = async (id: number) => {
    if (!canViewEvidence || !row || !evidenceOwner.isIntentCurrent()) return;
    const action = evidenceOwner.begin();
    if (!action) return;
    setEvidence({ action, id });
    try {
      const result = await staffRequest<{ url: string }>(`/admin/evidence/${id}`);
      const url = httpUrl(result.url);
      if (!url) throw new Error("The photo link is unavailable. Try fetching it again.");
      if (evidenceOwner.isCurrent(action)) setEvidence({ action, id, url });
    } catch (error) {
      if (evidenceOwner.isCurrent(action)) setEvidence({ action, id, error: evidenceErrorText(error) });
    } finally {
      evidenceOwner.finish(action);
    }
  };

  const evidenceButton = (id: number, label: string) => (
    <div key={id} className="flex flex-wrap gap-2">
      <Button size="sm" startIcon={<ImageIcon />} loading={evidenceOwner.isPending() && currentEvidence?.id === id}
        disabled={evidenceOwner.isPending()} onClick={() => void fetchEvidenceLink(id)}>View {label}</Button>
      {currentEvidence?.id === id && currentEvidence.url ? (
        <Button asChild size="sm" variant="secondary">
          <a href={currentEvidence.url} target="_blank" rel="noopener noreferrer" onClick={(event) => {
            if (!evidenceOwner.isCurrent(currentEvidence.action)) event.preventDefault();
          }}>Open {label}</a>
        </Button>
      ) : null}
    </div>
  );

  const attributed = row as (HardwareRequest & RequestAttributionFields) | null;
  const issues = row?.items.filter(hasItemIssues) ?? [];

  return (
    <DetailDrawer open={Boolean(row)} title={row ? `Request #${row.id}` : "Request"} onClose={onClose}>
      {row ? (
        <div className="grid gap-6">
          <div className="flex flex-wrap items-center gap-2">
            <RequestStatus status={row.status} />
            <span className="text-body-ui text-ink-secondary">{row.requester_display || row.requester_username}</span>
            <UnverifiedContactChip row={row} />
          </div>
          <StatusStepper status={row.status} />
          <dl className="grid gap-3 rounded-lg border border-line p-4 text-body-ui sm:grid-cols-[max-content_minmax(0,1fr)] sm:gap-x-6">
            <DetailRow label="Purpose">{row.requested_for || "No note"}</DetailRow>
            {row.requester_contact_email || row.requester_contact_phone ? (
              <DetailRow label="Contact">{[row.requester_contact_email, row.requester_contact_phone].filter(Boolean).join(" · ")}</DetailRow>
            ) : null}
            {row.checkin_purpose || row.checkin_project_name ? (
              <DetailRow label="Checked in">
                {[row.checkin_purpose, row.checkin_project_name].filter(Boolean).join(" · ")}
                {row.checkin_verified_at ? ` · verified ${formatWhen(row.checkin_verified_at)}` : ""}
              </DetailRow>
            ) : null}
            {attributed?.accepted_by ? <DetailRow label="Accepted by">{formatActor(attributed.accepted_by)}</DetailRow> : null}
            {attributed?.issued_by ? <DetailRow label="Issued by">{formatActor(attributed.issued_by)}</DetailRow> : null}
            {row.assigned_box_label ? <DetailRow label="Container">{row.assigned_box_label}</DetailRow> : null}
            <DetailRow label="Return due">
              {row.return_due_at ? formatWhen(row.return_due_at) : "Not set"}
              {row.return_reminder_sent_at ? ` · reminder sent ${formatWhen(row.return_reminder_sent_at)}` : ""}
            </DetailRow>
            {row.status === "rejected" && row.rejection_reason ? (
              <DetailRow label="Rejected because"><span className="text-danger-fg">{row.rejection_reason}</span></DetailRow>
            ) : null}
            {row.status === "cancelled" ? (
              <>
                {row.cancellation_reason ? <DetailRow label="Cancelled because">{row.cancellation_reason}</DetailRow> : null}
                {row.closed_by ? <DetailRow label="Cancelled by">{formatActor(row.closed_by)}</DetailRow> : null}
                {row.closed_at ? <DetailRow label="Cancelled at">{formatWhen(row.closed_at)}</DetailRow> : null}
              </>
            ) : null}
          </dl>
          <section className="grid gap-3">
            <SectionHeading as="h3" title="Items" />
            <ul className="grid gap-2">
              {row.items.map((item) => (
                <li key={item.id} className="rounded-lg border border-line px-4 py-3 text-body-ui">
                  <p className="font-semibold text-ink">{item.product_name} <span className="font-normal text-ink-muted">{itemQuantityText(item, row.status)}</span> <ArchivedItemChip item={item} /></p>
                  {(row.status === "issued" || row.status === "partially_returned" || row.status === "returned" || row.status === "closed_with_issue") && item.accepted_quantity > 0 ? (
                    <p className="text-caption text-ink-muted">Issued {item.issued_quantity} of {item.accepted_quantity} accepted</p>
                  ) : null}
                  {item.storage_location ? <p className="text-caption text-ink-muted">Shelf: {item.storage_location}</p> : null}
                </li>
              ))}
            </ul>
            {issues.length ? (
              <ul className="grid gap-1 rounded-lg bg-danger-bg px-4 py-3 text-body-ui text-danger-fg">
                {issues.map((item) => (
                  <li key={item.id}>
                    {item.product_name}:
                    {item.damaged_quantity ? ` ${item.damaged_quantity} damaged` : ""}
                    {item.missing_quantity ? ` ${item.missing_quantity} missing` : ""}
                    {item.needs_fix_quantity ? ` ${item.needs_fix_quantity} to fix` : ""}
                  </li>
                ))}
              </ul>
            ) : null}
          </section>
          {canViewEvidence && (row.issue_evidence_id || returnIds.length > 0) ? (
            <section className="grid gap-3">
              <SectionHeading as="h3" title="Evidence" />
              <div className="flex flex-wrap gap-2">
                {row.issue_evidence_id ? evidenceButton(row.issue_evidence_id, "issue photo") : null}
                {returnIds.map((id, index) => evidenceButton(id, `return photo${returnIds.length > 1 ? ` ${index + 1}` : ""}`))}
              </div>
              {currentEvidence?.error ? <ErrorBlock error={new Error(currentEvidence.error)} /> : null}
            </section>
          ) : null}
          {canViewAudit ? <RequestTimelineBlock requestId={row.id} /> : null}
        </div>
      ) : null}
    </DetailDrawer>
  );
}

function DetailRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-caption font-semibold text-ink-muted sm:text-body-ui">{label}</dt>
      <dd className="min-w-0 text-ink [overflow-wrap:anywhere]">{children}</dd>
    </>
  );
}
