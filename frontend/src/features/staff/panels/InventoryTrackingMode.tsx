import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button, Chip, ConfirmDialog, ErrorText, SectionHeading, useToast } from "../../../components/ui";
import { staffRequest } from "../../../lib/api";
import { invalidateAuditViews } from "../queryInvalidation";
import { errorText } from "./shared";
import type { AdminProduct } from "./inventoryForm";

const COPY = {
  toUnits: {
    action: "Convert to individual units",
    message: (product: AdminProduct) =>
      `Each of the ${product.total_quantity} units gets its own record and tag. Available, damaged, lost and fix-shelf units keep their status, and the total stays ${product.total_quantity}. Units start without QR labels: print them in QR Tools with "Generate missing/new unit QRs".`,
    rule: "Not possible while units are reserved or issued, while the item is on an accepted request, or while a problem report on it awaits triage.",
    done: (product: AdminProduct) => `${product.name} now tracks individual units. Print their QR labels in QR Tools.`,
  },
  toQuantity: {
    action: "Convert to quantity tracking",
    message: () =>
      "The current counts are kept. Every unit record is retired and its QR label stops working; unit tags and history stay on record.",
    rule: "Not possible while a unit is reserved, issued or out on a loan, or while a problem report on it awaits triage.",
    done: (product: AdminProduct) => `${product.name} now tracks quantities.`,
  },
};

/** Read-only display of how an item is tracked; it sits in the details grid. */
export function TrackingModeChip({ product }: { product: AdminProduct }) {
  return <Chip tone="neutral">{product.tracking_mode === "individual" ? "Individual units" : "Quantity"}</Chip>;
}

// The one sanctioned way to switch a stocked item, kept out of the details form because it
// applies at once rather than on Save details. The server refuses (409) while stock is
// held, and its message says exactly what to wait for. View-only roles get nothing here:
// the chip in the details grid already shows the mode.
export function TrackingModeSection({ product, makerspaceId, canEdit, assetUnitsEnabled, onConverted }: {
  product: AdminProduct; makerspaceId: number; canEdit: boolean; assetUnitsEnabled: boolean; onConverted: () => void;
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
      queryClient.invalidateQueries({ queryKey: ["chain-of-custody", product.id] });
      void invalidateAuditViews(queryClient, makerspaceId);
      if (individual) queryClient.invalidateQueries({ queryKey: ["qr-batch"] });
      onConverted();
    },
  });
  if (!canEdit) return null;
  return (
    <section className="grid gap-3 border-t border-line pt-5">
      <SectionHeading
        as="h3"
        title="Tracking mode"
        description={individual ? "Tracked as individual units, each with its own tag and QR." : "Tracked by quantity."}
      />
      {assetUnitsEnabled ? (
        <div><Button size="sm" onClick={() => { convert.reset(); setConfirming(true); }}>{copy.action}</Button></div>
      ) : (
        <p className="text-caption text-ink-muted">Converting between quantity and unit tracking needs the Asset units module.</p>
      )}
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
        <ErrorText message={convert.error ? errorText(convert.error, "Couldn't convert the item.") : undefined} />
      </ConfirmDialog>
    </section>
  );
}
