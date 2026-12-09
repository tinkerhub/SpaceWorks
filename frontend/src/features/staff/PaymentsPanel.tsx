import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  BulkActionToolbar,
  Button,
  Callout,
  ConfirmDialog,
  DataTable,
  Dropdown,
  Field,
  Pagination,
  StatusChip,
  useToast,
  type DataTableColumn,
} from "../../components/ui";
import { StructuredApiError } from "../../lib/api";
import { usePaginatedQuery } from "../../lib/usePaginatedQuery";
import {
  PAYMENT_STATUSES,
  PAYMENT_SUBJECTS,
  REFUND_OWED_FILTER,
  canReconcilePayment,
  formatMoney,
  invalidatePaymentViews,
  markPaymentRefunded,
  paymentListKey,
  paymentListPath,
  paymentStatusLabel,
  paymentStatusTone,
  reconcilePayment,
  refundLabel,
  type PaymentRow,
} from "./paymentsApi";
import { Panel, errorText } from "./panels/shared";
import { formatDateTime } from "../../lib/format";

type Action = "mark-offline" | "waive";
type Run = { action: Action; ids: number[]; bulk: boolean };

export function PaymentsPanel({ makerspaceId }: { makerspaceId: number }) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [status, setStatus] = useState("pending");
  const [subject, setSubject] = useState("");
  const [selected, setSelected] = useState<number[]>([]);
  const [conflict, setConflict] = useState("");
  const [waiving, setWaiving] = useState<Omit<Run, "action"> | null>(null);
  // Server-paginated (24 per page). The key prefix stays ["payments", id, ...] so
  // `invalidatePaymentViews` still reaches every page; a filter change resets to page 1.
  const payments = usePaginatedQuery<PaymentRow>({
    key: [...paymentListKey(makerspaceId, status, subject)],
    path: paymentListPath(makerspaceId, status, subject),
    resetKey: `${makerspaceId}:${status}:${subject}`,
  });
  const pendingIds = new Set(payments.isPlaceholderData ? [] : payments.results
    .filter((row) => row.status === "pending" && canReconcilePayment(row)).map((row) => row.id));
  const eligibleSelection = selected.filter((id) => pendingIds.has(id));
  const refund = useMutation({
    mutationFn: ({ row, receipt }: { row: PaymentRow; receipt: "regular" | "late" }) =>
      markPaymentRefunded(makerspaceId, row.id, receipt),
    onSuccess: () => {
      invalidatePaymentViews(queryClient, makerspaceId);
      queryClient.invalidateQueries({ queryKey: ["event"] });
      showToast("Refund recorded", { tone: "success" });
    },
    onError: (error) => showToast(errorText(error, "Couldn't record the refund"), { tone: "error" }),
  });
  const mutation = useMutation({
    mutationFn: ({ action, ids, bulk }: Run) => reconcilePayment(makerspaceId, action, ids, bulk),
    onSuccess: (_data, { action, ids }) => {
      setConflict("");
      setSelected([]);
      invalidatePaymentViews(queryClient, makerspaceId);
      // Rows here can be any event's registration; event rosters are keyed by event id.
      queryClient.invalidateQueries({ queryKey: ["event"] });
      const count = ids.length === 1 ? "Payment" : `${ids.length} payments`;
      showToast(action === "waive" ? `${count} waived` : `${count} marked as paid offline`, { tone: "success" });
    },
    onError: (error) => {
      if (error instanceof StructuredApiError && error.status === 409) {
        setConflict(error.message || "This payment was already reconciled.");
        void payments.refetch();
      }
      showToast(errorText(error, "Couldn't update the payment"), { tone: "error" });
    },
    onSettled: () => setWaiving(null),
  });
  const run = (action: Action, ids: number[], bulk: boolean) => {
    const eligibleIds = ids.filter((id) => pendingIds.has(id));
    if (!eligibleIds.length) return;
    setConflict("");
    mutation.mutate({ action, ids: eligibleIds, bulk });
  };
  const columns: DataTableColumn<PaymentRow>[] = [
    {
      key: "selection", header: <span className="sr-only">Select payment</span>, phone: "lead",
      render: (row) => (
        <label className="-m-3.5 inline-flex p-3.5">
          <input type="checkbox" className="size-4 accent-accent-ink" aria-label={`Select row ${row.id}`}
            checked={eligibleSelection.includes(row.id)} disabled={!pendingIds.has(row.id) || mutation.isPending}
            onChange={(event) => setSelected(event.target.checked
              ? [...eligibleSelection, row.id] : eligibleSelection.filter((id) => id !== row.id))} />
        </label>
      ),
    },
    { key: "subject_label", header: "Subject", sortable: true },
    { key: "subject_type", header: "Type", render: (row) => labelFor(PAYMENT_SUBJECTS, row.subject_type) },
    {
      key: "status",
      header: "Status",
      phone: "status",
      render: (row) => (
        <div className="flex flex-wrap gap-1">
          <StatusChip tone={paymentStatusTone(row.status)} size="sm">{paymentStatusLabel(row.status)}</StatusChip>
          {lateRefundOwed(row) ? <StatusChip tone="warning" size="sm">Online refund owed</StatusChip> : null}
          {refundLabel(row) ? <StatusChip tone={row.refunded_at ? "neutral" : "warning"} size="sm">{refundLabel(row)}</StatusChip> : null}
        </div>
      ),
    },
    { key: "amount", header: "Amount", render: (row) => formatMoney(row.amount, row.currency), className: "font-semibold tabular-nums" },
    { key: "created_at", header: "Created", render: (row) => formatDateTime(row.created_at) },
    {
      key: "actions",
      header: <span className="sr-only">Actions</span>,
      // Only a pending charge can be reconciled; the server answers 409 for every other
      // status, so a settled or canceled row offers no buttons that cannot succeed. A
      // settled charge whose booking/registration was cancelled offers "Mark refunded".
      render: (row) => !canReconcilePayment(row) || payments.isPlaceholderData ? null
        : lateRefundOwed(row) || regularRefundOwed(row) ? (
        <div className="flex flex-wrap justify-end gap-2">
          {regularRefundOwed(row) ? <Button size="sm" variant="secondary" disabled={refund.isPending}
            onClick={() => refund.mutate({ row, receipt: "regular" })}>Mark refunded</Button> : null}
          {lateRefundOwed(row) ? <Button size="sm" variant="secondary" disabled={refund.isPending}
            onClick={() => refund.mutate({ row, receipt: "late" })}>Mark online receipt refunded</Button> : null}
        </div>
      ) : row.status !== "pending" ? null : (
        <div className="flex flex-wrap justify-end gap-2">
          <Button size="sm" variant="secondary" disabled={mutation.isPending} onClick={() => run("mark-offline", [row.id], false)}>
            Mark offline
          </Button>
          <Button size="sm" variant="secondary" disabled={mutation.isPending} onClick={() => setWaiving({ ids: [row.id], bulk: false })}>
            Waive…
          </Button>
        </div>
      ),
    },
  ];
  const waiveCount = waiving?.ids.length ?? 0;

  return (
    <Panel title="Payments" description="Settle payments taken outside the app, waive what nobody needs to pay, and record refunds owed on cancelled bookings and registrations.">
      <div className="grid gap-4">
        <div className="grid gap-3 sm:grid-cols-[minmax(0,220px)_minmax(0,220px)]">
          <Field label="Status">
            <Dropdown value={status} onChange={(event) => { setStatus(event.target.value); setSelected([]); }}>
              <option value="">All statuses</option>
              {PAYMENT_STATUSES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              <option value={REFUND_OWED_FILTER}>Refund owed</option>
            </Dropdown>
          </Field>
          <Field label="Subject">
            <Dropdown value={subject} onChange={(event) => { setSubject(event.target.value); setSelected([]); }}>
              <option value="">All subjects</option>
              {PAYMENT_SUBJECTS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Dropdown>
          </Field>
        </div>
        {pendingIds.size > 0 ? (
          <div><Button variant="quiet" size="sm" disabled={mutation.isPending || eligibleSelection.length === pendingIds.size} onClick={() => setSelected([...pendingIds])}>Select all eligible payments</Button></div>
        ) : null}
        <BulkActionToolbar
          selectedCount={eligibleSelection.length}
          onClear={() => setSelected([])}
          actions={(
            <>
              <Button size="sm" variant="secondary" disabled={mutation.isPending} onClick={() => run("mark-offline", eligibleSelection, true)}>Mark offline</Button>
              <Button size="sm" variant="secondary" disabled={mutation.isPending} onClick={() => setWaiving({ ids: eligibleSelection, bulk: true })}>Waive…</Button>
            </>
          )}
        />
        {conflict ? <Callout tone="danger" role="alert">{conflict}</Callout> : null}
        {payments.error && !payments.data ? <Callout tone="danger" title="Couldn't load payments">{payments.error.message}</Callout> : null}
        {mutation.error && !conflict ? <Callout tone="danger" role="alert">{mutation.error.message}</Callout> : null}
        <DataTable
          columns={columns}
          data={payments.results}
          loading={payments.isLoading}
          skeletonCols={7}
          emptyTitle="No matching payments"
          emptyDescription={status || subject ? "Try another status or subject." : "Payments appear here when someone books, registers or pays dues."}
        />
        <Pagination page={payments.page} totalPages={payments.totalPages} onChange={(page) => { payments.setPage(page); setSelected([]); }} count={payments.count} pageSize={payments.pageSize} disabled={payments.isFetching} />
      </div>
      <ConfirmDialog
        open={waiving !== null && (mutation.isPending || waiving.ids.every((id) => pendingIds.has(id)))}
        title={waiveCount === 1 ? "Waive this payment?" : `Waive ${waiveCount} payments?`}
        message="Waived payments close and nobody is asked to pay them."
        confirmLabel={waiveCount === 1 ? "Waive payment" : "Waive payments"}
        pending={mutation.isPending}
        onConfirm={() => { if (waiving) run("waive", waiving.ids, waiving.bulk); }}
        onCancel={() => setWaiving(null)}
      />
    </Panel>
  );
}

function lateRefundOwed(row: PaymentRow) {
  return Boolean(row.late_refund_due_at && !row.late_refunded_at);
}

function regularRefundOwed(row: PaymentRow) {
  return Boolean(row.refund_due_at && !row.refunded_at);
}

function labelFor(options: readonly (readonly [string, string])[], value: string) {
  return options.find(([key]) => key === value)?.[1] ?? value.replace(/_/g, " ");
}
