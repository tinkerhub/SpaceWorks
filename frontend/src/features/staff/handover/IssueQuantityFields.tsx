import { Field, Input, Textarea } from "../../../components/ui";

export type IssueQuantities = Record<number, number>;
export const SHORT_REASON_LIMIT = 500;

export function issueQuantity(value: string | undefined, max: number) {
  return value === undefined ? max : value.trim() ? Number(value) : NaN;
}

export function validIssueQuantity(quantity: number, max: number) {
  return Number.isInteger(quantity) && quantity >= 0 && quantity <= max;
}

export function IssueQuantityField({ name, max, value, disabled, onChange }: {
  name: string; max: number; value?: string; disabled?: boolean; onChange: (value: string) => void;
}) {
  return (
    <Field label="Handing over">
      <Input aria-label={`Handing over ${name}`} type="number" inputMode="numeric" min={0} max={max}
        value={value ?? max} required disabled={disabled} onChange={(event) => onChange(event.target.value)} />
    </Field>
  );
}

export function ShortReasonField({ value, disabled, onChange }: {
  value: string; disabled?: boolean; onChange: (value: string) => void;
}) {
  return (
    <Field label="Reason for giving fewer">
      <Textarea required rows={2} maxLength={SHORT_REASON_LIMIT} disabled={disabled}
        value={value} onChange={(event) => onChange(event.target.value)} />
    </Field>
  );
}
