import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import {
  Button, Callout, DetailDrawer, Dialog, Dropdown, EmptyState, ErrorText, Field, Input, Pagination, SkeletonRows,
  Table, TBody, TD, TH, THead, TR, useToast,
} from "../../../components/ui";
import { staffRequest } from "../../../lib/api";
import { useMediaQuery } from "../../../lib/useMediaQuery";
import { usePaginatedQuery } from "../../../lib/usePaginatedQuery";
import { errorText, Panel, StatusWord, type Makerspace, useStaffGet } from "./shared";
import { CountSection, type ContainerOption, type SkippedLine, type StocktakeRow } from "./StocktakeCountSection";
import { StocktakeApplyConfirm } from "./StocktakeApplyConfirm";
import { invalidateInventoryViews } from "../queryInvalidation";

// can_approve / can_apply are computed by the server for the signed-in user (manage_makerspace;
// the person who completed the count may approve it too), so the buttons match what the API accepts.
const COLUMNS = ["ID", "Status", "Notes", "Container", ""];

// Shown where Approve/Apply is missing, so a counter knows why rather than hunting for a button.
const REVIEW_HINT = "Approval needs a Space Manager";

const ACTION_TOAST: Record<string, [string, string]> = {
  complete: ["Count completed", "Couldn't complete the count"],
  approve: ["Stocktake approved", "Couldn't approve the stocktake"],
  "apply-adjustments": ["Adjustments applied", "Couldn't apply the adjustments"],
};

