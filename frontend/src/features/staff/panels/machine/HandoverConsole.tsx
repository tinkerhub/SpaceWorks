import { useMutation, useQueryClient } from "@tanstack/react-query";

import type { MachineServiceRequest } from "../../../../generated/api";
import { Button, Chip, EmptyState, PageHeader, SkeletonRows, Table, TBody, TD, TH, THead, TR } from "../../../../components/ui";
import { staffRequest } from "../../../../lib/api";
import { useMediaQuery } from "../../../../lib/useMediaQuery";
import { formatMoney, invalidatePaymentViews } from "../../paymentsApi";
import { invalidateMachineServiceViews } from "../../queryInvalidation";
import { useStaffGet } from "../shared";
import { useNotify, When } from "./machineUi";
import { paymentTone, showPaymentChip } from "./ServiceQueue";
import { useConsoleModule } from "./useConsoleModule";
import { paymentState } from "./servicePaymentState";

/**
 * Front-desk handover of finished machine jobs.
 *
 * Deliberately not a slimmed-down MachineServiceConsole. That one is the machine
 * lifecycle -- queues, pools, manual usage, accept/start/complete -- and the whole reason
 * `collect_service_request` exists is that handing a member their finished print should
 * not require any of it. So this asks only what is waiting and offers the two narrow
 * desk actions: settle a manual debt, then hand the finished job over.
 *
 * The backend narrows a collect-only actor's queryset to completed jobs by itself, so the
 * `status=completed` filter here is what a *manager* sees too rather than a client-side
 * permission check. Nothing on this screen is trusted to enforce anything.
 */

type HandoverJob = MachineServiceRequest;
const canHandOver = (row: HandoverJob) => row.status === "completed" && row.can_collect !== false;

type Props = { makerspaceId: number; enabled: boolean };

