import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button, Card, CardHeader, ErrorText, Field, Pagination, Textarea } from "../../components/ui";
import { MAX_HARDWARE_QR_BATCH } from "../../lib/hardwareQrBatch";
import { countedHandoutDraft } from "./directLoanIssueDraft";
import { getSessionGeneration } from "../../lib/apiSession";
import { useDirectLoanMutation } from "./useDirectLoanMutation";
import { usePaginatedQuery } from "../../lib/usePaginatedQuery";
import { DirectLoanBorrowerSearch } from "./DirectLoanBorrowerSearch";
import { fetchDirectLoanRoster } from "./directLoanRoster";
import { DirectLoanBorrower } from "./DirectLoanBorrower";
import { DirectLoanItems } from "./DirectLoanItems";
import { DirectLoanList, type DirectLoan } from "./DirectLoanList";
import { DirectLoanReturnModal, type DirectLoanResolution } from "./DirectLoanReturnModal";
import {
  DEFAULT_ISSUE_REMARK,
  FIRST_LINE,
  listResults,
  type ContainerResponse,
  type DirectLoanMember,
  type LineDraft,
  type ProductOption,
  type ScannedPayload,
} from "./DirectLoanTypes";
import { MemberClaimCodes } from "./MemberClaimCodes";
import { moduleEnabled } from "../../lib/modules";
import { EvidenceUpload } from "./panels/EvidenceUpload";
import { Panel, type Makerspace, useStaffGet } from "./panels/shared";

// Issuing needs ISSUE_DIRECT_LOAN and taking a handout back needs RETURN_REQUEST
// (`CanReturnDirectLoan`); the list takes either. A role holding only the first gets no
// Return; a return-only role gets the list and Return but no new-handout form.
type Loan = DirectLoan & { partial_return_supported?: boolean; matching_return_scan_required?: boolean };
type Access = { canIssue: boolean; canReturn: boolean; canViewEvidence: boolean };
export function DirectLoans({ makerspace, canIssue = true, canReturn = true, canViewEvidence = true }: { makerspace: Makerspace } & Partial<Access>) {
  return <DirectLoanVisit key={`${makerspace.id}:${getSessionGeneration()}:${canIssue}:${canReturn}:${canViewEvidence}`} makerspace={makerspace} access={{ canIssue, canReturn, canViewEvidence }} />;
}

