import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Button, Dialog, ErrorText, useToast } from "../../../components/ui";
import { useSubmissionKey } from "../../../lib/submissionKey";
import { staffRequest } from "../../../lib/api";
import { invalidateInventoryViews, invalidatePrintingViews } from "../queryInvalidation";
import { isBuiltinPrinterType, type Machine, type MachineType } from "../machinesApi";
import {
  HardwareMoveForm,
  PrintingMoveForm,
  type ContainerOption,
  type HardwareForm,
  type PrintingForm,
} from "./ProcurementMoveForms";
import { outstandingInventoryQuantity, type ToBuyItem } from "./ProcurementPanelRows";
import { categoryResults, errorText, type CategoryListResponse, type Makerspace, type Product, useStaffGet } from "./shared";

type ListResponse<T> = { results: T[] };
type PrinterOption = Pick<Machine, "id" | "name" | "machine_type">;

export function ProcurementMoveModal({ item, makerspace, onClose, onMoved }: {
  item: ToBuyItem | null;
  makerspace: Makerspace;
  onClose: () => void;
  onMoved: () => void;
}) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const open = Boolean(item);
  const receipt = useSubmissionKey();
  const outstanding = item ? outstandingInventoryQuantity(item) : 0;
  const isHardware = item?.kind === "hardware";
  const splitReceipts = isHardware && item.inventory_received_quantity !== undefined;
  const [hardware, setHardware] = useState<HardwareForm>(() => hardwareDefaults(null));
  const [printing, setPrinting] = useState<PrintingForm>(printingDefaults);

  useEffect(() => {
    setHardware(hardwareDefaults(item));
    setPrinting(printingDefaults());
  }, [item]);

  const products = useStaffGet<ListResponse<Product>>(["inventory-all", makerspace.id], `/admin/makerspace/${makerspace.id}/inventory?page_size=1000`, open && isHardware);
  const categories = useStaffGet<CategoryListResponse>(["categories", makerspace.id], `/admin/makerspace/${makerspace.id}/categories`, open && isHardware);
  const containers = useStaffGet<ListResponse<ContainerOption>>(["containers-all", makerspace.id], `/admin/makerspace/${makerspace.id}/containers?page_size=1000`, open && isHardware);
  const printers = useStaffGet<ListResponse<PrinterOption>>(["printer-machines", makerspace.id], `/admin/makerspace/${makerspace.id}/machines?machine_type=3d_printer`, open && !isHardware);
  const compatiblePrinters = (printers.data?.results ?? []).filter((printer) =>
    !item?.machine_type || printer.machine_type?.id === item.machine_type);
  const legacyTypes = useStaffGet<ListResponse<MachineType> | MachineType[]>(
    ["procurement-legacy-machine-types", makerspace.id],
    `/admin/makerspace/${makerspace.id}/machine-types`,
    open && !isHardware && Boolean(item?.machine_type) && item?.can_create_printer === undefined,
  );
  const machineTypes = Array.isArray(legacyTypes.data) ? legacyTypes.data : legacyTypes.data?.results;
  const canCreatePrinter = item?.can_create_printer ?? (!item?.machine_type
    || isBuiltinPrinterType(machineTypes?.find(({ id }) => id === item.machine_type)));

  const moveHardware = useMutation({
    mutationFn: () => {
      if (!item) return Promise.reject(new Error("Select an item first."));
      const payload = hardwarePayload(hardware);
      return staffRequest(`/procurement/to-buy/${item.id}/move-to-inventory`, {
        method: "POST",
        body: JSON.stringify(splitReceipts ? { ...payload, idempotency_key: receipt.forPayload([makerspace.id, item.id], payload) } : payload),
      });
    },
    onSuccess: () => {
      receipt.clear();
      invalidateInventoryViews(queryClient, makerspace.id, makerspace.slug);
      queryClient.invalidateQueries({ queryKey: ["procurement", makerspace.id] });
      showToast(`${item?.name ?? "Item"} moved to inventory.`, { tone: "success" });
      onMoved();
      onClose();
    },
    onError: (error) => showToast(errorText(error, "Couldn't move item."), { tone: "error" }),
  });
  const movePrinting = useMutation({
    mutationFn: () => {
      if (!item) return Promise.reject(new Error("Select an item first."));
      return staffRequest(`/procurement/to-buy/${item.id}/move-to-printing`, { method: "POST", body: JSON.stringify(printingPayload(printing)) });
    },
    onSuccess: () => {
      invalidatePrintingViews(queryClient, makerspace.id);
      queryClient.invalidateQueries({ queryKey: ["procurement", makerspace.id] });
      showToast(`${item?.name ?? "Item"} moved to printing.`, { tone: "success" });
      onMoved();
      onClose();
    },
    onError: (error) => showToast(errorText(error, "Couldn't move item."), { tone: "error" }),
  });

  const resetHardware = moveHardware.reset;
  const resetPrinting = movePrinting.reset;
  // A failed move for one item must not greet the next item opened in this dialog.
  useEffect(() => {
    resetHardware();
    resetPrinting();
  }, [item, resetHardware, resetPrinting]);

  const pending = moveHardware.isPending || movePrinting.isPending;
  const error = moveHardware.error ?? movePrinting.error;
  const canSubmit = isHardware ? canSubmitHardware(hardware, splitReceipts ? outstanding : undefined)
    : canSubmitPrinting(printing) && (printing.target === "printer" ? canCreatePrinter
      : !printing.printerId || compatiblePrinters.some(({ id }) => id === Number(printing.printerId)));

  return (
    <Dialog
      open={open}
      onClose={() => { if (!pending) onClose(); }}
      title={item?.kind === "printing" ? "Move to printing" : "Move to inventory"}
      description={item ? `${item.name} · ${splitReceipts ? `${outstanding} outstanding of ${item.quantity} ordered` : `${item.quantity} received`}` : undefined}
      size="lg"
      footer={(
        <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button disabled={pending} onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={pending} loadingLabel="Moving…" disabled={!canSubmit} onClick={() => (isHardware ? moveHardware.mutate() : movePrinting.mutate())}>Move</Button>
        </div>
      )}
    >
      <div className="grid gap-4">
        {item?.kind === "hardware" ? (
          <HardwareMoveForm remaining={splitReceipts ? outstanding : undefined} fixedProductId={item.inventory_received_quantity ? item.resulting_product : null} form={hardware} setForm={setHardware} products={products.data?.results ?? []} categories={categoryResults(categories.data)} containers={containers.data?.results ?? []} />
        ) : (
          <PrintingMoveForm form={printing} setForm={setPrinting} printers={compatiblePrinters} canCreatePrinter={canCreatePrinter} />
        )}
        {error ? <ErrorText message={errorText(error, "Couldn't move item.")} /> : null}
      </div>
    </Dialog>
  );
}

