import { useId, useState, type FormEvent, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button, Callout, Card, CardHeader, Dialog, ErrorText, Field, Pagination, Skeleton, Textarea, useToast } from "../../../components/ui";
import { moduleEnabled } from "../../../lib/modules";
import { usePaginatedQuery } from "../../../lib/usePaginatedQuery";
import { staffRequest, StructuredApiError } from "../../../lib/api";
import { invalidateAuditViews, invalidateInventoryViews } from "../queryInvalidation";
import { ProblemReportCard } from "./AccountabilityPanelProblemReport";
import { AnonymousTotals, OverdueList, RepeatOffendersTable, RestrictionsList } from "./AccountabilityPanelSections";
import type { AccountabilityResponse, ProblemReport, RestrictionTarget } from "./AccountabilityPanelTypes";
import { errorText, Panel, type Makerspace, useStaffGet } from "./shared";

function problemListUnavailable(error: unknown) {
  return error instanceof StructuredApiError && (error.status === 404 || error.status === 405);
}

// The analytics and operational triage endpoints each have their own scope.
export function AccountabilityPanel({ makerspace, isSuperadmin, canViewAudit = true, canTriage = true, canUploadEvidence = false }: { makerspace: Makerspace; isSuperadmin: boolean; canViewAudit?: boolean; canTriage?: boolean; canUploadEvidence?: boolean }) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const restrictionFormId = useId();
  const [restrictionTarget, setRestrictionTarget] = useState<RestrictionTarget | null>(null);
  const [restrictionReason, setRestrictionReason] = useState("");
  const reportsEnabled = moduleEnabled(makerspace.enabled_modules, "reports");
  const showAnalytics = canViewAudit && reportsEnabled;
  const problems = usePaginatedQuery<ProblemReport>({
    key: ["problem-reports", makerspace.id],
    path: `/admin/makerspace/${makerspace.id}/problem-reports`,
    enabled: canTriage,
    retry: (count, error) => count < 3 && !problemListUnavailable(error),
  });
  const legacyProblems = problemListUnavailable(problems.error);
  const report = useStaffGet<AccountabilityResponse>(["accountability", makerspace.id], `/admin/makerspace/${makerspace.id}/accountability`,
    showAnalytics);
  const useProblemList = canTriage && !legacyProblems;
  const data = showAnalytics ? report.data : undefined;
  const problemRows = useProblemList ? problems.results : data?.problem_reports ?? [];
  const anonymous = data?.anonymous_accountability;
  const hasAnonymous = Boolean(anonymous && anonymous.total_issues > 0);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["accountability", makerspace.id] });
  };
  const refreshAfterTriage = () => {
    refresh();
    if (problems.page > 1 && problems.results.length === 1) problems.setPage(problems.page - 1);
    void queryClient.invalidateQueries({ queryKey: ["problem-reports", makerspace.id] });
    invalidateInventoryViews(queryClient, makerspace.id, makerspace.slug);
    queryClient.invalidateQueries({ queryKey: ["needs-fix-shelf", makerspace.id] });
    void queryClient.invalidateQueries({ queryKey: ["request-timeline"] });
    void queryClient.invalidateQueries({ queryKey: ["chain-of-custody"] });
    void invalidateAuditViews(queryClient, makerspace.id);
  };
  const closeRestrictionDialog = () => {
    setRestrictionTarget(null);
    setRestrictionReason("");
  };
  const restrict = useMutation({
    mutationFn: ({ userId, reason }: { userId: number; reason: string; username: string }) =>
      staffRequest(`/admin/users/${userId}/restrict`, {
        method: "POST",
        body: JSON.stringify({ status: "restricted", reason }),
      }),
    // The dialog stays open until the server agrees, so a failure is shown where the
    // reason was typed instead of after the dialog has already gone.
    onSuccess: (_result, vars) => {
      closeRestrictionDialog();
      showToast(`${vars.username} is restricted.`, { tone: "success" });
      refresh();
    },
    onError: (error) => showToast(errorText(error, "Couldn't restrict requester."), { tone: "error" }),
  });
  const restore = useMutation({
    mutationFn: (target: RestrictionTarget) => staffRequest(`/admin/users/${target.requester_id}/restore-access`, { method: "POST" }),
    onSuccess: (_result, target) => {
      showToast(`Access restored for ${target.username}.`, { tone: "success" });
      refresh();
    },
    onError: (error) => showToast(errorText(error, "Couldn't restore access."), { tone: "error" }),
  });
  const openRestriction = (target: RestrictionTarget) => {
    restrict.reset();
    setRestrictionReason("");
    setRestrictionTarget(target);
  };
  const submitRestriction = (event: FormEvent) => {
    event.preventDefault();
    const reason = restrictionReason.trim();
    if (restrictionTarget && reason && !restrict.isPending) {
      restrict.mutate({ userId: restrictionTarget.requester_id, reason, username: restrictionTarget.username });
    }
  };

  return (
    <Panel title="Overdue & problems" description="Overdue loans, problem reports from returns, and who keeps damaging or losing hardware.">
      <div className="grid gap-5">
        {showAnalytics && report.error ? <Callout tone="danger" role="alert" title="Couldn't load accountability">{errorText(report.error, "Try again in a moment.")}</Callout> : null}
        {showAnalytics ? <Section title="Overdue loans" loading={report.isLoading}>
          {data ? <OverdueList rows={data.overdue} truncated={data.truncated.overdue} /> : null}
        </Section> : null}

        <Section title="Reported problems" description="Open problem reports from public returns." loading={useProblemList ? problems.isLoading : report.isLoading}>
          {useProblemList && problems.error ? <ErrorText message={errorText(problems.error, "Couldn't load problem reports.")} /> : null}
          {legacyProblems && !data && (!showAnalytics || report.error) ? <p className="text-body-ui text-ink-muted">Problem reports are unavailable in this makerspace.</p> : null}
          {(useProblemList ? problems.data : data) && !problemRows.length ? <p className="text-body-ui text-ink-muted">No open problem reports from public returns.</p> : null}
          {problemRows.length ? (
            <div className="grid gap-3">
              {problemRows.map((row) => (
                <ProblemReportCard key={row.id} row={row} makerspace={makerspace} canTriage={canTriage} canUploadEvidence={canUploadEvidence} onTriaged={refreshAfterTriage} />
              ))}
              {!useProblemList && data?.truncated.problem_reports ? <p className="text-caption text-ink-muted">Showing the oldest open reports only.</p> : null}
            </div>
          ) : null}
          {useProblemList && problems.data ? <Pagination page={problems.page} totalPages={problems.totalPages} onChange={problems.setPage}
            count={problems.count} pageSize={problems.pageSize} disabled={problems.isFetching} /> : null}
        </Section>

        {showAnalytics ? <><Section title="Repeat offenders" loading={report.isLoading}>
          {data ? (
            <div className="grid gap-3">
              {anonymous && hasAnonymous ? <AnonymousTotals anonymous={anonymous} /> : null}
              <RepeatOffendersTable
                rows={data.repeat_offenders}
                truncated={data.truncated.repeat_offenders}
                isSuperadmin={isSuperadmin}
                hasAnonymous={hasAnonymous}
                restorePending={restore.isPending}
                onRestrict={openRestriction}
                onRestore={(target) => restore.mutate(target)}
              />
            </div>
          ) : null}
        </Section>

        <Section title="Restricted requesters" loading={report.isLoading}>
          {data ? (
            <RestrictionsList rows={data.restrictions} isSuperadmin={isSuperadmin} restorePending={restore.isPending} onRestore={(target) => restore.mutate(target)} />
          ) : null}
          {restore.error ? <ErrorText message={errorText(restore.error, "Couldn't restore access.")} /> : null}
        </Section></> : null}
      </div>
      <Dialog
        open={restrictionTarget !== null}
        onClose={() => { if (!restrict.isPending) closeRestrictionDialog(); }}
        title={`Restrict ${restrictionTarget?.username ?? "requester"}?`}
        description="They won't be able to make new requests until access is restored."
        size="sm"
        footer={(
          <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
            <Button disabled={restrict.isPending} onClick={closeRestrictionDialog}>Cancel</Button>
            {/* Submit no-ops on a blank reason, so leaving it enabled renders a dead button that
                reports nothing. Disabling states the requirement instead of failing silently. */}
            <Button variant="danger" type="submit" form={restrictionFormId} loading={restrict.isPending} loadingLabel="Restricting…" disabled={!restrictionReason.trim()}>
              Restrict requester
            </Button>
          </div>
        )}
      >
        <form id={restrictionFormId} className="grid gap-3" onSubmit={submitRestriction}>
          <Field label="Reason for restriction" helperText="Shown to staff alongside the restriction.">
            <Textarea rows={4} required value={restrictionReason} onChange={(event) => setRestrictionReason(event.target.value)} />
          </Field>
          {restrict.error ? <ErrorText message={errorText(restrict.error, "Couldn't restrict requester.")} /> : null}
        </form>
      </Dialog>
    </Panel>
  );
}

function Section({ title, description, loading, children }: { title: string; description?: string; loading: boolean; children: ReactNode }) {
  return (
    <Card as="section">
      <CardHeader title={title} description={description} />
      {loading ? (
        <div className="grid gap-2" aria-busy="true">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : children}
    </Card>
  );
}
