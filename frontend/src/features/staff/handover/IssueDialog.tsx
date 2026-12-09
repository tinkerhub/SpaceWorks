import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button, Callout, DetailDrawer, Field, Input, Textarea, useToast } from "../../../components/ui";
import { staffRequest } from "../../../lib/api";
import { BoxCodeField } from "../panels/QueuesModalShared";
import type { BoxCapture } from "../panels/QueuesModalTypes";
import { EvidenceUpload } from "../panels/EvidenceUpload";
import { errorText } from "../panels/shared";
import { IssueQuantityField, ShortReasonField, issueQuantity, validIssueQuantity, SHORT_REASON_LIMIT } from "./IssueQuantityFields";
import { DialogError, submit } from "./shared";
import type { DialogProps } from "./types";

export function IssueDialog({ row, makerspace, onClose }: DialogProps) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [evidenceId, setEvidenceId] = useState<number | null>(null);
  const [remark, setRemark] = useState("");
  const [assetInputs, setAssetInputs] = useState<Record<string, string>>({});
  const [quantities, setQuantities] = useState<Record<number, string>>({});
  const [shortReason, setShortReason] = useState("");
  const [label, setLabel] = useState<{ code: string; capture?: BoxCapture }>({ code: "" });
  const needsPhysicalLabel = row.assignment_capture_source === "list";
  const lines = row.items.map((item) => ({
    item, quantity: issueQuantity(quantities[item.id], item.accepted_quantity),
  }));
  const issueQuantities = Object.fromEntries(lines.map(({ item, quantity }) => [item.id, quantity]));
  const canIssueQuantity = lines.every(({ item, quantity }) => validIssueQuantity(quantity, item.accepted_quantity)) &&
    lines.some(({ quantity }) => quantity > 0);
  const needsReason = lines.some(({ item, quantity }) => quantity < item.accepted_quantity);
  const reason = needsReason ? shortReason.trim() : "";
  const assetFields = lines.filter(({ item }) => item.tracking_mode === "individual").flatMap(({ item, quantity }) =>
    Array.from({ length: validIssueQuantity(quantity, item.accepted_quantity) ? quantity : 0 }, (_, index) => ({
      key: `${item.id}-${index}`,
      label: `${item.product_name} unit ${index + 1} asset QR`,
    })),
  );
  const assetQrPayloads = assetFields.map((field) => assetInputs[field.key]?.trim() ?? "").filter(Boolean);
  const mutation = useMutation({
    mutationFn: () =>
      staffRequest(`/admin/requests/${row.id}/issue`, {
        method: "POST",
        body: JSON.stringify({
          evidence_id: evidenceId,
          remark: remark.trim(),
          asset_qr_payloads: assetQrPayloads,
          issue_quantities: issueQuantities,
          short_reason: reason,
          expected_box_id: row.assigned_box_id ?? (row.assigned_box_code ? undefined : null),
          expected_assignment_revision: row.assignment_revision,
          ...(needsPhysicalLabel ? { box_code: label.code.trim(), capture_source: label.capture?.source } : {}),
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries();
      showToast(`Request #${row.id} issued.`, { tone: "success" });
      onClose();
    },
    onError: (failure) => showToast(errorText(failure, "Couldn't issue the request."), { tone: "error" }),
  });
  const canSubmit = (!needsPhysicalLabel || Boolean(label.code.trim())) && Boolean(evidenceId) && canIssueQuantity && (!needsReason || (Boolean(reason) && reason.length <= SHORT_REASON_LIMIT)) &&
    assetQrPayloads.length === assetFields.length && new Set(assetQrPayloads).size === assetFields.length;
  const close = () => {
    if (!mutation.isPending) onClose();
  };

  return (
    <DetailDrawer open title={`Issue request #${row.id}`} onClose={close}>
      <form
        className="grid gap-5"
        onSubmit={(event) => submit(event, () => {
          if (canSubmit) mutation.mutate();
        })}
      >
        {row.assigned_box_code ? (
          <Callout tone="info" title="Assigned container">
            <span className="font-mono">{row.assigned_box_code}</span>
          </Callout>
        ) : (
          <Callout tone="warning" title="No container is assigned to this request.">
            A container is optional. If one is assigned, scan it before issuing.
          </Callout>
        )}
        {needsPhysicalLabel ? <BoxCodeField value={label.code} physicalOnly makerspaceId={makerspace.id}
          pending={mutation.isPending} onChange={(code, capture) => setLabel({ code, capture })} /> : null}
        <EvidenceUpload resourceContext={row.id} makerspaceId={makerspace.id} evidenceType="issue" label="Evidence photo" disabled={mutation.isPending} onUploaded={setEvidenceId} />
        <Field label="Remark" optional>
          <Textarea value={remark} onChange={(event) => setRemark(event.target.value)} />
        </Field>
        {lines.map(({ item }) => (
          <IssueQuantityField key={item.id} name={item.product_name} max={item.accepted_quantity}
            value={quantities[item.id]} disabled={mutation.isPending}
            onChange={(value) => setQuantities((current) => ({ ...current, [item.id]: value }))} />
        ))}
        {needsReason ? <ShortReasonField value={shortReason} disabled={mutation.isPending} onChange={setShortReason} /> : null}
        {assetFields.length ? (
          <fieldset className="grid gap-3">
            <legend className="mb-1 text-label text-ink">Asset QR codes</legend>
            {assetFields.map((field) => (
              <Field key={field.key} label={field.label}>
                <Input
                  className="font-mono"
                  value={assetInputs[field.key] ?? ""}
                  onChange={(event) => setAssetInputs((current) => ({ ...current, [field.key]: event.target.value }))}
                />
              </Field>
            ))}
          </fieldset>
        ) : null}
        <DialogError error={mutation.error} />
        <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button disabled={mutation.isPending} onClick={close}>Cancel</Button>
          <Button variant="primary" type="submit" disabled={!canSubmit} loading={mutation.isPending} loadingLabel="Issuing…">
            Issue
          </Button>
        </div>
      </form>
    </DetailDrawer>
  );
}
