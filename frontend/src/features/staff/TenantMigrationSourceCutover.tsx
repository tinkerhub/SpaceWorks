import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { Button, Card, CardHeader, Field, Input, Textarea, useToast } from "../../components/ui";
import { TenantMigrationConfirm, type MigrationConfirm } from "./TenantMigrationConfirm";
import { archiveSource, recoverSource } from "./tenantMigrationApi";
import { ErrorText, parseReceipt, ReceiptOutput } from "./tenantMigrationUi";

type CutoverAction = Extract<MigrationConfirm, { kind: "archive" | "recover" }>;

export function sourceCutoverPath(makerspaceId: number, pairingId: string) {
  return `/admin/platform?${new URLSearchParams({ migration: "source", source: String(makerspaceId), pairing: pairingId.toLowerCase() })}`;
}

export function TenantMigrationSourceCutover({ source, pairing }: { source: string; pairing: string }) {
  const navigate = useNavigate();
  const [sourceInput, setSourceInput] = useState(source);
  const [pairingInput, setPairingInput] = useState(pairing);
  const sourceId = positiveId(source);
  const pairingId = validPairing(pairing) ? pairing.toLowerCase() : null;
  const nextSource = positiveId(sourceInput.trim());
  const nextPairing = pairingInput.trim().toLowerCase();
  const canOpen = nextSource !== null && validPairing(nextPairing) && (nextSource !== sourceId || nextPairing !== pairingId);

  return (
    <div className="grid gap-4">
      <Card as="section">
        <CardHeader title="Find a source cutover" description="Use the source makerspace ID and the pinned pairing ID. The same link works after the source is archived." />
        <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => {
          event.preventDefault();
          if (canOpen) navigate(sourceCutoverPath(nextSource, nextPairing));
        }}>
          <Field label="Source makerspace ID"><Input inputMode="numeric" value={sourceInput} onChange={(event) => setSourceInput(event.target.value)} /></Field>
          <Field label="Pinned pairing ID"><Input value={pairingInput} onChange={(event) => setPairingInput(event.target.value)} /></Field>
          <Button type="submit" variant="secondary" disabled={!canOpen}>Open cutover</Button>
        </form>
      </Card>
      {sourceId !== null && pairingId ? <SourceActions key={`${sourceId}:${pairingId}`} sourceId={sourceId} pairingId={pairingId} /> : null}
    </div>
  );
}

function SourceActions({ sourceId, pairingId }: { sourceId: number; pairingId: string }) {
  const client = useQueryClient();
  const { showToast } = useToast();
  const [confirm, setConfirm] = useState<CutoverAction | null>(null);
  const [targetReceipt, setTargetReceipt] = useState("");
  const receipt = parseReceipt(targetReceipt);
  const sourceName = `makerspace #${sourceId}`;
  const cutover = useMutation({
    mutationFn: (action: CutoverAction) => action.kind === "archive"
      ? archiveSource(sourceId, pairingId)
      : recoverSource(sourceId, pairingId, { receipt: action.receipt }),
    onSuccess: (_data, action) => {
      void client.invalidateQueries({ queryKey: ["staff", "makerspaces"] });
      if (action.kind === "recover") setTargetReceipt("");
      showToast(action.kind === "archive" ? "Source cutover receipt ready" : "Source makerspace recovered", { tone: "success" });
    },
    onSettled: () => setConfirm(null),
  });

  return (
    <Card as="section">
      <CardHeader title={`Source cutover for ${sourceName}`} description={`Pinned pairing ${pairingId}`} />
      <p className="text-body-ui text-ink-secondary">Confirm to archive a quiesced source. For a source already archived by this pairing, the server returns the original signed receipt.</p>
      <div><Button variant="danger" disabled={cutover.isPending} onClick={() => setConfirm({ kind: "archive", pairingId })}>Archive source or retrieve receipt…</Button></div>
      <ReceiptOutput label="Source cutover receipt" receipt={cutover.variables?.kind === "archive" ? cutover.data?.receipt : undefined} />
      <Field label="Target aborted receipt" helperText="Paste the signed receipt from the aborted target.">
        <Textarea className="min-h-24 font-mono text-xs" value={targetReceipt} onChange={(event) => setTargetReceipt(event.target.value)} />
      </Field>
      <div><Button variant="danger" disabled={!receipt || cutover.isPending} onClick={() => {
        if (receipt) setConfirm({ kind: "recover", pairingId, receipt });
      }}>Recover source…</Button></div>
      {cutover.isSuccess && cutover.variables?.kind === "recover" ? <p role="status">Source makerspace recovered.</p> : null}
      <ErrorText error={cutover.error} field="receipt" />
      <TenantMigrationConfirm confirm={confirm} tenantName={sourceName} pending={cutover.isPending}
        onConfirm={() => { if (confirm) cutover.mutate(confirm); }} onCancel={() => setConfirm(null)} />
    </Card>
  );
}

function positiveId(value: string) {
  const id = Number(value);
  return /^[1-9]\d*$/.test(value) && Number.isSafeInteger(id) ? id : null;
}

function validPairing(value: string) {
  return /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value);
}