function hardwareDefaults(item: ToBuyItem | null): HardwareForm {
  return {
    mode: item?.inventory_received_quantity ? "topup" : "create",
    quantity: String(item ? outstandingInventoryQuantity(item) : 1),
    productId: item?.inventory_received_quantity && item.resulting_product ? String(item.resulting_product) : "",
    name: item?.name ?? "",
    description: "",
    category: "",
    box: "",
    trackingMode: "quantity",
    isPublic: true,
    publicAvailabilityMode: "status_only",
    showPublicCount: false,
    publicSelfCheckoutEnabled: false,
  };
}

function printingDefaults(): PrintingForm {
  return {
    target: "spool",
    printerId: "",
    material: "PLA",
    color: "",
    brand: "",
    initialWeight: "1000",
    remainingWeight: "1000",
    printerName: "",
    printerModel: "",
    printerStatus: "active",
  };
}

function hardwarePayload(form: HardwareForm) {
  if (form.mode === "topup") return { mode: "topup", product_id: Number(form.productId), quantity: Number(form.quantity) };
  return {
    mode: "create",
    quantity: Number(form.quantity),
    name: form.name.trim(),
    description: form.description,
    category: form.category ? Number(form.category) : null,
    box: form.box ? Number(form.box) : null,
    tracking_mode: form.trackingMode,
    is_public: form.isPublic,
    public_availability_mode: form.publicAvailabilityMode,
    show_public_count: form.showPublicCount,
    public_self_checkout_enabled: form.publicSelfCheckoutEnabled,
  };
}

function printingPayload(form: PrintingForm) {
  if (form.target === "printer") {
    return { target: "printer", name: form.printerName.trim(), model: form.printerModel.trim(), status: form.printerStatus, is_active: true };
  }
  return {
    target: "spool",
    printer: form.printerId ? Number(form.printerId) : null,
    material: form.material.trim(),
    color: form.color.trim(),
    brand: form.brand.trim(),
    initial_weight_grams: form.initialWeight,
    remaining_weight_grams: form.remainingWeight,
    is_active: true,
  };
}

function canSubmitHardware(form: HardwareForm, outstanding?: number) {
  const quantity = Number(form.quantity);
  if (!Number.isInteger(quantity) || quantity < 1 || (outstanding !== undefined && quantity > outstanding)) return false;
  if (form.mode === "topup") return Boolean(form.productId);
  return Boolean(form.name.trim());
}

function canSubmitPrinting(form: PrintingForm) {
  if (form.target === "printer") return Boolean(form.printerName.trim() && form.printerModel.trim());
  return Boolean(form.material.trim() && form.initialWeight.trim() && form.remainingWeight.trim())
    && Number(form.initialWeight) >= 0 && Number(form.remainingWeight) >= 0
    && Number(form.remainingWeight) <= Number(form.initialWeight);
}
