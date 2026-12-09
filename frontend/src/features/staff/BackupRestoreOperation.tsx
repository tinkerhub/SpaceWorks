import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button, Callout, Skeleton, useToast } from "../../components/ui";
import { BackupRestoreDecision } from "./BackupRestoreDecision";
import { decideRestore, getRestore } from "./backupApi";
import { errorText } from "./panels/shared";

export function activeRestoreStage(stage: string) {
  return !["completed", "failed", "aborted", "restored_quarantined"].includes(stage);
}

export function restoreDecisionPath(id: string) {
  return `/admin/platform?${new URLSearchParams({ restore: id })}`;
}

export function isRestoreId(id: string) {
  return /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id);
}

export function BackupRestoreOperation({ id, onDecision }: { id: string; onDecision?: () => void }) {
  const client = useQueryClient();
  const { showToast } = useToast();
  const key = ["restore-operation", id];
  const detail = useQuery({
    queryKey: key,
    queryFn: () => getRestore(id),
    refetchInterval: (query) => query.state.data && activeRestoreStage(query.state.data.stage) ? 1000 : false,
    retry: false,
  });
  const decision = useMutation({
    mutationFn: (value: "proceed" | "reset" | "abort") => decideRestore(id, value),
    onSuccess: async (operation, requested) => {
      await client.cancelQueries({ queryKey: key });
      client.setQueryData(key, operation);
      const aborted = operation.stage === "aborted";
      const committed = operation.decision === requested && (!aborted || requested === "abort");
      const message = aborted ? operation.error_detail || "Restore aborted."
        : committed ? "Restore decision recorded." : "The server returned a different restore outcome.";
      showToast(message, { tone: committed ? "success" : "warning" });
    },
    onError: (error) => showToast(errorText(error, "Couldn't record the restore decision"), { tone: "error" }),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: key });
      void client.invalidateQueries({ queryKey: ["restore-operations"] });
    },
  });

  return (
    <div className="grid gap-3">
      {detail.isPending ? <Skeleton className="h-32 w-full" /> : null}
      {detail.error ? <Callout tone="danger" title="Couldn't load restore status">
        <p>{detail.error.message}</p>
        <Button size="sm" variant="secondary" onClick={() => void detail.refetch()}>Retry restore status</Button>
      </Callout> : null}
      {detail.data ? <BackupRestoreDecision operation={detail.data} pending={decision.isPending || detail.isError} onDecide={(value) => {
        onDecision?.();
        return decision.mutateAsync(value).catch(() => undefined);
      }} /> : null}
    </div>
  );
}
