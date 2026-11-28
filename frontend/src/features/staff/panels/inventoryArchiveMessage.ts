import type { AdminProduct } from "./inventoryForm";

const BRING_BACK = "You can bring it back from Archived.";

/** The archive confirmation states what happens to stock that is already promised or out.
 *  Archiving is allowed then (it is safe): accepted requests still issue and loans still
 *  return; only new acceptance and the public listing stop. */
export function archiveConfirmMessage(product: Pick<AdminProduct, "reserved_quantity" | "issued_quantity">): string {
  const reserved = product.reserved_quantity ?? 0;
  const onLoan = product.issued_quantity ?? 0;
  if (reserved <= 0 && onLoan <= 0) {
    return `It disappears from active inventory and the public page. ${BRING_BACK}`;
  }
  const held = [reserved > 0 ? `${reserved} reserved` : "", onLoan > 0 ? `${onLoan} on loan` : ""].filter(Boolean).join(" and ");
  const outcome = reserved > 0 ? "will still be issued and returned normally" : "will still be returned normally";
  return `${held} ${outcome}; the item stays hidden from the public and pending requests for it can't be accepted. ${BRING_BACK}`;
}