export function StocktakePanel({ makerspace }: { makerspace: Makerspace }) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [openId, setOpenId] = useState<number | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [createNotes, setCreateNotes] = useState("Cycle count");
  const [createContainerId, setCreateContainerId] = useState("");
  // Apply skips lines whose item changed since the count; the list only comes back on the
  // apply response (and in the audit log), so it is kept here after the list refetches.
  const [skipped, setSkipped] = useState<{ id: number; lines: SkippedLine[]; remainsApproved: boolean } | null>(null);
  const [applyTarget, setApplyTarget] = useState<StocktakeRow | null>(null);
  // Below sm each stocktake is a card with its actions under it (QueuesList pattern).
  const phone = useMediaQuery("(max-width: 639.98px)");
  const stocktakes = usePaginatedQuery<StocktakeRow>({
    key: ["stocktakes", makerspace.id],
    path: `/admin/makerspace/${makerspace.id}/stocktakes`,
    resetKey: String(makerspace.id),
  });
  const containers = useStaffGet<{ results: ContainerOption[] }>(["stocktake-containers", makerspace.id], `/admin/makerspace/${makerspace.id}/containers?page_size=1000`);
  const containerName = (id: number) => containers.data?.results.find((container) => container.id === id)?.label ?? `Container #${id}`;
  const create = useMutation({
    mutationFn: () =>
      staffRequest(`/admin/makerspace/${makerspace.id}/stocktakes`, {
        method: "POST",
        body: JSON.stringify({ notes: createNotes, container_id: createContainerId ? Number(createContainerId) : null }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["stocktakes", makerspace.id] });
      setCreateOpen(false);
      showToast("Stocktake started", { tone: "success" });
    },
    onError: (error) => showToast(errorText(error, "Couldn't start the stocktake"), { tone: "error" }),
  });
  const action = useMutation({
    mutationFn: (path: string) => staffRequest<StocktakeRow & { skipped_lines?: SkippedLine[] }>(
      path.endsWith("/apply-adjustments") ? `${path}?result_version=2` : path,
      { method: "POST", body: JSON.stringify({}) },
    ),
    onSuccess: (data, path) => {
      queryClient.invalidateQueries({ queryKey: ["stocktakes", makerspace.id] });
      // The detail (status, lines) changes on every transition, not just on a new count.
      queryClient.invalidateQueries({ queryKey: ["stocktake-detail"] });
      // Submitting, approving and applying all move the "awaiting approval" tile.
      queryClient.invalidateQueries({ queryKey: ["dashboard", makerspace.id] });
      if (path.endsWith("/apply-adjustments")) {
        setApplyTarget(null);
        if (data?.status !== "approved") invalidateInventoryViews(queryClient, makerspace.id, makerspace.slug);
        const lines = data?.skipped_lines ?? [];
        setSkipped(lines.length ? { id: data.id, lines, remainsApproved: data.status === "approved" } : null);
        if (lines.length) {
          const outcome = data.status === "approved" ? "No adjustments applied" : "Adjustments applied";
          showToast(`${outcome}; ${lines.length} ${lines.length === 1 ? "line was" : "lines were"} skipped`, { tone: "warning" });
          return;
        }
      }
      showToast(ACTION_TOAST[path.split("/").pop() ?? ""]?.[0] ?? "Stocktake updated", { tone: "success" });
    },
    onError: (error, path) => showToast(errorText(error, ACTION_TOAST[path.split("/").pop() ?? ""]?.[1] ?? "Couldn't update the stocktake"), { tone: "error" }),
  });
  const actionError = action.error instanceof Error ? action.error.message : undefined;
  const rows = stocktakes.results;
  const statusWord = (row: StocktakeRow) => <StatusWord status={row.status} tone={row.status === "approved" ? "success" : row.status === "counting" ? "info" : undefined} />;
  const rowActions = (row: StocktakeRow) => (
    <>
      {canCount(row.status) ? <Button size="sm" onClick={() => setOpenId(row.id)}>Count items</Button> : null}
      {row.status === "counting" ? (
        <Button size="sm" disabled={action.isPending} onClick={() => action.mutate(`/admin/stocktakes/${row.id}/complete`)}>Complete</Button>
      ) : null}
      {row.can_approve ? (
        <Button size="sm" variant="success" disabled={action.isPending} onClick={() => action.mutate(`/admin/stocktakes/${row.id}/approve`)}>Approve</Button>
      ) : null}
      {row.can_apply ? (
        <Button size="sm" variant="success" disabled={action.isPending} onClick={() => { action.reset(); setApplyTarget(row); }}>Apply</Button>
      ) : null}
      {awaitsReviewer(row) ? <span className="max-w-56 text-caption text-ink-muted">{REVIEW_HINT}</span> : null}
    </>
  );

  return (
    <Panel
      title="Stocktake"
      description="Count what is on the shelves, review the variance, then apply the adjustments."
      actions={<Button variant="primary" startIcon={<Plus />} onClick={() => setCreateOpen(true)}>Start stocktake</Button>}
    >
      <div className="grid gap-4">
        {actionError ? <ErrorText message={actionError} /> : null}
        {skipped ? (
          <Callout
            tone="warning"
            role="status"
            title={`Stocktake #${skipped.id}: ${skipped.lines.length} counted ${skipped.lines.length === 1 ? "line was" : "lines were"} not applied`}
            action={<Button size="sm" onClick={() => setSkipped(null)}>Dismiss</Button>}
          >
            <p>{skipped.remainsApproved ? "This stocktake remains approved. Review the skipped lines below."
              : "Review the skipped lines below. Recount those items in a new stocktake."}</p>
            <ul className="mt-1 list-disc pl-5">
              {skipped.lines.map((line) => <li key={line.line_id}>{line.label || `Line #${line.line_id}`}: {line.reason}</li>)}
            </ul>
          </Callout>
        ) : null}
        {stocktakes.error instanceof Error ? <ErrorText message={stocktakes.error.message} /> : null}
        {!stocktakes.isLoading && !stocktakes.error && !rows.length ? (
          <EmptyState
            title="No stocktakes yet"
            description="Start one to count a container or the whole makerspace."
            action={<Button onClick={() => setCreateOpen(true)}>Start stocktake</Button>}
          />
        ) : phone ? (
          stocktakes.isLoading ? <p className="rounded-lg border border-line bg-canvas p-4 text-body-ui text-ink-muted" aria-busy="true">Loading stocktakes…</p> : (
            <ul aria-label="Stocktakes" className="grid gap-3">
              {rows.map((row) => (
                <li key={row.id} className="grid min-w-0 gap-3 rounded-lg border border-line bg-canvas p-4 [overflow-wrap:anywhere]">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                    <span className="font-mono font-semibold text-ink">#{row.id}</span>
                    {statusWord(row)}
                  </div>
                  <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-body-ui">
                    <dt className="text-ink-muted">Notes</dt>
                    <dd className="min-w-0 text-ink-secondary">{row.notes || "-"}</dd>
                    <dt className="text-ink-muted">Container</dt>
                    <dd className="min-w-0 text-ink-secondary">{row.container ? containerName(row.container) : "All containers"}</dd>
                  </dl>
                  <div className="flex flex-wrap gap-2 border-t border-line pt-3">{rowActions(row)}</div>
                </li>
              ))}
            </ul>
          )
        ) : (
          <Table label="Stocktakes" className="min-w-[680px]">
            <THead><tr>{COLUMNS.map((column, index) => <TH key={index}>{column || <span className="sr-only">Actions</span>}</TH>)}</tr></THead>
            <TBody>
              {stocktakes.isLoading ? <SkeletonRows rows={4} cols={COLUMNS.length} /> : rows.map((row) => (
                <TR key={row.id}>
                  <TD className="whitespace-nowrap font-mono">#{row.id}</TD>
                  <TD>{statusWord(row)}</TD>
                  <TD className="text-ink-secondary"><span className="block max-w-64 break-words">{row.notes || "-"}</span></TD>
                  <TD className="text-ink-secondary">{row.container ? containerName(row.container) : "All containers"}</TD>
                  <TD>
                    <div className="flex flex-wrap justify-end gap-2">
                      {rowActions(row)}
                    </div>
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
        <Pagination page={stocktakes.page} totalPages={stocktakes.totalPages} onChange={stocktakes.setPage} count={stocktakes.count} pageSize={stocktakes.pageSize} />
      </div>

      <DetailDrawer open={openId !== null} title={openId ? `Count stocktake #${openId}` : "Count stocktake"} onClose={() => setOpenId(null)}>
        {openId ? <CountSection key={openId} makerspace={makerspace} stocktakeId={openId} /> : null}
      </DetailDrawer>

      <StocktakeApplyConfirm
        target={applyTarget}
        pending={action.isPending}
        error={applyTarget ? actionError : undefined}
        onCancel={() => setApplyTarget(null)}
        onConfirm={() => { if (applyTarget) action.mutate(`/admin/stocktakes/${applyTarget.id}/apply-adjustments`); }}
      />

      <Dialog
        open={createOpen}
        onClose={() => { if (!create.isPending) setCreateOpen(false); }}
        title="Start stocktake"
        description="Counts start from the expected quantities on record."
        footer={(
          <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
            <Button disabled={create.isPending} onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button variant="primary" type="submit" form="stocktake-create-form" loading={create.isPending} loadingLabel="Starting…">Start stocktake</Button>
          </div>
        )}
      >
        <form id="stocktake-create-form" className="grid gap-4" onSubmit={(event) => { event.preventDefault(); create.mutate(); }}>
          <Field label="Session notes">
            <Input value={createNotes} onChange={(event) => setCreateNotes(event.target.value)} />
          </Field>
          <Field label="Container">
            <Dropdown value={createContainerId} onChange={(event) => setCreateContainerId(event.target.value)}>
              <option value="">All containers</option>
              {containers.data?.results.map((container) => <option key={container.id} value={container.id}>{container.label}</option>)}
            </Dropdown>
          </Field>
          {create.isError ? <ErrorText message={create.error.message} /> : null}
        </form>
      </Dialog>
    </Panel>
  );
}

function awaitsReviewer(row: StocktakeRow) {
  return (row.status === "completed" && !row.can_approve) || (row.status === "approved" && !row.can_apply);
}

function canCount(status: string) {
  return status === "draft" || status === "counting";
}
