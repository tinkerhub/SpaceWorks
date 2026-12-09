import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useInRouterContext } from "react-router-dom";

import { Button, Callout, Card, CardHeader, Field, Input, SettingsRow, Switch, useToast } from "../../components/ui";
import { BackupArchiveTable, formatDate } from "./BackupArchiveTable";
import { activeRestoreStage, BackupRestoreOperation, isRestoreId, restoreDecisionPath } from "./BackupRestoreOperation";
import {
  getBackupSettings,
  issueBackupDownload,
  listDeploymentBackups,
  listRestores,
  listTenantBackups,
  requestDeploymentBackup,
  requestRestore,
  requestTenantBackup,
  updateBackupSettings,
  type BackupArchive,
} from "./backupApi";
import { errorText, Panel } from "./panels/shared";

export function BackupRestorePanel({ makerspaceId, isSuperadmin, singleTenantLocked = false }: {
  makerspaceId: number;
  isSuperadmin: boolean;
  /** An origin-locked deployment refuses the /admin/platform/ backup and restore routes. */
  singleTenantLocked?: boolean;
}) {
  const client = useQueryClient();
  const { showToast } = useToast();
  const canLink = useInRouterContext();
  const [followedRestoreId, setFollowedRestoreId] = useState<string>();
  const platform = isSuperadmin && !singleTenantLocked;
  const tenantKey = ["tenant-backups", makerspaceId];
  const deploymentKey = ["deployment-backups"];
  const failed = (fallback: string) => (error: Error) => showToast(errorText(error, fallback), { tone: "error" });
  const tenant = useQuery({ queryKey: tenantKey, queryFn: () => listTenantBackups(makerspaceId), refetchInterval: pollArchives });
  const deployment = useQuery({ queryKey: deploymentKey, queryFn: listDeploymentBackups, enabled: platform, refetchInterval: pollArchives });
  const settings = useQuery({ queryKey: ["backup-settings"], queryFn: getBackupSettings, enabled: platform });
  const restores = useQuery({ queryKey: ["restore-operations"], queryFn: listRestores, enabled: platform, refetchInterval: 3000 });
  const activeRestore = restores.data?.find((row) => activeRestoreStage(row.stage));
  const restoreId = activeRestore?.id ?? followedRestoreId;
  const createTenant = useMutation({
    mutationFn: () => requestTenantBackup(makerspaceId),
    onSuccess: () => { client.invalidateQueries({ queryKey: tenantKey }); showToast("Archive requested", { tone: "success" }); },
    onError: failed("Couldn't request the archive"),
  });
  const createDeployment = useMutation({
    mutationFn: requestDeploymentBackup,
    onSuccess: () => { client.invalidateQueries({ queryKey: deploymentKey }); showToast("Deployment archive requested", { tone: "success" }); },
    onError: failed("Couldn't request the deployment archive"),
  });
  const saveSettings = useMutation({
    mutationFn: updateBackupSettings,
    onSuccess: (data) => { client.setQueryData(["backup-settings"], data); showToast("Backup settings saved", { tone: "success" }); },
    onError: failed("Couldn't save the backup settings"),
  });
  const download = useMutation({
    mutationFn: issueBackupDownload,
    onSuccess: ({ url }) => { showToast("Download starting", { tone: "info" }); window.location.assign(url); },
    onError: failed("Couldn't prepare the download"),
  });
  const startRestore = useMutation({
    mutationFn: ({ archive, kind }: { archive: string; kind: "rollback_in_place" | "disaster" }) => requestRestore(archive, kind),
    onSuccess: (restore) => {
      client.setQueryData(["restore-operation", restore.id], restore);
      setFollowedRestoreId(restore.id);
      client.invalidateQueries({ queryKey: ["restore-operations"] });
      showToast(`Restore intent recorded. ${supervisorInstruction(restore.id)}`, { tone: "success" });
    },
    onError: failed("Couldn't start the restore"),
  });
  const anyError = tenant.error || deployment.error || settings.error || restores.error || createTenant.error || createDeployment.error
    || saveSettings.error || download.error || startRestore.error;

  return (
    <Panel
      title="Backup & restore"
      description={platform
        ? "Encrypted archives of this makerspace, and of the whole deployment."
        : "Encrypted archives of this makerspace."}
      actions={<Button variant="primary" loading={createTenant.isPending} loadingLabel="Requesting…" onClick={() => createTenant.mutate()}>Create makerspace archive</Button>}
    >
      <div className="grid gap-6">
        {anyError ? <Callout tone="danger" role="alert">A backup operation failed. Refresh for the persisted status.</Callout> : null}
        <Card as="section">
          <CardHeader title="Makerspace backups" description="Archives of this makerspace's data only." />
          <div className="grid gap-4">
            <ArchiveDisclosure deployment={false} />
            <BackupArchiveTable label="Makerspace archives" rows={tenant.data ?? []} loading={tenant.isLoading} downloadPending={download.isPending} onDownload={(id) => download.mutate(id)} />
          </div>
        </Card>
        {platform ? (
          <Card as="section" aria-label="Deployment backup and restore">
            <CardHeader
              title="Deployment backup and restore"
              description="Signed full archives when every retained makerspace permits platform access; otherwise B1 compound archives. This host cannot restore B1 archives."
              action={<Button variant="secondary" loading={createDeployment.isPending} loadingLabel="Requesting…" onClick={() => createDeployment.mutate()}>Create deployment archive</Button>}
            />
            <ArchiveDisclosure deployment />
            <SettingsRow title="Daily archive" description={`Last successful archive: ${formatDate(settings.data?.last_success_at)}`}>
              <div className="flex items-center justify-between gap-4">
                <label htmlFor="automatic-backups" className="text-body-ui text-ink">Create a deployment archive each day</label>
                <Switch
                  id="automatic-backups"
                  checked={settings.data?.automatic_backups_enabled ?? false}
                  disabled={saveSettings.isPending || settings.isLoading}
                  onCheckedChange={(checked) => saveSettings.mutate({ automatic_backups_enabled: checked })}
                />
              </div>
              {settings.data?.last_error ? <p className="mt-2 text-caption text-danger-fg" role="alert">{settings.data.last_error}</p> : null}
            </SettingsRow>
            <SettingsRow title="Retention" description="Archives older than this are deleted. Saved when you leave the field.">
              <Field label="Archive retention (days)" className="max-w-xs">
                <Input
                  type="number"
                  inputMode="numeric"
                  min={1}
                  max={3650}
                  key={settings.data?.retention_days}
                  defaultValue={settings.data?.retention_days ?? 30}
                  onBlur={(event) => saveSettings.mutate({ retention_days: Math.max(1, Number(event.target.value) || 30) })}
                />
              </Field>
            </SettingsRow>
            <div className="grid gap-4 border-t border-line pt-6">
              <BackupArchiveTable
                label="Deployment archives"
                rows={deployment.data ?? []}
                loading={deployment.isLoading}
                downloadPending={download.isPending}
                onDownload={(id) => download.mutate(id)}
                restorePending={startRestore.isPending}
                onRestore={(archive, kind) => startRestore.mutateAsync({ archive, kind }).catch(() => undefined)}
              />
              {activeRestore?.stage === "requested" ? (
                <Callout tone="warning">Restore intent recorded. {supervisorInstruction(activeRestore.id)}</Callout>
              ) : null}
              {restoreId && canLink && isRestoreId(restoreId) ? (
                <div className="grid justify-items-start gap-2">
                  <Button asChild variant="secondary"><Link to={restoreDecisionPath(restoreId)}>Open restore decision page</Link></Button>
                  <p className="text-caption text-ink-secondary">Open this page before the host starts the restore and keep the tab open until the decision is recorded.</p>
                </div>
              ) : null}
              {restoreId ? <BackupRestoreOperation key={restoreId} id={restoreId} onDecision={() => setFollowedRestoreId(restoreId)} /> : null}
            </div>
          </Card>
        ) : null}
      </div>
    </Panel>
  );
}

function ArchiveDisclosure({ deployment }: { deployment: boolean }) {
  return (
    <Callout tone="warning">
      This {deployment ? "deployment archive contains production data and continuity secrets" : "makerspace archive contains production tenant data"}, encrypted to the configured age recipient. Downloaded copies are outside makerspace purge guarantees; delete retained copies separately.
    </Callout>
  );
}

function pollArchives(query: { state: { data?: BackupArchive[] } }) {
  return query.state.data?.some((row) => row.status === "pending" || row.status === "running" || row.status === "promoting") ? 2000 : false;
}

function supervisorInstruction(id: string) {
  return isRestoreId(id)
    ? `Run scripts/restore.sh ${id} on the privileged deployment host.`
    : "Ask the privileged deployment host operator to run this intent.";
}
