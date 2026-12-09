import { Link } from "react-router-dom";
import { Button, Callout, Card } from "../../components/ui";
import type { MigrationConfirm } from "./TenantMigrationConfirm";
import type { MigrationExportJob, Pairing } from "./tenantMigrationApi";
import { ErrorText, lifecycleWord, StatusPill } from "./tenantMigrationUi";
import { sourceCutoverPath } from "./TenantMigrationSourceCutover";

/** One source export: digest, status, download, and the guarded cutover actions. */
export function TenantMigrationExportCard({
  makerspaceId,
  job,
  detailError,
  pairing,
  tenantName,
  quiesced,
  downloadPending,
  quiescePending,
  onDownload,
  onConfirm,
}: {
  makerspaceId: number;
  job: MigrationExportJob;
  detailError: unknown;
  pairing?: Pairing;
  tenantName: string;
  quiesced: boolean;
  downloadPending: boolean;
  quiescePending: boolean;
  onDownload: () => void;
  onConfirm: (confirm: MigrationConfirm) => void;
}) {
  const status = job.status ?? "pending";
  return (
    <Card as="article">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-title text-ink">Export <span className="font-mono text-sm">{job.id}</span></p>
          <p className="mt-1 break-all font-mono text-xs text-ink-muted">Archive digest: {job.archive_digest || "Pending"}</p>
        </div>
        <StatusPill tone={status === "failed" ? "danger" : status === "available" ? "success" : "warn"}>{lifecycleWord(status)}</StatusPill>
      </div>
      {job.failure_detail ? <p className="mt-2 text-caption text-danger-fg" role="alert">{job.failure_detail}</p> : null}
      <ErrorText error={detailError} />
      <p className="mt-2 text-caption text-ink-muted">{job.source_retention_notice}</p>
      {quiesced ? <Callout className="mt-3" tone="danger" role="status">Source writes are frozen for this cutover.</Callout> : null}
      {status === "available" ? (
        <div className="mt-4 flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" disabled={downloadPending} onClick={onDownload}>Download one-use archive</Button>
          <Button size="sm" variant="danger" disabled={quiescePending} onClick={() => onConfirm({ kind: "quiesce", jobId: job.id })}>
            Quiesce {tenantName}…
          </Button>
        </div>
      ) : null}
      {pairing ? (
        <div className="mt-4 grid gap-3 rounded-md bg-subtle p-4">
          <p className="text-caption text-ink-muted">Pinned pairing <span className="font-mono">{pairing.id}</span></p>
          <div>
            <Button asChild size="sm" variant="secondary">
              <Link to={sourceCutoverPath(makerspaceId, pairing.id)}>Open source cutover for {tenantName}</Link>
            </Button>
          </div>
        </div>
      ) : null}
    </Card>
  );
}
