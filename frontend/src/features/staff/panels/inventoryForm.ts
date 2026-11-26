import type { Product } from "./shared";

export type AdminProduct = Product & {
  reserved_quantity: number;
  needs_fix_quantity: number;
  storage_location: string;
  show_public_count: boolean;
  public_availability_mode: string;
  is_archived: boolean;
};
// `quantity` only seeds a new quantity item: it starts with every unit available, so
// the create payload sends it as both total and available.
export type ItemForm = {
  name: string; tracking_mode: string; category: string; description: string; quantity: string;
  storage_location: string; is_public: boolean; public_self_checkout_enabled: boolean; show_public_count: boolean; public_availability_mode: string;
};
export type InventoryAssetRow = { id: number; asset_tag: string; serial_number: string; status: string; box: number | null; box_label: string | null; qr_code_id: number | null; qr_payload: string | null; notes: string; public_self_checkout_enabled: boolean };
export type Actor = { username: string; role: string };
export type LendingHistoryEntry = { id: number; username: string; issued_at: string; quantity: number; accepted_by: Actor | null; issued_by: Actor | null };
export type LendingHistoryResponse = { product_id: number; last_borrower: LendingHistoryEntry | null; recent: LendingHistoryEntry[] };
export type QrHistoryEntry = { id: string; source: string; context: string; actor: number | null; created_at: string };
export type QrHistoryResponse = { product?: number; asset?: number; scans: QrHistoryEntry[] };

export const emptyForm: ItemForm = {
  name: "", tracking_mode: "quantity", category: "", description: "", quantity: "1",
  storage_location: "", is_public: true, public_self_checkout_enabled: false, show_public_count: false, public_availability_mode: "status_only",
};

// Edits never send tracking_mode: a stocked item changes mode only through the
// convert actions, so the PATCH must not carry a stale or accidental switch.
export function payloadFromForm(form: ItemForm, creating: boolean) {
  const quantity = form.tracking_mode === "individual" ? 0 : Number(form.quantity || 0);
  return {
    name: form.name.trim(), category: form.category ? Number(form.category) : null, description: form.description,
    storage_location: form.storage_location, is_public: form.is_public, public_self_checkout_enabled: form.public_self_checkout_enabled,
    show_public_count: form.show_public_count, public_availability_mode: form.public_availability_mode,
    ...(creating ? { tracking_mode: form.tracking_mode, total_quantity: quantity, available_quantity: quantity } : {}),
  };
}

export function formFromProduct(product: AdminProduct): ItemForm {
  return { name: product.name, tracking_mode: product.tracking_mode, category: product.category ? String(product.category) : "", description: product.description, quantity: String(product.total_quantity), storage_location: product.storage_location ?? "", is_public: product.is_public, public_self_checkout_enabled: product.public_self_checkout_enabled, show_public_count: product.show_public_count, public_availability_mode: product.public_availability_mode };
}

export function defaultToBuyQuantity(product: AdminProduct) {
  const target = Math.ceil(product.total_quantity * 0.2) + 1;
  return String(Math.max(1, target - product.available_quantity));
}
