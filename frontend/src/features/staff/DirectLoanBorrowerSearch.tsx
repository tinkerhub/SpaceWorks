import { Button, Field, Input, Pagination } from "../../components/ui";
import { BORROWERS_PER_PAGE } from "./directLoanRoster";

export function DirectLoanBorrowerSearch({ label, value, count, page, disabled, onChange, onSearch, onPage }: {
  label: string;
  value: string;
  count: number;
  page: number;
  disabled: boolean;
  onChange: (value: string) => void;
  onSearch: () => void;
  onPage: (page: number) => void;
}) {
  return (
    <>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); onSearch(); }}>
        <Field label={label} className="min-w-0 flex-1">
          <Input maxLength={200} value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)} />
        </Field>
        <Button type="submit" disabled={disabled}>Search</Button>
      </form>
      <Pagination page={page} totalPages={Math.max(1, Math.ceil(count / BORROWERS_PER_PAGE))} disabled={disabled}
        onChange={onPage} count={count} pageSize={BORROWERS_PER_PAGE} />
    </>
  );
}
