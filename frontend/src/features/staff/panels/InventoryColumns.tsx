import { ImageIcon } from "lucide-react";

import { Chip } from "../../../components/ui";
import type { DataTableColumn } from "../../../components/ui";
import { CodeChip } from "./CategoryGuide";
import { InventoryAvailability } from "./InventoryItemModal";
import { InventoryRowActions } from "./InventoryRowActions";
import type { AdminProduct } from "./inventoryForm";

type ColumnOptions = {
  canEditInventory: boolean;
  showToBuy: boolean;
  unarchivePending: boolean;
  onOpen: (product: AdminProduct) => void;
  onFix: (product: AdminProduct) => void;
  onArchive: (product: AdminProduct) => void;
  onUnarchive: (product: AdminProduct) => void;
  onToBuy: (product: AdminProduct) => void;
};

export function inventoryColumns(options: ColumnOptions): DataTableColumn<AdminProduct>[] {
  const { onOpen } = options;
  return [
    { key: "image", header: <span className="sr-only">Photo</span>, phone: "lead", render: (product) => (
      <div className="grid size-10 place-items-center overflow-hidden rounded-md border border-line bg-subtle text-ink-muted">
        {product.image_url ? <img src={product.image_url} alt="" className="h-full w-full object-cover" /> : <ImageIcon aria-hidden="true" className="size-4" />}
      </div>
    ) },
    { key: "name", header: "Name", sortable: true, phone: "title", render: (product) => (
      <span className="grid justify-items-start gap-0.5">
        <button type="button" className="rounded-sm text-left font-semibold text-ink pointer-coarse:-my-3 pointer-coarse:py-3 underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus" onClick={() => onOpen(product)}>
          {product.name}
        </button>
        {product.item_code ? <CodeChip>{product.item_code}</CodeChip> : null}
        {/* In the name cell so it survives the narrow table, where Tracking is dropped. */}
        {product.is_archived ? <Chip size="sm" tone="outline">Archived</Chip> : null}
      </span>
    ) },
    // Low-priority columns drop out of a narrow desktop table (1024px with the sidebar open):
    // tracking mode stays in the item's edit view, damaged/lost move under Available.
    { key: "tracking_mode", header: "Tracking", sortable: true, phone: "status", priority: "low", render: (product) => (
      <Chip size="sm">{product.tracking_mode === "individual" ? "Individual" : "Quantity"}</Chip>
    ) },
    { key: "total_quantity", header: "Total", sortable: true, className: "tabular-nums" },
    { key: "available_quantity", header: "Available", sortable: true, render: (product) => (
      <>
        <InventoryAvailability product={product} />
        <NarrowDamagedLost product={product} />
      </>
    ) },
    { key: "issued_quantity", header: "Issued", sortable: true, className: "tabular-nums" },
    { key: "damaged_quantity", header: "Damaged", sortable: true, className: "tabular-nums", priority: "low" },
    { key: "lost_quantity", header: "Lost", sortable: true, className: "tabular-nums", priority: "low" },
    { key: "actions", header: <span className="sr-only">Actions</span>, render: (product) => <InventoryRowActions product={product} {...options} /> },
  ];
}

/** Damaged/lost counts shown only while their own columns are dropped (narrow desktop table).
 *  Hidden on phones, whose cards keep the Damaged and Lost rows, and once the table is wide. */
function NarrowDamagedLost({ product }: { product: AdminProduct }) {
  if (!product.damaged_quantity && !product.lost_quantity) return null;
  return (
    <span className="mt-0.5 block whitespace-nowrap text-caption tabular-nums text-ink-muted max-sm:hidden @4xl:hidden">
      {product.damaged_quantity} damaged · {product.lost_quantity} lost
    </span>
  );
}
