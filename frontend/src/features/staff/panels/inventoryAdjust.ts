import type { AdminProduct } from "./inventoryForm";

// Every mode below compiles to the one adjust-quantity endpoint's signed deltas, so the
// server keeps a single audited path. "Move" sends a paired -n/+n so the total stays put;
// only "Add / remove stock" and "Set available" can change how much the space owns.
export type AdjustMode = "delta" | "set" | "move";
export type MoveKind = "damage" | "lose" | "repair" | "find" | "damaged_lost";
export type AdjustmentForm = {
  mode: AdjustMode; delta_available: string; delta_damaged: string; delta_lost: string;
  set_available: string; move_kind: MoveKind; move_count: string; reason: string;
};
type Bucket = "available" | "damaged" | "lost";
export type Deltas = { delta_available: number; delta_damaged: number; delta_lost: number };
export type Counts = { total: number; available: number; damaged: number; lost: number };

export const emptyAdjust: AdjustmentForm = {
  mode: "delta", delta_available: "0", delta_damaged: "0", delta_lost: "0",
  set_available: "", move_kind: "damage", move_count: "1", reason: "",
};

export const ADJUST_MODES = [
  { value: "delta", label: "Add / remove stock" },
  { value: "set", label: "Set available" },
  { value: "move", label: "Move units" },
] as const;

export const MOVE_OPTIONS: { value: MoveKind; label: string; from: Bucket; to: Bucket }[] = [
  { value: "damage", label: "Available → Damaged", from: "available", to: "damaged" },
  { value: "lose", label: "Available → Lost", from: "available", to: "lost" },
  { value: "repair", label: "Damaged → Available (repaired)", from: "damaged", to: "available" },
  { value: "find", label: "Lost → Available (found)", from: "lost", to: "available" },
  { value: "damaged_lost", label: "Damaged → Lost", from: "damaged", to: "lost" },
];

const deltaKey = (bucket: Bucket) => `delta_${bucket}` as const;

function wholeNumber(value: string): number | null {
  if (value.trim() === "") return null;
  const parsed = Number(value);
  return Number.isInteger(parsed) ? parsed : null;
}

/** The signed deltas the form asks for, or null while an input is not a whole number. */
export function adjustDeltas(form: AdjustmentForm, product: AdminProduct): Deltas | null {
  if (form.mode === "set") {
    const target = wholeNumber(form.set_available);
    if (target === null || target < 0) return null;
    return { delta_available: target - product.available_quantity, delta_damaged: 0, delta_lost: 0 };
  }
  if (form.mode === "move") {
    const count = wholeNumber(form.move_count);
    const move = MOVE_OPTIONS.find((option) => option.value === form.move_kind);
    if (count === null || count < 1 || !move) return null;
    const deltas: Deltas = { delta_available: 0, delta_damaged: 0, delta_lost: 0 };
    deltas[deltaKey(move.from)] -= count;
    deltas[deltaKey(move.to)] += count;
    return deltas;
  }
  const available = wholeNumber(form.delta_available || "0");
  const damaged = wholeNumber(form.delta_damaged || "0");
  const lost = wholeNumber(form.delta_lost || "0");
  if (available === null || damaged === null || lost === null) return null;
  return { delta_available: available, delta_damaged: damaged, delta_lost: lost };
}

export function adjustPreview(product: AdminProduct, deltas: Deltas): { before: Counts; after: Counts } {
  const before = { total: product.total_quantity, available: product.available_quantity, damaged: product.damaged_quantity, lost: product.lost_quantity };
  const after = {
    total: before.total + deltas.delta_available + deltas.delta_damaged + deltas.delta_lost,
    available: before.available + deltas.delta_available,
    damaged: before.damaged + deltas.delta_damaged,
    lost: before.lost + deltas.delta_lost,
  };
  return { before, after };
}

/** "Total: 10 → 10 · Available 7 → 6 · Damaged 0 → 1"; damaged/lost only when they change. */
export function previewLine({ before, after }: { before: Counts; after: Counts }) {
  const parts = [`Total: ${before.total} → ${after.total}`, `Available ${before.available} → ${after.available}`];
  if (before.damaged !== after.damaged) parts.push(`Damaged ${before.damaged} → ${after.damaged}`);
  if (before.lost !== after.lost) parts.push(`Lost ${before.lost} → ${after.lost}`);
  return parts.join(" · ");
}

/** Why the adjustment cannot be applied yet, or null when it can. */
export function adjustProblem(deltas: Deltas | null, after: Counts | null): string | null {
  if (!deltas || !after) return "Enter whole numbers.";
  if (Object.values(deltas).some((delta) => Math.abs(delta) > 1_000_000)) return "Adjust each count by at most 1,000,000 units.";
  if (!deltas.delta_available && !deltas.delta_damaged && !deltas.delta_lost) return "Nothing changes yet.";
  const negative = (["available", "damaged", "lost"] as const).find((bucket) => after[bucket] < 0);
  return negative ? `That would leave ${negative} below zero.` : null;
}

export function adjustPayload(form: AdjustmentForm, product: AdminProduct) {
  const deltas = adjustDeltas(form, product) ?? { delta_available: 0, delta_damaged: 0, delta_lost: 0 };
  // The counts the deltas were worked out from. If the item changed meanwhile (another
  // desk, or this same submit arriving twice) the server refuses with 409 stale_count
  // instead of applying the delta on top of different numbers.
  return {
    ...deltas,
    reason: form.reason.trim(),
    expected_available: product.available_quantity,
    expected_damaged: product.damaged_quantity,
    expected_lost: product.lost_quantity,
  };
}

export function needsFixPayload(action: "shelve" | "repair" | "scrap", quantity: number, stock: {
  needs_fix_quantity?: number | null;
  available_quantity?: number | null;
}) {
  const { needs_fix_quantity, available_quantity } = stock;
  return {
    action, quantity,
    ...(typeof needs_fix_quantity === "number" && typeof available_quantity === "number" ? {
      expected_needs_fix: needs_fix_quantity,
      expected_available: available_quantity,
    } : {}),
  };
}
