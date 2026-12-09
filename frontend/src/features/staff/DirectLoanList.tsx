import { useState } from "react";

import { Button, EmptyState, ErrorText, SectionHeading, SkeletonRows, Table, TBody, TD, TH, THead, TR, useToast } from "../../components/ui";
import { staffRequest } from "../../lib/api";
import { useMediaQuery } from "../../lib/useMediaQuery";
import { evidenceErrorText } from "./evidenceUi";
import { StatusWord } from "./panels/shared";
import { formatDateTime } from "../../lib/format";

export type DirectLoan = {
  id: number;
  public_token: string;
  status: string;
  target_label: string;
  container_label?: string | null;
  due_at: string | null;
  issued_by: { username: string; role: string } | null;
  // The person holding the tools (snapshot at issue); optional for older cached payloads.
  borrower_name?: string;
  issue_evidence_id?: number | null;
  return_evidence_id?: number | null;
  return_notes?: string;
  return_scan_required?: boolean;
  items: { product_name: string; quantity: number }[];
  return_items?: DirectLoanReturnItem[];
};

export type DirectLoanReturnItem = {
  item_id: number;
  product_name: string;
  remaining_quantity: number;
  tracking_mode: string;
  assets: { asset_id: number; asset_tag: string }[];
};

export function DirectLoanList({
  loans,
  loading = false,
  error = null,
  onReturn,
  onRetry,
  canIssue = true,
  canViewEvidence = true,
}: {
  loans: DirectLoan[];
  loading?: boolean;
  error?: Error | null;
  /** Omitted for a role without RETURN_REQUEST: the list stays, the Return buttons go. */
  onReturn?: (loan: DirectLoan) => void;
  onRetry?: () => void;
  /** A return-only role has no form above the list to point at. */
  canIssue?: boolean;
  /** Opening a photo needs UPLOAD_EVIDENCE; without it the list only says one is on file. */
  canViewEvidence?: boolean;
}) {
  const { showToast } = useToast();
  // Below sm each handout is a card (QueuesList pattern): its Return and photo buttons sit under it
  // instead of past an 840px table's sideways scroll. Only one structure is rendered.
  const phone = useMediaQuery("(max-width: 639.98px)");
  const [evidenceError, setEvidenceError] = useState<{ loanId: number; message: string } | null>(null);
  const openEvidence = async (loanId: number, evidenceId: number) => {
    setEvidenceError(null);
    try {
      const res = await staffRequest<{ url: string }>(`/admin/evidence/${evidenceId}`);
      window.open(res.url, "_blank", "noopener");
    } catch (failure) {
      const message = evidenceErrorText(failure);
      setEvidenceError({ loanId, message });
      showToast(message, { tone: "error" });
    }
  };

  const summary = (loan: DirectLoan, returned: boolean) => (
    <>
      <p className="font-semibold text-ink">{loan.target_label}</p>
      <p className="mt-0.5 text-caption text-ink-muted">
        {loan.items.map((item) => `${item.product_name} ×${item.quantity}`).join(", ")}
        {loan.container_label ? `${loan.items.length ? " · " : ""}Given in ${loan.container_label}` : ""}
      </p>
      {returned && loan.return_notes ? <p className="mt-1 text-caption text-ink-secondary">Return remark: {loan.return_notes}</p> : null}
      {evidenceError?.loanId === loan.id ? <p className="mt-1 text-caption text-danger-fg" role="alert">{evidenceError.message}</p> : null}
    </>
  );
  const photos = (loan: DirectLoan, returned: boolean) => !canViewEvidence ? (
    <span className="text-ink-muted">{loan.issue_evidence_id || (returned && loan.return_evidence_id) ? "On file" : "—"}</span>
  ) : (
    <>
      {loan.issue_evidence_id ? (
        <Button variant="quiet" size="sm" onClick={() => void openEvidence(loan.id, loan.issue_evidence_id as number)}>View issue photo</Button>
      ) : null}
      {returned && loan.return_evidence_id ? (
        <Button variant="quiet" size="sm" onClick={() => void openEvidence(loan.id, loan.return_evidence_id as number)}>View return photo</Button>
      ) : null}
      {!loan.issue_evidence_id && !(returned && loan.return_evidence_id) ? <span className="text-ink-muted">—</span> : null}
    </>
  );
  const status = (loan: DirectLoan) => (
    <StatusWord status={loan.status} label={directLoanStatusLabel(loan.status)} tone={loan.status === "checked_out" ? "info" : loan.status === "returned" ? "success" : undefined} />
  );
  const dueText = (loan: DirectLoan) => (loan.due_at ? formatDateTime(loan.due_at) : "No due date");

  return (
    <section className="grid gap-3">
      <SectionHeading title="Handout loans" description="Tools lent from the desk. Return them here when they come back." />
      {error ? (
        <div className="grid gap-2">
          <ErrorText message={error.message} />
          {onRetry ? <Button size="sm" className="justify-self-start" onClick={onRetry}>Retry loading handouts</Button> : null}
        </div>
      ) : !loading && !loans.length ? (
        <EmptyState title="No handouts yet" description={canIssue ? "Issue a handout above and it will show up here until it's returned." : "Handouts given out at the desk show up here until they're returned."} />
      ) : (
        phone ? (
          loading ? (
            <p className="rounded-lg border border-line bg-canvas p-4 text-body-ui text-ink-muted" aria-busy="true">Loading handouts…</p>
          ) : (
            <ul aria-label="Handout loans" className="grid gap-3">
              {loans.map((loan) => {
                const returned = loan.status !== "checked_out";
                return (
                  <li key={loan.id} className="grid min-w-0 gap-3 rounded-lg border border-line bg-canvas p-4 [overflow-wrap:anywhere]">
                    <div className="min-w-0">{summary(loan, returned)}</div>
                    <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-body-ui">
                      <dt className="text-ink-muted">Borrower</dt>
                      <dd className="min-w-0 text-ink">{loan.borrower_name || "—"}</dd>
                      <dt className="text-ink-muted">Status</dt>
                      <dd className="min-w-0">{status(loan)}</dd>
                      <dt className="text-ink-muted">Due</dt>
                      <dd className="min-w-0 text-ink-secondary">{dueText(loan)}</dd>
                      <dt className="text-ink-muted">Issued by</dt>
                      <dd className="min-w-0 text-ink-secondary">{loan.issued_by?.username ?? "—"}</dd>
                      <dt className="text-ink-muted">Photos</dt>
                      <dd className="flex min-w-0 flex-wrap gap-x-3">{photos(loan, returned)}</dd>
                    </dl>
                    {onReturn && loan.status === "checked_out" ? (
                      <div className="flex flex-wrap gap-2 border-t border-line pt-3">
                        <Button size="sm" onClick={() => onReturn(loan)}>Return</Button>
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )
        ) : (
          <Table label="Handout loans" className="min-w-[840px]" aria-busy={loading}>
            <THead>
              <tr>
                <TH>Handout</TH>
                <TH>Borrower</TH>
                <TH>Status</TH>
                <TH>Due</TH>
                <TH>Issued by</TH>
                <TH>Photos</TH>
                <TH><span className="sr-only">Actions</span></TH>
              </tr>
            </THead>
            <TBody>
              {loading ? <SkeletonRows rows={4} cols={7} /> : loans.map((loan) => {
                const returned = loan.status !== "checked_out";
                return (
                  <TR key={loan.id}>
                    <TD className="min-w-56">
                      {summary(loan, returned)}
                    </TD>
                    <TD className="min-w-32 text-ink [overflow-wrap:anywhere]">{loan.borrower_name || "—"}</TD>
                    <TD>
                      {status(loan)}
                    </TD>
                    <TD className="whitespace-nowrap text-ink-secondary">{dueText(loan)}</TD>
                    <TD className="text-ink-secondary">{loan.issued_by?.username ?? "—"}</TD>
                    <TD>
                      <div className="flex flex-wrap gap-x-3">{photos(loan, returned)}</div>
                    </TD>
                    <TD className="text-right">
                      {onReturn && loan.status === "checked_out" ? <Button size="sm" onClick={() => onReturn(loan)}>Return</Button> : null}
                    </TD>
                  </TR>
                );
              })}
            </TBody>
          </Table>
        )
      )}
    </section>
  );
}

function directLoanStatusLabel(status: string) {
  switch (status) {
    case "checked_out":
      return "On loan";
    case "returned":
      return "Returned";
    default: {
      const words = status.replace(/_/g, " ");
      return words.charAt(0).toUpperCase() + words.slice(1);
    }
  }
}