export function HandoverConsole({ makerspaceId, enabled }: Props) {
  const queryClient = useQueryClient();
  const notify = useNotify();
  const queryKey = ["machine-service-handover", makerspaceId];
  const paymentsOn = useConsoleModule(makerspaceId, "payments");
  const waiting = useStaffGet<HandoverJob[]>(
    queryKey,
    `/admin/makerspaces/${makerspaceId}/machine-service/requests?status=completed`,
    enabled,
  );
  // Invalidate rather than filter locally: collecting is the one thing that removes a row
  // from this list, and a refetch also picks up jobs finished since the page loaded. The
  // per-type service queues on the Machines tab show the same jobs, so they refresh too --
  // otherwise a job handed over here still offers Collect there until a reload.
  // The shared helper also refreshes the dashboard's "Ready to collect" tile.
  const refresh = () => Promise.all([
    queryClient.invalidateQueries({ queryKey }),
    invalidateMachineServiceViews(queryClient, makerspaceId),
  ]);
  const collect = useMutation({
    mutationFn: (row: HandoverJob) => {
      if (!canHandOver(row)) throw new Error("This job is no longer available for handover.");
      return staffRequest(`/admin/machine-service/requests/${row.id}/collect`, { method: "POST", body: "{}" });
    },
    onSuccess: async (_result, row) => {
      notify.success(`${row.title} handed over`);
      await refresh();
    },
    onError: () => notify.failure("Couldn't mark that job collected. It may have been handed over already."),
  });
  const recordPayment = useMutation({
    mutationFn: (row: HandoverJob) => {
      if (row.can_record_payment === false) throw new Error("Payment settlement access is required.");
      return staffRequest(`/admin/machine-service/requests/${row.id}/record-manual-payment`, {
        method: "POST",
        body: "{}",
      });
    },
    onSuccess: async (_result, row) => {
      notify.success(`Payment recorded for ${row.title}`);
      invalidatePaymentViews(queryClient, makerspaceId);
      await refresh();
    },
    // The server's reason, not a guess: a handout-only desk role is refused 403 here.
    onError: (error) => notify.failure("Couldn't record that payment.", error),
  });

  // The desk often works from a phone: below sm each job is a card with its actions under it.
  const phone = useMediaQuery("(max-width: 639.98px)");

  if (!enabled) return null;

  const rows = waiting.isError ? [] : waiting.data ?? [];
  // The Payment column only when a charge can exist, or one already does.
  const showPayment = paymentsOn || rows.some((row) => showPaymentChip(row, false));
  const jobSummary = (row: MachineServiceRequest) => {
    const machineName = row.assigned_machine?.name ?? row.machine?.name;
    return (
      <>
        <p className="font-semibold text-ink">{row.title}</p>
        <p className="text-caption text-ink-muted">
          {row.requester_name || row.requester?.username || "Unknown requester"}
          {machineName ? ` · ${machineName}` : ""}
        </p>
      </>
    );
  };
  // Both actions, never either/or. Settlement carries Payment's own authority, so a
  // handout-only desk role may mark a job collected but is refused 403 on recording cash.
  // Hiding "Hand over" behind a pending payment stranded exactly that role until another
  // staff member settled.
  const jobActions = (row: HandoverJob, justify: "start" | "end") => {
    const manualPayment =
      row.can_record_payment !== false && row.status === "completed" && row.payment?.status === "pending"
        ? row.payment
        : null;
    const busy = (collect.isPending && collect.variables?.id === row.id) || (recordPayment.isPending && recordPayment.variables?.id === row.id);
    return (
      <div className={justify === "end" ? "flex flex-wrap items-center justify-end gap-2" : "flex flex-wrap items-center gap-2"}>
        {manualPayment ? (
          <Button size="sm" disabled={busy} loading={recordPayment.isPending && recordPayment.variables?.id === row.id} onClick={() => recordPayment.mutate(row)}>
            Record payment · {formatMoney(manualPayment.amount, manualPayment.currency)}
          </Button>
        ) : null}
        {canHandOver(row) ? (
          <Button size="sm" disabled={busy} loading={collect.isPending && collect.variables?.id === row.id} onClick={() => collect.mutate(row)}>
            Hand over
          </Button>
        ) : null}
      </div>
    );
  };

  return (
    <section className="grid min-w-0 gap-6">
      <PageHeader title="Awaiting collection" description={showPayment ? "Finished jobs waiting at the desk. Settle anything owed, then hand the job over." : "Finished jobs waiting at the desk, ready to hand over."} />

      {waiting.isError ? (
        <div className="grid gap-2">
          <EmptyState tone="error" title="Couldn't load finished jobs." description={waiting.error.message} />
          <Button size="sm" className="justify-self-start" onClick={() => void waiting.refetch()}>Retry loading finished jobs</Button>
        </div>
      ) : null}
      {!waiting.isLoading && !waiting.isError && rows.length === 0 ? (
        <EmptyState title="Nothing is waiting to be handed over." description="Jobs appear here as soon as they are marked complete." />
      ) : null}

      {(waiting.isLoading || rows.length > 0) && phone ? (
        waiting.isLoading ? <p className="rounded-lg border border-line bg-canvas p-4 text-body-ui text-ink-muted" aria-busy="true">Loading finished jobs…</p> : (
          <ul aria-label="Jobs awaiting collection" className="grid gap-3">
            {rows.map((row) => (
              <li key={row.id} className="grid min-w-0 gap-3 rounded-lg border border-line bg-canvas p-4 [overflow-wrap:anywhere]">
                <div className="min-w-0">{jobSummary(row)}</div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-body-ui">
                  <span className="text-ink-muted">Finished</span>
                  <span className="text-ink-secondary">{row.completed_at ? <When value={row.completed_at} /> : "—"}</span>
                  {showPayment ? <Chip size="sm" tone={paymentTone(row)}>Payment {paymentState(row)}</Chip> : null}
                </div>
                <div className="border-t border-line pt-3">{jobActions(row, "start")}</div>
              </li>
            ))}
          </ul>
        )
      ) : waiting.isLoading || rows.length > 0 ? (
        <Table label="Jobs awaiting collection">
          <THead>
            <tr><TH>Job</TH><TH>Finished</TH>{showPayment ? <TH>Payment</TH> : null}<TH><span className="sr-only">Actions</span></TH></tr>
          </THead>
          <TBody>
            {waiting.isLoading ? <SkeletonRows rows={3} cols={showPayment ? 4 : 3} /> : null}
            {rows.map((row) => (
              <TR key={row.id}>
                <TD className="min-w-48">{jobSummary(row)}</TD>
                <TD className="whitespace-nowrap text-ink-secondary">{row.completed_at ? <When value={row.completed_at} /> : "—"}</TD>
                {showPayment ? <TD><Chip size="sm" tone={paymentTone(row)}>Payment {paymentState(row)}</Chip></TD> : null}
                <TD>{jobActions(row, "end")}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      ) : null}

      {collect.isError ? (
        <p className="text-caption text-danger-fg" role="alert">
          Couldn't mark that job collected. It may have been handed over already.
        </p>
      ) : null}
      {recordPayment.isError ? (
        <p className="text-caption text-danger-fg" role="alert">
          Couldn't record that payment. {recordPayment.error?.message}
        </p>
      ) : null}
    </section>
  );
}