function DirectLoanVisit({ makerspace, access }: { makerspace: Makerspace; access: Access }) {
  const canReturn = access.canReturn && access.canViewEvidence;
  const showIssue = access.canIssue && access.canViewEvidence;
  // Claim-code issuance has its own authorization and can work without evidence access.
  const showClaims = access.canIssue && moduleEnabled(makerspace.enabled_modules, "member_accounts");
  const client = useQueryClient();
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [borrowerPage, setBorrowerPage] = useState(1);
  const [selectedBorrower, setSelectedBorrower] = useState<DirectLoanMember>();
  const [borrowerId, setBorrowerId] = useState("");
  const [lineRows, setLineRows] = useState<LineDraft[]>([FIRST_LINE]);
  const [scanned, setScanned] = useState<ScannedPayload[]>([]);
  const [qrPayloads, setQrPayloads] = useState("");
  const [containerId, setContainerId] = useState("");
  const [issueEvidenceId, setIssueEvidenceId] = useState<number | null>(null);
  const [issueRemark, setIssueRemark] = useState(DEFAULT_ISSUE_REMARK);
  // Bumped to remount the photo upload and item picker (clearing their local state).
  const [formKey, setFormKey] = useState(0);
  const [returnVisit, setReturnVisit] = useState(0);
  const [returningLoan, setReturningLoan] = useState<Loan | null>(null);
  const [returnEvidenceId, setReturnEvidenceId] = useState<number | null>(null);
  const [returnNotes, setReturnNotes] = useState("");
  const [returnQrPayload, setReturnQrPayload] = useState("");

  const resetIssueForm = () => {
    setLineRows([FIRST_LINE]);
    setScanned([]);
    setQrPayloads("");
    setContainerId("");
    setIssueEvidenceId(null);
    setIssueRemark(DEFAULT_ISSUE_REMARK);
    setFormKey((key) => key + 1);
  };
  const resetReturnState = () => {
    setReturningLoan(null);
    setReturnEvidenceId(null);
    setReturnNotes("");
    setReturnQrPayload("");
  };
  const products = useStaffGet<{ results: ProductOption[] }>(["inventory-all", makerspace.id], `/admin/makerspace/${makerspace.id}/inventory?page_size=1000`, showIssue);
  // Fetch ALL containers (distinct cache key from the shared ["containers"] entry so a
  // truncated first page can't leak in): the dropdown + the scan membership check both
  // need the complete list, else a valid container past page one falsely reads as "not found".
  // The `containers` module guards that endpoint: without it there is nothing to pick.
  const containersOn = moduleEnabled(makerspace.enabled_modules, "containers");
  const containers = useStaffGet<ContainerResponse>(["containers-all", makerspace.id], `/admin/makerspace/${makerspace.id}/containers?page_size=1000`, containersOn && showIssue);
  const members = useQuery({
    queryKey: ["direct-loan-members", makerspace.id, "picker", borrowerPage, search],
    // An unfiltered roster refresh is shared with the walk-in creation flow.
    queryFn: (context) => fetchDirectLoanRoster(makerspace.id, borrowerPage, search, search ? context.signal : undefined),
    enabled: showIssue || showClaims,
  });
  const rosterPage = listResults(members.data);
  const borrowerCount = members.data?.count ?? rosterPage.length;
  const memberOptions = selectedBorrower && !rosterPage.some((member) => member.user_id === selectedBorrower.user_id)
    ? [selectedBorrower, ...rosterPage]
    : rosterPage;
  const containerOptions = listResults(containers.data);
  const activeProducts = (products.data?.results ?? []).filter((product) => !product.is_archived);
  const productById = new Map(activeProducts.map((product) => [product.id, product]));
  const loans = usePaginatedQuery<Loan>({
    key: ["direct-loans", makerspace.id],
    path: `/admin/makerspace/${makerspace.id}/direct-loans`,
    resetKey: String(makerspace.id),
  });

  const pastedQrPayloads = qrPayloads.split("\n").map((value) => value.trim()).filter(Boolean);
  const qrBatch = Array.from(new Set([...scanned.map((item) => item.payload), ...pastedQrPayloads]));
  const qrOverLimit = qrBatch.length > MAX_HARDWARE_QR_BATCH;
  const { items, errors: lineErrors } = countedHandoutDraft(lineRows, productById);
  const invalidLines = Object.keys(lineErrors).length > 0;
  // An individually tracked product picked in a manual line is never sent: its units are
  // handed out by scanning their QR codes. Say so instead of dropping the line silently.
  const unitTrackedLines = lineRows.filter((line) => productById.get(Number(line.productId))?.tracking_mode === "individual");
  const hasIssueContent = items.length > 0 || qrBatch.length > 0 || Boolean(containerId);

  const issue = useDirectLoanMutation(`issue:${makerspace.id}:${formKey}`, makerspace, "Handout issued.", "Couldn't issue the handout.", resetIssueForm);
  const returnLoan = useDirectLoanMutation(`return:${makerspace.id}:${returningLoan?.id}:${returnVisit}`, makerspace, "Return recorded.", "Couldn't record the return.", resetReturnState);
  const submitIssue = () => {
    if (!canIssue || !issue.editable()) return;
    issue.submit(`/admin/makerspace/${makerspace.id}/direct-loans`, {
      borrower_id: Number(borrowerId), evidence_id: issueEvidenceId, remark: issueRemark.trim(),
      container_id: containerId ? Number(containerId) : null,
      qr_payloads: qrBatch,
      items,
    });
  };
  const canIssue = showIssue && !invalidLines && !qrOverLimit && Boolean(borrowerId) && hasIssueContent && issueEvidenceId !== null && !issue.isPending;

  const openReturnModal = (loan: Loan) => {
    if (!returnLoan.editable()) return;
    returnLoan.cancel();
    setReturnVisit((value) => value + 1);
    resetReturnState();
    setReturningLoan(loan);
  };
  const closeReturnModal = () => {
    if (!returnLoan.editable()) return;
    returnLoan.cancel();
    setReturnVisit((value) => value + 1);
    resetReturnState();
  };
  const submitReturn = (resolutions: DirectLoanResolution[], partial?: true) => {
    if (!canReturn || !returnLoan.editable() || !returningLoan || returnEvidenceId === null || !returnNotes.trim()) return;
    const scanRequired = partial
      ? returningLoan.matching_return_scan_required ?? returningLoan.return_scan_required
      : returningLoan.return_scan_required;
    if ((partial && !returningLoan.partial_return_supported) || (scanRequired && !returnQrPayload.trim())) return;
    returnLoan.submit(`/admin/direct-loans/${returningLoan.id}/return`, {
      evidence_id: returnEvidenceId, notes: returnNotes.trim(), qr_payload: !partial || scanRequired ? returnQrPayload.trim() : "", resolutions,
      ...(partial ? { allow_partial: true } : {}),
    });
  };
  const membershipOn = moduleEnabled(makerspace.enabled_modules, "membership");
  const rosterControls = {
    value: searchInput, count: borrowerCount, page: borrowerPage, disabled: issue.isPending,
    onChange: setSearchInput,
    onSearch: () => {
      if (!issue.editable()) return;
      setSearch(searchInput.trim());
      setBorrowerPage(1);
    },
    onPage: (page: number) => { if (issue.editable()) setBorrowerPage(page); },
  };
  const missing = [
    !borrowerId ? (membershipOn ? "choose the borrowing member" : "choose the borrower") : null,
    !hasIssueContent ? `add at least one item${containersOn ? ", QR code or container" : " or QR code"}` : null,
    issueEvidenceId === null ? "upload an issue photo" : null,
    invalidLines ? "correct the item quantities" : null,
    qrOverLimit ? `use no more than ${MAX_HARDWARE_QR_BATCH} QR codes` : null,
  ].filter(Boolean);

  return (
    <Panel title="Direct handout" description={access.canIssue ? `Lend tools to ${membershipOn ? "a member" : "someone"} at the desk, with a photo of what went out.` : "Take back tools lent from the desk."}>
      <div className="grid gap-8">
        {!access.canViewEvidence && (access.canIssue || access.canReturn) ? (
          <p className="text-body-ui text-ink-muted">Uploading an evidence photo requires evidence access. Ask a Space Manager for that permission.</p>
        ) : null}
        {showIssue ? <Card as="section" padding="lg" className="grid gap-6">
          <CardHeader className="mb-0" title="New handout" description={`Every handout needs ${membershipOn ? "a member" : "a borrower"}, what's going out and an issue photo.`} />
          <DirectLoanBorrowerSearch label="Search people" {...rosterControls} />
          <DirectLoanBorrower
            key={`borrower-${formKey}`}
            disabled={issue.isPending}
            canEdit={issue.editable}
            makerspaceId={makerspace.id}
            members={memberOptions}
            loading={members.isLoading}
            error={members.error}
            borrowerId={borrowerId}
            onBorrowerChange={(id) => {
              if (!issue.editable()) return;
              setSelectedBorrower(memberOptions.find((member) => String(member.user_id) === id)
                ?? client.getQueryData<DirectLoanMember>(["direct-loan-members", makerspace.id, "person", Number(id)]));
              setBorrowerId(id);
            }}
            membershipOn={membershipOn}
          />
          <DirectLoanItems
            key={`items-${formKey}`}
            disabled={issue.isPending}
            canEdit={issue.editable}
            products={activeProducts}
            productsLoading={products.isLoading}
            containers={containersOn ? containerOptions : null}
            containersLoading={containers.isLoading}
            containerId={containerId}
            onContainerChange={(id) => { if (issue.editable()) setContainerId(id); }}
            lineErrors={lineErrors}
            lines={lineRows}
            setLines={(value) => { if (issue.editable()) setLineRows(value); }}
            scanned={scanned}
            setScanned={(value) => { if (issue.editable()) setScanned(value); }}
            qrPayloads={qrPayloads}
            onQrPayloadsChange={(value) => { if (issue.editable()) setQrPayloads(value); }}
          />
          <div className="grid gap-4 md:grid-cols-2">
            <EvidenceUpload key={formKey} makerspaceId={makerspace.id} evidenceType="issue" label="Issue photo" disabled={issue.isPending} onUploaded={(id) => { if (issue.editable()) setIssueEvidenceId(id); }} />
            <Field label="Issue remark">
              <Textarea rows={3} value={issueRemark} disabled={issue.isPending} onChange={(event) => { if (issue.editable()) setIssueRemark(event.target.value); }} />
            </Field>
          </div>
          {unitTrackedLines.length ? (
            <p className="text-body-ui text-warning-fg" role="status">
              {unitTrackedLines.map((line) => productById.get(Number(line.productId))?.name).join(", ")}
              {unitTrackedLines.length === 1 ? " is" : " are"} tracked per unit and won't be issued from the item list: scan the unit's QR to add an individually tracked item.
            </p>
          ) : null}
          <ErrorText message={issue.error?.message} />
          <ErrorText message={products.error?.message} />
          <ErrorText message={containers.error?.message} />
          <div className="flex flex-col gap-3 border-t border-line pt-5 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-body-ui text-ink-muted" aria-live="polite">
              {missing.length ? `Before issuing: ${missing.join(", ")}.` : "Ready to issue."}
            </p>
            <Button variant="primary" disabled={!canIssue} loading={issue.isPending} loadingLabel="Issuing…" onClick={submitIssue}>
              Issue direct handout
            </Button>
          </div>
        </Card> : null}
        <div className="grid gap-3">
          <DirectLoanList loans={loans.results} loading={loans.isLoading} error={loans.error} onRetry={() => void loans.refetch()} onReturn={canReturn ? openReturnModal : undefined} canIssue={showIssue} canViewEvidence={access.canViewEvidence} />
          {!loans.error ? <Pagination page={loans.page} totalPages={loans.totalPages} onChange={loans.setPage} count={loans.count} pageSize={loans.pageSize} /> : null}
        </div>
        {showClaims ? (
          <div className="grid gap-3">
            <DirectLoanBorrowerSearch label="Search walk-ins for claim codes" {...rosterControls} />
            {!showIssue ? <ErrorText message={members.error?.message} /> : null}
            <MemberClaimCodes key={`${search}:${borrowerPage}`} makerspaceId={makerspace.id} members={rosterPage} membershipOn={membershipOn} />
          </div>
        ) : null}
      </div>
      <DirectLoanReturnModal
        key={returnVisit}
        canEdit={returnLoan.editable}
        loan={returningLoan}
        makerspaceId={makerspace.id}
        evidenceId={returnEvidenceId}
        notes={returnNotes}
        qrPayload={returnQrPayload}
        pending={returnLoan.isPending}
        error={returnLoan.error?.message ?? ""}
        onEvidenceUploaded={(id) => { if (returnLoan.editable()) setReturnEvidenceId(id); }}
        onNotesChange={(value) => { if (returnLoan.editable()) setReturnNotes(value); }}
        onQrPayloadChange={(value) => { if (returnLoan.editable()) setReturnQrPayload(value); }}
        onCancel={closeReturnModal}
        onSubmit={submitReturn}
      />
    </Panel>
  );
}
