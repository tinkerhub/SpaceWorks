import { boxCapturePayload } from "./QueuesModalTypes";
import { AssignBoxModal } from "./QueuesAssignBoxModal";
import { moduleEnabled } from "../../../lib/modules";
import { useEffect, useState } from "react";

import { EmptyState, Field, SearchInput } from "../../../components/ui";
import { getSessionGeneration } from "../../../lib/apiSession";
import { useDebouncedValue } from "../../../lib/useDebouncedValue";
import { usePaginatedQuery } from "../../../lib/usePaginatedQuery";
import { Panel, type Makerspace } from "./shared";
import { useQueueActions } from "./useQueueActions";
import { QueueFormEditContext } from "./QueuesModalShared";
import {
  AssignIssueModal,
  RejectRequestModal,
  ReturnDueModal,
  ReturnRequestModal,
  type RejectRequestValues,
  type ReturnDueValues,
  type ReturnRequestValues,
} from "./QueuesModals";
import { AcceptRequestModal } from "./QueuesAcceptModal";
import { CancelRequestModal } from "./QueuesCancelModal";
import { AcceptedActions, ActiveActions, HistoryToggle, isMissingQueuePage, PendingActions, QueueSection } from "./QueuesSections";

export type RequestItem = {
  id: number;
  product_id: number;
  product_name: string;
  storage_location: string;
  tracking_mode: string;
  requires_asset_qr: boolean;
  // A pending line for an archived item cannot be accepted (decline it with 0); an
  // already-accepted one still issues and returns. Optional for older fixtures.
  product_is_archived?: boolean;
  requested_quantity: number;
  accepted_quantity: number;
  issued_quantity: number;
  returned_quantity: number;
  damaged_quantity: number;
  missing_quantity: number;
  needs_fix_quantity: number;
  issued_assets?: Array<{ asset_id: number; asset_tag: string; serial_number: string }>;
};
export type HardwareRequest = {
  id: number;
  status: string;
  requester_username: string;
  requester_display?: string;
  requester_contact_email?: string;
  requester_contact_phone?: string;
  // False for account-less and check-in submissions: nobody confirmed the email/phone.
  requester_contact_verified?: boolean;
  // Verified upstream check-in context, present only on a `checked_in` submission.
  checkin_purpose?: string;
  checkin_project_name?: string;
  checkin_verified_at?: string | null;
  rejection_reason?: string;
  cancellation_reason?: string;
  closed_by?: { username: string; role: string } | null;
  closed_at?: string | null;
  issued_by?: { username: string; role: string } | null;
  issued_at?: string | null;
  issue_evidence_id?: number | null;
  return_evidence_ids?: number[];
  requested_for: string;
  return_due_at: string | null;
  return_reminder_sent_at: string | null;
  items: RequestItem[];
  assigned_box_id?: number | null;
  assignment_revision?: number | null;
  assignment_capture_source?: string | null;
  // Label and legacy object support older staff API responses.
  assigned_box_label?: string | null;
  assigned_box?: { code: string; label: string };
};

