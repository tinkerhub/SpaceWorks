import { Button, ErrorText, Field, Input } from "../../../../components/ui";
import type { MachineConsumable } from "../../machinesApi";
import { validServiceQuantity } from "./serviceActionValidation";

export function validConsumption(item: MachineConsumable, value: string) {
  if (!value.trim()) return true;
  return validServiceQuantity(value, item.measurement === "count" ? 1 : 0.01) &&
    (item.measurement !== "count" || Number.isInteger(Number(value))) &&
    Number(value) <= Number(item.measurement === "count" ? item.available : item.remaining);
}

export function ServiceConsumptionFields({ items, values, pending, onChange }: {
  items: MachineConsumable[]; values: Record<number, string>; pending: boolean;
  onChange: (id: number, value: string) => void;
}) {
  const removed = Object.entries(values).filter(([id, value]) => value.trim() && !items.some((item) => item.id === Number(id)));
  if (!items.length && !removed.length) return null;
  return (
    <fieldset disabled={pending} className="grid gap-3 sm:grid-cols-2">
      <legend className="mb-2 text-label text-ink">Linked consumables used</legend>
      {removed.map(([id, value]) => <div key={id}>
        <p className="text-body-ui text-ink-secondary">Unavailable consumable #{id} · {value}</p>
        <Button size="sm" variant="quiet" onClick={() => onChange(Number(id), "")}>Clear amount for consumable #{id}</Button>
      </div>)}
      {items.map((item) => {
        const count = item.measurement === "count";
        const label = item.product_name || item.label;
        const max = count ? item.available : item.remaining;
        const value = values[item.id] ?? "";
        if (count && max === null) {
          return <div key={item.id}>
            <p className="text-body-ui text-ink-secondary">{label} is unavailable. Update its link to an active quantity-tracked item.</p>
            {value.trim() ? <Button size="sm" variant="quiet" onClick={() => onChange(item.id, "")}>Clear amount for {label}</Button> : null}
          </div>;
        }
        return (
          <Field key={item.id} label={`${label} (${count ? "units" : "g"})`}
            helperText={`${max ?? 0} available`}>
            <Input inputMode={count ? "numeric" : "decimal"} value={value}
              aria-invalid={!validConsumption(item, value) || undefined}
              onChange={(event) => onChange(item.id, event.target.value)} />
          </Field>
        );
      })}
    </fieldset>
  );
}

export function ConsumptionReadError({ error }: { error: unknown }) {
  return error ? <ErrorText message="Couldn't load linked consumables. Refresh the job before recording their use." /> : null;
}
