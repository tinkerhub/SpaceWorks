import type { Key, ReactNode } from "react";
import { useId } from "react";

import { Skeleton } from "./Skeleton";

/**
 * How a column shows in the phone card (DS table "phone roles"): `lead` sits beside the title
 * (a thumbnail), `title` is the card's heading, `status` joins a chip row, `detail` is a
 * labelled line (the default), `actions` is the full-width row at the bottom. `hidden` is only
 * for a column that repeats something already on the card; never hide an essential field.
 */
export type DataTablePhoneRole = "lead" | "title" | "status" | "detail" | "actions" | "hidden";

export type CardColumn<T> = { key: string; header: ReactNode; phone: DataTablePhoneRole; cell: (row: T) => ReactNode };

type SortOption = { value: string; label: string };

type DataTableCardsProps<T> = {
  columns: CardColumn<T>[];
  rows: T[];
  getRowId: (row: T) => Key;
  /** The row checkbox's accessible name. */
  rowLabel: (row: T, id: Key) => string;
  loading: boolean;
  caption?: string;
  selection?: {
    selected: (id: Key) => boolean;
    onRow: (id: Key, checked: boolean) => void;
    all: boolean;
    some: boolean;
    onAll: (checked: boolean) => void;
  };
  sort?: { value: string; options: SortOption[]; onChange: (value: string) => void };
};

// The checkbox keeps a 44px hit area (DS house target) without growing the card; accent ink keeps the mark 3:1.
const checkHit = "-m-3 inline-flex min-h-11 min-w-11 cursor-pointer items-center justify-center p-3";
const checkMark = "size-4 cursor-pointer accent-accent-ink";

/**
 * The phone layout of DataTable: one card per row with every column kept, laid out by its
 * phone role. Sorting moves to a select and select-all to a checkbox above the list, so no
 * table feature is lost below the md breakpoint.
 */
export function DataTableCards<T>({ columns, rows, getRowId, rowLabel, loading, caption, selection, sort }: DataTableCardsProps<T>) {
  const sortId = useId();
  const by = (role: DataTablePhoneRole) => columns.filter((column) => column.phone === role);
  const [lead, titles, statuses, details, actions] = [by("lead"), by("title"), by("status"), by("detail"), by("actions")];

  return (
    <div className="grid min-w-0 gap-3" aria-busy={loading || undefined}>
      {selection || sort ? (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          {selection ? (
            <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 text-sm font-semibold text-ink">
              <input
                type="checkbox"
                className={checkMark}
                checked={selection.all}
                ref={(node) => { if (node) node.indeterminate = selection.some && !selection.all; }}
                onChange={(event) => selection.onAll(event.target.checked)}
              />
              Select all
            </label>
          ) : null}
          {sort ? (
            <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
              <label htmlFor={sortId} className="shrink-0 text-sm font-semibold text-ink">Sort by</label>
              <select id={sortId} className="desk-input min-w-0 flex-1 sm:flex-none" value={sort.value} onChange={(event) => sort.onChange(event.target.value)}>
                {sort.options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
              </select>
            </div>
          ) : null}
        </div>
      ) : null}
      {loading ? (
        // DS skeleton: one named status, then decorative cards in the final card geometry.
        <div className="grid min-w-0 gap-3">
          <p role="status" className="sr-only">Loading</p>
          {[0, 1, 2].map((index) => (
            <div key={index} aria-hidden="true" className="grid gap-3 rounded-lg border border-line bg-panel p-4">
              <Skeleton className="h-5 w-2/3" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          ))}
        </div>
      ) : (
        <ul aria-label={caption} className="grid min-w-0 gap-3">
          {rows.map((row) => {
            const id = getRowId(row);
            const selected = selection?.selected(id) ?? false;
            return (
              // A selected card takes the DS selected-row ground (accent-soft) beside its checked box.
              <li key={id} className={`grid min-w-0 gap-3 rounded-lg border border-line p-4 [overflow-wrap:anywhere] ${selected ? "bg-accent-soft" : "bg-panel"}`}>
                <div className="flex min-w-0 items-start gap-3">
                  {selection ? (
                    <label className={checkHit}>
                      <input type="checkbox" className={checkMark} aria-label={rowLabel(row, id)} checked={selected} onChange={(event) => selection.onRow(id, event.target.checked)} />
                    </label>
                  ) : null}
                  {lead.map((column) => <div key={column.key} className="shrink-0">{column.cell(row)}</div>)}
                  <div className="grid min-w-0 flex-1 gap-1">
                    {titles.map((column) => <div key={column.key} className="min-w-0 font-semibold text-ink">{column.cell(row)}</div>)}
                    {statuses.length ? (
                      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                        {statuses.map((column) => <span key={column.key} className="inline-flex min-w-0">{column.cell(row)}</span>)}
                      </div>
                    ) : null}
                  </div>
                </div>
                {details.length ? (
                  <dl className="grid min-w-0 grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-body-ui">
                    {details.map((column) => (
                      <div key={column.key} className="contents">
                        <dt className="text-ink-muted">{column.header}</dt>
                        <dd className="min-w-0 text-right text-ink">{column.cell(row)}</dd>
                      </div>
                    ))}
                  </dl>
                ) : null}
                {actions.length ? (
                  <div className="flex min-w-0 flex-wrap gap-2 border-t border-line pt-3">
                    {actions.map((column) => <div key={column.key} className="min-w-0">{column.cell(row)}</div>)}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
