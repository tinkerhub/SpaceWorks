import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button, Chip, ConfirmDialog, ErrorText, useToast } from "../../../components/ui";
import { staffRequest } from "../../../lib/api";
import { errorText } from "./shared";
import type { AdminProduct } from "./inventoryForm";

const COPY = {
  toUnits: {
    action: "Convert to individual units",
    message: (product: AdminProduct) =>
      `Each of the ${product.total_quantity} units gets its own record and tag. Available, damaged, lost and fix-shelf units keep their status, and the total stays ${product.total_quantity}. Units start without QR labels: print them in QR Tools with "Generate missing/new unit QRs".`,
    rule: "Not possible while units are reserved or issued, or while the item is on an accepted request.",
    done: (product: AdminProduct) => `${product.name} now tracks individual units. Print their QR labels in QR Tools.`,
  },
  toQuantity: {
    action: "Convert to quantity tracking",
    message: () =>
      "The current counts are kept. Every unit record is retired and its QR label stops working; unit tags and history stay on record.",
    rule: "Not possible while a unit is reserved, issued or out on a loan.",
    done: (product: AdminProduct) => `${product.name} now tracks quantities.`,
  },
};

// Read-only mode chip plus the one sanctioned way to switch a stocked item. The server
// refuses (409) while stock is held, and its message says exactly what to wait for.
export function TrackingModeControl({ product, canEdit, assetUnitsEnabled, onConverted }: {
  product: AdminProduct; canEdit: boolean; assetUnitsEnabled: boolean; onConverted: () => void;
}) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [confirming, setConfirming] = useState(false);
  const individual = product.tracking_mode === "individual";
  const copy = individual ? COPY.toQuantity : COPY.toUnits;
  const convert = useMutation({
    mutationFn: () => staffRequest<AdminProduct>(
      `/admin/inventory/${product.id}/${individual ? "convert-to-quantity" : "convert-to-units"}`,
      { method: "POST" },
    ),
    onSuccess: () => {
      setConfirming(false);
      showToast(copy.done(product), { tone: "success" });
      queryClient.invalidateQueries({ queryKey: ["inventory-assets", product.id] });
      onConverted();
    },
  });
  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Chip tone="neutral">{individual ? "Individual units" : "Quantity"}</Chip>
        {canEdit && assetUnitsEnabled ? (
          <Button size="sm" onClick={() => { convert.reset(); setConfirming(true); }}>{copy.action}</Button>
        ) : null}
      </div>
      {canEdit && !assetUnitsEnabled ? (
        <p className="text-caption text-ink-muted">Converting between quantity and unit tracking needs the Asset units module.</p>
      ) : null}
      <ConfirmDialog
        open={confirming}
        title={`${copy.action}?`}
        message={copy.message(product)}
        confirmLabel={copy.action}
        pending={convert.isPending}
        onCancel={() => setConfirming(false)}
        onConfirm={() => convert.mutate()}
      >
        <p className="text-caption text-ink-muted">{copy.rule}</p>
        <ErrorText message={convert.error ? errorText(convert.error, "Could not convert the item.") : undefined} />
      </ConfirmDialog>
    </div>
  );
}