// Handover hides review and cancellation; each action keeps its own backend permission.
type QueuesProps = {
  makerspace: Makerspace; guestOnly: boolean; canViewAudit?: boolean; canReturnRequest: boolean; canReviewRequests: boolean;
  canIssueRequest?: boolean; canAssignBox?: boolean; canCancelRequests?: boolean;
  /** Holds UPLOAD_EVIDENCE, the evidence endpoint's gate; without it no photo is offered. */
  canViewEvidence?: boolean;
};
export function Queues(props: QueuesProps) {
  return <QueueVisit key={`${props.makerspace.id}:${getSessionGeneration()}:${Boolean(props.canCancelRequests)}:${props.canAssignBox}:${props.canViewEvidence}:${props.canIssueRequest}:${props.canReturnRequest}:${props.canReviewRequests}:${props.canViewAudit}:${props.guestOnly}`} {...props} />;
}
function QueueVisit({ makerspace, guestOnly, canViewAudit = false, canReturnRequest, canReviewRequests, canIssueRequest = false, canAssignBox = false, canCancelRequests = false, canViewEvidence = true }: QueuesProps) {
  // Each list mirrors its endpoint's gate, so a narrow role never sees a section that can only fail:
  // pending needs accept or reject; ready also admits box assignment; history needs
  // issue or reject; active loans need issue or return.
  const canAccept = !guestOnly && canReviewRequests;
  const canReject = !guestOnly && canCancelRequests;
  const showPending = canAccept || canReject;
  const canAssign = canAssignBox && moduleEnabled(makerspace.enabled_modules, "containers");
  const canUpload = canViewEvidence;
  const showHistoryAccess = canIssueRequest || canCancelRequests;
  const showReady = showHistoryAccess || canAssign;
  const showActiveLoans = canIssueRequest || canReturnRequest;
  const canCancel = (row: HardwareRequest) => canReject && row.status === "accepted" &&
    row.issued_at == null && row.issued_by == null && row.issue_evidence_id == null &&
    !row.return_evidence_ids?.length && row.items.every((item) =>
      item.issued_quantity === 0 && item.returned_quantity === 0 && item.damaged_quantity === 0 &&
      item.missing_quantity === 0 && item.needs_fix_quantity === 0 && !item.issued_assets?.length);
  const {
    acceptRow, setAcceptRow, dueRow, setDueRow, rejectRow, setRejectRow, cancelRow, setCancelRow, assignBoxRow, setAssignBoxRow, assignIssueRow, setAssignIssueRow,
    returnRow, setReturnRow, assignedContainerCode, needsContainerLabel, modalError, visit, openModal, closeModals, runAction,
    submitAssignIssue, editable, pending: actionPending,
  } = useQueueActions(makerspace);
  const [defaultLoanDays, setDefaultLoanDays] = useState(String(makerspace.default_loan_days ?? 7));
  const [showHistory, setShowHistory] = useState(false);
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search);
  const queue = (key: string, path: string, enabled = true) => ({
    key: [key, makerspace.id],
    path: `/admin/makerspace/${makerspace.id}/${path}`,
    enabled,
    search: debouncedSearch,
    resetKey: String(makerspace.id),
    retry: (failures: number, error: Error) => !isMissingQueuePage(error) && failures < 3,
  });

  const pending = usePaginatedQuery<HardwareRequest>(queue("pending", "pending-requests", showPending));
  const accepted = usePaginatedQuery<HardwareRequest>(queue("accepted", "accepted-requests", showReady));
  const active = usePaginatedQuery<HardwareRequest>(queue("active", "active-loans", showActiveLoans));
  const history = usePaginatedQuery<HardwareRequest>(queue("request-history", "request-history", showHistoryAccess && showHistory));

  useEffect(() => {
    setDefaultLoanDays(String(makerspace.default_loan_days ?? 7));
  }, [makerspace.default_loan_days, makerspace.id]);
  const submitReturnDue = (values: ReturnDueValues) => {
    if (canAccept && dueRow) void runAction(`/admin/requests/${dueRow.id}/return-due`, { return_due_at: values.returnDueAt ? new Date(values.returnDueAt).toISOString() : null }, values.returnDueAt ? "Due date saved." : "Due date cleared.", "Couldn't save the due date.");
  };
  const submitAccept = (acceptedQuantities: { item_id: number; quantity: number }[]) => {
    if (canAccept && acceptRow?.status === "pending_approval") void runAction(`/admin/requests/${acceptRow.id}/accept`, { accepted_quantities: acceptedQuantities }, `Request #${acceptRow.id} accepted.`, "Couldn't accept the request.");
  };
  const submitReject = (values: RejectRequestValues) => {
    if (canReject && rejectRow?.status === "pending_approval") void runAction(`/admin/requests/${rejectRow.id}/reject`, { reason: values.reason }, `Request #${rejectRow.id} rejected.`, "Couldn't reject the request.");
  };
  const openCancel = (row: HardwareRequest) => {
    if (canCancel(row)) openModal(setCancelRow, row);
  };
  const submitCancel = ({ reason }: { reason: string }) => {
    const clean = reason.trim();
    if (cancelRow && canCancel(cancelRow) && clean && clean.length <= 500) {
      void runAction(`/admin/requests/${cancelRow.id}/cancel`, { reason: clean }, `Request #${cancelRow.id} cancelled.`, "Couldn't cancel the request.");
    }
  };
  const submitReturn = (values: ReturnRequestValues) => {
    if (canReturnRequest && canUpload && returnRow) void runAction(`/admin/requests/${returnRow.id}/return`, { evidence_id: values.evidenceId, ...boxCapturePayload(values.boxCode, values.boxCapture), remark: values.remark,
      resolutions: values.resolutions.map((line) => line.assets && returnRow.assignment_revision !== undefined
        ? { ...line, assets: line.assets.map((asset) => ({ ...asset, capture_source: "list" })) }
        : line) }, `Return recorded for request #${returnRow.id}.`, "Couldn't record the return.");
  };
  const searching = debouncedSearch.trim().length > 0;
  const emptyText = (idle: string) => (searching ? `No requests match "${debouncedSearch.trim()}".` : idle);

  return (
    <Panel
      title="Requests"
      description={!guestOnly ? "Review requests, hand hardware over and take it back."
        // Describe only what this handover role can actually do.
        : canIssueRequest && canReturnRequest ? "Hand over accepted requests and take hardware back."
          : canIssueRequest ? "Hand over accepted requests." : canReturnRequest ? "Take hardware back from active loans."
            : canAssign ? "Assign containers to accepted requests." : "Review requests for this makerspace."}
    >
      <div className="grid gap-8">
        <Field label="Search requests" hideLabel className="max-w-xl">
          <SearchInput placeholder="Name, email, phone or purpose" value={search} onChange={(event) => setSearch(event.target.value)} onClear={() => setSearch("")} />
        </Field>
        {!showPending && !showReady && !showActiveLoans ? (
          <EmptyState title="No request queues for this role" description="Ask a Space Manager for review, issue or return access." />
        ) : null}
        {showPending ? (
          <QueueSection title="Pending review" query={pending} canViewAudit={canViewAudit} canViewEvidence={canViewEvidence} emptyDescription={emptyText("New requests from the public page land here.")}
            actions={(row) => <PendingActions row={row} disabled={actionPending} openModal={openModal} setAcceptRow={canAccept ? setAcceptRow : null} setRejectRow={canReject ? setRejectRow : null} />} />
        ) : null}
        {showReady ? (
        <QueueSection title="Ready for handover" query={accepted} canViewAudit={canViewAudit} canViewEvidence={canViewEvidence} emptyDescription={emptyText("Accepted requests wait here until someone hands them over.")}
          actions={(row) => <AcceptedActions row={row} disabled={actionPending} openModal={openModal} setAssignIssueRow={canIssueRequest ? setAssignIssueRow : null} setAssignBoxRow={canAssign ? setAssignBoxRow : null} canUpload={canUpload} setDueRow={canAccept ? setDueRow : null} onCancel={canCancel(row) ? () => openCancel(row) : null} />} />
        ) : null}
        {showActiveLoans ? (
          <QueueSection title="Active loans" query={active} canViewAudit={canViewAudit} canViewEvidence={canViewEvidence} emptyDescription={emptyText("Hardware that's out on loan shows up here.")}
            actions={(row) => <ActiveActions row={row} disabled={actionPending} openModal={openModal} setDueRow={canAccept ? setDueRow : null} setReturnRow={canReturnRequest ? setReturnRow : null} canUpload={canUpload} />} />
        ) : null}
        {showHistoryAccess ? (
        <QueueSection
          title="History"
          description={showHistory ? undefined : "Returned, rejected, cancelled and closed requests."}
          query={history}
          collapsed={!showHistory}
          canViewAudit={canViewAudit}
          canViewEvidence={canViewEvidence}
          emptyDescription={emptyText("Returned, rejected, cancelled and closed requests show up here.")}
          headingAction={<HistoryToggle show={showHistory} onToggle={() => setShowHistory((value) => !value)} />}
          actions={() => null}
        />
        ) : null}
      </div>
      <QueueFormEditContext.Provider value={editable}>
      <div onSubmitCapture={(event) => { if (!editable()) { event.preventDefault(); event.stopPropagation(); } }} onChangeCapture={(event) => { if (!editable()) event.stopPropagation(); }} onClickCapture={(event) => { if (!editable()) { event.preventDefault(); event.stopPropagation(); } }}>
      <AcceptRequestModal key={`AcceptRequestModal-${visit}`} row={acceptRow} open={Boolean(acceptRow)} pending={actionPending} error={modalError} onClose={closeModals} onSubmit={submitAccept} />
      <ReturnDueModal key={`ReturnDueModal-${visit}`} row={dueRow} defaultValue={dueRow?.return_due_at ? localDateTimeValue(dueRow.return_due_at) : localDateTimeValue(defaultDueDate(Number(defaultLoanDays) || 7).toISOString())} open={Boolean(dueRow)} pending={actionPending} error={modalError} onClose={closeModals} onSubmit={submitReturnDue} />
      <RejectRequestModal key={`RejectRequestModal-${visit}`} row={rejectRow} open={Boolean(rejectRow)} pending={actionPending} error={modalError} onClose={closeModals} onSubmit={submitReject} />
      <CancelRequestModal key={`CancelRequestModal-${visit}`} row={cancelRow} open={Boolean(cancelRow)} pending={actionPending} error={modalError} onClose={closeModals} onSubmit={submitCancel} />
      <AssignBoxModal key={`AssignBoxModal-${visit}`} row={assignBoxRow} open={Boolean(assignBoxRow)} pending={actionPending}
        error={modalError} onClose={closeModals} canEdit={editable} makerspaceId={makerspace.id}
        onSubmit={(capture) => { if (assignBoxRow) void runAction(`/admin/requests/${assignBoxRow.id}/assign-box`, capture, "Container assigned.", "Couldn't assign the container."); }} />
      <AssignIssueModal key={`AssignIssueModal-${visit}`} row={assignIssueRow} canAssignBox={canAssign} assignedContainerCode={assignedContainerCode} needsContainerLabel={needsContainerLabel} canEdit={editable} open={Boolean(assignIssueRow)} pending={actionPending} error={modalError} onClose={closeModals} onSubmit={submitAssignIssue} makerspaceId={makerspace.id} />
      <ReturnRequestModal key={`ReturnRequestModal-${visit}`} row={returnRow} open={Boolean(returnRow)} pending={actionPending} error={modalError} onClose={closeModals} onSubmit={submitReturn} makerspaceId={makerspace.id} canViewEvidence={canViewEvidence} />
      </div>
      </QueueFormEditContext.Provider>
    </Panel>
  );
}

function defaultDueDate(days: number) {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return date;
}

function localDateTimeValue(value: string) {
  const date = new Date(value);
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 16);
}
