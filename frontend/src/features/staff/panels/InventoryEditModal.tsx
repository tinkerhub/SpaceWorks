import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { Button, useToast } from "../../../components/ui";
import { staffRequest, StructuredApiError } from "../../../lib/api";
import { moduleEnabled } from "../../../lib/modules";
import { ImageUploader } from "../ImageUploader";
import { ChainOfCustodyBlock } from "./LoanTimeline";
import { AddUnits } from "./InventoryAddUnits";
import { AssetUnitsSection, LendingHistory, QrHistory } from "./InventoryAssets";
import { ItemModal, QuantityAdjust } from "./InventoryItemModal";
import { TrackingModeChip, TrackingModeSection } from "./InventoryTrackingMode";
import { adjustPayload, emptyAdjust, type AdjustmentForm } from "./inventoryAdjust";
import { errorText, type Category, type Makerspace } from "./shared";
import type { AdminProduct, ItemForm } from "./inventoryForm";

// The edit modal for one existing item. It is mounted per open item, so the adjustment
// draft and the adjust mutation's error reset whenever another item is opened.
// Two save models live here, so they are kept apart: the details form above saves only on
// "Save details", while every section below the caption (photo, quantities, units,
// tracking conversion) applies the moment its own action runs. History comes last.
export function InventoryEditModal({ makerspace, product, onClose, form, setForm, categories, canEditInventory, canManageQr = false, canViewAudit, pending, error, onSubmit, refresh }: {
  makerspace: Makerspace; product: AdminProduct; onClose: () => void; form: ItemForm; setForm: (updater: (current: ItemForm) => ItemForm) => void;
  categories: Category[]; canEditInventory: boolean; canManageQr?: boolean; canViewAudit: boolean; pending: boolean; error?: string; onSubmit: () => void; refresh: () => void;
}) {
  const { showToast } = useToast();
  const [adjustForm, setAdjustForm] = useState<AdjustmentForm>(emptyAdjust);
  const [showUnitHistory, setShowUnitHistory] = useState(false);
  const assetUnitsEnabled = moduleEnabled(makerspace.enabled_modules, "asset_units");
  const containersEnabled = moduleEnabled(makerspace.enabled_modules, "containers");
  // The generate endpoint is MANAGE_QR + asset_units; offering it otherwise only yields a 404.
  const addUnits = canManageQr && assetUnitsEnabled && product.tracking_mode === "individual"
    ? <AddUnits productId={product.id} makerspaceId={makerspace.id} printBatches={moduleEnabled(makerspace.enabled_modules, "qr_print_batches")} onAdded={refresh} />
    : null;
  const adjust = useMutation({
    mutationFn: () => staffRequest(`/admin/inventory/${product.id}/adjust-quantity`, { method: "POST", body: JSON.stringify(adjustPayload(adjustForm, product)) }),
    onSuccess: () => { showToast("Quantities adjusted", { tone: "success" }); setAdjustForm(emptyAdjust); refresh(); },
    onError: (failure: Error) => {
      if (failure instanceof StructuredApiError && failure.status === 409 && failure.code === "stale_count") {
        setAdjustForm(emptyAdjust);
        refresh();
      }
      showToast(errorText(failure, "Couldn't adjust quantities."), { tone: "error" });
    },
  });
  return (
    <ItemModal
      title={[product.item_code, product.name].filter(Boolean).join(" · ")}
      open
      onClose={onClose}
      form={form}
      setForm={setForm}
      categories={categories}
      readOnly={!canEditInventory}
      pending={pending}
      error={error}
      onSubmit={onSubmit}
      trackingControl={<TrackingModeChip product={product} />}
    >
      {canEditInventory ? <p className="border-t border-line pt-5 text-label text-ink">Changes below apply immediately.</p> : null}
      {canEditInventory ? <ImageUploader endpoint={`/admin/inventory/${product.id}/image`} currentUrl={product.image_url} label="Item photo" onChanged={refresh} /> : null}
      {/* A manage_qr role without edit_inventory still adds units (the generate endpoint
          needs only MANAGE_QR), so the unit-stock section renders whenever Add units does. */}
      {canEditInventory || addUnits ? <QuantityAdjust product={product} form={adjustForm} setForm={setAdjustForm} pending={adjust.isPending} error={adjust.error?.message} onSubmit={() => adjust.mutate()} unitControls={addUnits} /> : null}
      {product.tracking_mode === "individual" ? <AssetUnitsSection assetUnitsEnabled={assetUnitsEnabled} productId={product.id} makerspaceId={makerspace.id} refreshInventory={refresh} canEdit={canEditInventory} containersEnabled={containersEnabled} /> : null}
      <TrackingModeSection product={product} makerspaceId={makerspace.id} canEdit={canEditInventory} assetUnitsEnabled={assetUnitsEnabled} onConverted={refresh} />
      {product.tracking_mode === "quantity" && assetUnitsEnabled ? (
        <div className="border-t border-line pt-5">
          <Button size="sm" variant="quiet" aria-expanded={showUnitHistory} onClick={() => setShowUnitHistory((visible) => !visible)}>
            {showUnitHistory ? "Hide unit history" : "View unit history"}
          </Button>
          {showUnitHistory ? <AssetUnitsSection assetUnitsEnabled productId={product.id} makerspaceId={makerspace.id}
            refreshInventory={refresh} canEdit={false} containersEnabled={false} history /> : null}
        </div>
      ) : null}
      <div className="border-t border-line pt-5"><QrHistory title="Product QR history" queryKey={["product-qr-history", product.id]} path={`/admin/inventory/${product.id}/qr-history`} /></div>
      {canViewAudit ? <LendingHistory productId={product.id} /> : null}
      {canViewAudit ? <ChainOfCustodyBlock productId={product.id} /> : null}
    </ItemModal>
  );
}
