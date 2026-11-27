import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { Button, ErrorText, Field, Input, useToast } from "../../../components/ui";
import { staffRequest } from "../../../lib/api";
import { invalidateQrViews } from "../queryInvalidation";
import { errorText, useStaffGet } from "./shared";
import type { InventoryAssetRow } from "./inventoryForm";

type AssetPage = { results: InventoryAssetRow[]; next?: string | null };

// "Add units" for an individual item: `add_units: true` makes the generate endpoint create
// exactly `count` new units (each with its own tag and QR). Units that still have no QR --
// e.g. just converted from quantity tracking -- are labelled as well, but never use up the
// count, unlike QR Tools' "Generate missing/new unit QRs". The server requires MANAGE_QR and
// the asset_units module, so the editor only mounts this for staff holding both.
export function AddUnits({ productId, makerspaceId, printBatches, onAdded }: {
  productId: number; makerspaceId: number; printBatches: boolean; onAdded: () => void;
}) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [count, setCount] = useState("1");
  // Same query key as the unit list below, so this reads the list it already loaded.
  const assets = useStaffGet<AssetPage>(["inventory-assets", productId], `/admin/inventory/${productId}/assets`);
  // Only a fully loaded list can say how many units lack a label; a paged one stays silent.
  const unlabelled = assets.data && !assets.data.next
    ? assets.data.results.filter((asset) => asset.status !== "retired" && !asset.qr_code_id).length
    : 0;
  const amount = Number(count);
  const valid = Number.isInteger(amount) && amount >= 1 && amount <= 200;
  const add = useMutation({
    mutationFn: () => staffRequest(`/admin/products/${productId}/assets/generate`, {
      method: "POST",
      // With print batches on, the new labels land in a fresh batch ready to print in QR Tools.
      body: JSON.stringify({ count: amount, add_units: true, ...(printBatches ? { create_print_batch: true } : {}) }),
    }),
    onSuccess: () => {
      showToast(`Added ${amount} unit${amount === 1 ? "" : "s"}${printBatches ? ". Their labels are in a new print batch in QR Tools." : ""}`, { tone: "success" });
      setCount("1");
      queryClient.invalidateQueries({ queryKey: ["inventory-assets", productId] });
      invalidateQrViews(queryClient, makerspaceId);
      onAdded();
    },
  });
  return (
    <div className="grid gap-2">
      <div className="grid items-end gap-3 sm:grid-cols-[120px_auto] sm:justify-start">
        <Field label="Units to add"><Input type="number" min="1" max="200" inputMode="numeric" value={count} onChange={(e) => setCount(e.target.value)} /></Field>
        <Button variant="secondary" startIcon={<Plus />} disabled={!valid} loading={add.isPending} loadingLabel="Adding…" onClick={() => add.mutate()}>Add units</Button>
      </div>
      <p className="text-caption text-ink-muted">
        Adds new available units, each with its own tag and QR code.
        {unlabelled ? ` ${unlabelled} existing unit${unlabelled === 1 ? " has" : "s have"} no QR label yet and will be labelled too.` : ""}
        {" "}Print labels in QR Tools.
      </p>
      <ErrorText message={add.error ? errorText(add.error, "Could not add units.") : undefined} />
    </div>
  );
}
