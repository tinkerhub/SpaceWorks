import type { Key, ReactNode } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

import { useMediaQuery } from "../../lib/useMediaQuery";
import { DataTableCards, type CardColumn, type DataTablePhoneRole } from "./DataTableCards";
import { EmptyState } from "./EmptyState";
import { SkeletonRows } from "./Skeleton";

export type DataTableColumn<T> = {
  key: Extract<keyof T, string> | string; header: ReactNode; render?: (row: T) => ReactNode; sortable?: boolean; className?: string;
  /** Where the column sits in the phone card. Defaults: `actions` for the "actions" key, `title` for the
   *  first other column, `detail` for the rest. */
  phone?: DataTablePhoneRole;
  /** `"low"`: left out of the desktop table while the table's own width is under 56rem (e.g. a
   *  1024px window with the sidebar open), so it fits without scrolling sideways. The data must
   *  stay reachable elsewhere -- another cell, or the row's detail/edit view. Phone cards keep it. */
  priority?: "low";
};

// Static class strings so Tailwind generates them; `@4xl` is the 56rem container breakpoint.
const LOW_PRIORITY = "hidden @4xl:table-cell";
const hideLow = (column: { priority?: "low" }) => (column.priority === "low" ? LOW_PRIORITY : "");

export type { DataTablePhoneRole };

// A 16px native checkbox inside a 44px hit area (DS house target); the negative margin keeps the cell size. The
// mark uses accent ink, the colour that keeps 3:1 against the panel in dark as well as light.
const checkHit = "-m-3.5 inline-flex cursor-pointer p-3.5";
const checkMark = "size-4 cursor-pointer accent-accent-ink";

type SortState = { key: string; direction: "asc" | "desc" };

type DataTableProps<T> = {
  columns: DataTableColumn<T>[]; data: T[]; getRowId?: (row: T) => Key; selectedIds?: Key[];
  onSelectionChange?: (ids: Key[]) => void; loading?: boolean; emptyTitle?: string; emptyDescription?: string; emptyAction?: ReactNode;
  /** Number of placeholder columns while loading; defaults to the table's own columns. */
  skeletonCols?: number;
  /** Names a row's checkbox ("Select Drill press"); defaults to "Select row <id>". */
  rowLabel?: (row: T) => string;
  /** Names the table's scroll region (and the phone card list). */
  caption?: string;
  /** Tighter cell padding for wide tables that must fit the desktop content column. */
  compact?: boolean;
};

export function DataTable<T>({
  columns,
  data,
  getRowId = defaultGetRowId,
  selectedIds,
  onSelectionChange,
  loading = false,
  emptyTitle = "No records",
  emptyDescription,
  emptyAction,
  skeletonCols,
  caption,
  compact = false,
  rowLabel,
}: DataTableProps<T>) {
  const cellX = compact ? "px-3" : "px-4";
  // Below the DS md breakpoint (768px) the rows become stacked cards (DS table: no page overflow; the desktop
  // table needs 640px of its own). Only one structure is rendered, so controls never appear twice in the DOM.
  const phone = useMediaQuery("(max-width: 767.98px)");
  const [sort, setSort] = useState<SortState | null>(null);
  const selectedSet = useMemo(() => new Set(selectedIds ?? []), [selectedIds]);
  const visibleIds = useMemo(() => data.map(getRowId), [data, getRowId]);
  const selectionEnabled = Boolean(selectedIds && onSelectionChange);
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedSet.has(id));
  const someSelected = visibleIds.some((id) => selectedSet.has(id));
  const selectAllRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (selectAllRef.current) selectAllRef.current.indeterminate = someSelected && !allSelected;
  }, [allSelected, someSelected, phone]);

  const sortedData = useMemo(() => {
    if (!sort) return data;
    return [...data].sort((a, b) => compareValues(getCellValue(a, sort.key), getCellValue(b, sort.key), sort.direction));
  }, [data, sort]);

  const toggleSort = (column: DataTableColumn<T>) => {
    if (!column.sortable) return;
    setSort((current) => ({
      key: column.key,
      direction: current?.key === column.key && current.direction === "asc" ? "desc" : "asc",
    }));
  };
  const changeRow = (id: Key, checked: boolean) => {
    const next = new Set(selectedSet);
    checked ? next.add(id) : next.delete(id);
    onSelectionChange?.([...next]);
  };
  const changeAll = (checked: boolean) => {
    const next = new Set(selectedSet);
    visibleIds.forEach((id) => (checked ? next.add(id) : next.delete(id)));
    onSelectionChange?.([...next]);
  };

  // DS P17 empty state: one sentence naming the situation and the next step, announced as a status.
  if (!loading && !data.length) {
    const message = emptyDescription ? `${emptyTitle.replace(/[.!?]$/, "")}. ${emptyDescription}` : emptyTitle;
    return <EmptyState message={message} action={emptyAction} />;
  }
  const selectName = (row: T, id: Key) => (rowLabel ? rowLabel(row) : `Select row ${String(id)}`);

  if (phone) {
    const firstContent = columns.find((column) => column.key !== "actions" && column.phone !== "lead");
    const cardColumns: CardColumn<T>[] = columns.map((column) => ({
      key: column.key,
      header: column.header,
      phone: column.phone ?? (column.key === "actions" ? "actions" : column === firstContent ? "title" : "detail"),
      cell: (row) => (column.render ? column.render(row) : String(getCellValue(row, column.key) ?? "")),
    }));
    const sortable = columns.filter((column) => column.sortable);
    const sortName = (column: DataTableColumn<T>) => (typeof column.header === "string" ? column.header : column.key);
    return (
      <DataTableCards
        columns={cardColumns}
        rows={sortedData}
        getRowId={getRowId}
        rowLabel={selectName}
        loading={loading}
        caption={caption}
        selection={selectionEnabled ? { selected: (id) => selectedSet.has(id), onRow: changeRow, all: allSelected, some: someSelected, onAll: changeAll } : undefined}
        sort={sortable.length ? {
          value: sort ? `${sort.key}:${sort.direction}` : "",
          options: [
            { value: "", label: "Default order" },
            ...sortable.flatMap((column) => [
              { value: `${column.key}:asc`, label: `${sortName(column)}, ascending` },
              { value: `${column.key}:desc`, label: `${sortName(column)}, descending` },
            ]),
          ],
          onChange: (value) => {
            const [key, direction] = value.split(":");
            setSort(key ? { key, direction: direction === "desc" ? "desc" : "asc" } : null);
          },
        } : undefined}
      />
    );
  }

  return (
    <div
      className="sw-scroll-x @container relative w-full min-w-0 overflow-x-auto rounded-lg border border-line"
      role={caption ? "region" : undefined}
      aria-label={caption}
      aria-busy={loading || undefined}
      tabIndex={caption ? 0 : undefined}
    >
      {/* One named loading status for the whole table; the placeholder rows are decorative. */}
      {loading ? <p role="status" className="sr-only">Loading</p> : null}
      <table className="w-full min-w-[640px] border-collapse text-left text-body-ui" aria-busy={loading}>
        {caption ? <caption className="sr-only">{caption}</caption> : null}
        <thead className="bg-panel text-sm text-accent-ink">
          <tr className="border-b border-line">
            {selectionEnabled ? (
              <th className={`w-10 ${cellX} py-3`} scope="col">
                <label className={checkHit}>
                  <input ref={selectAllRef} type="checkbox" className={checkMark} aria-label="Select all rows" checked={allSelected} onChange={(event) => changeAll(event.target.checked)} />
                </label>
              </th>
            ) : null}
            {columns.map((column) => (
              <th
                key={column.key}
                className={`whitespace-nowrap ${cellX} py-3 font-semibold ${hideLow(column)} ${column.className ?? ""}`}
                aria-sort={sort?.key === column.key ? ariaSort(sort.direction) : undefined}
                scope="col"
              >
                {column.sortable ? (
                  <button type="button" className="-mx-1 inline-flex min-h-11 items-center gap-1 rounded-md px-1 font-semibold hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus" onClick={() => toggleSort(column)}>
                    {column.header}
                    <SortIcon direction={sort?.key === column.key ? sort.direction : null} />
                  </button>
                ) : column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {loading ? (
            // DS skeleton: placeholder rows in the final table geometry rather than a centred spinner.
            <SkeletonRows rows={6} cols={skeletonCols ?? columns.length + (selectionEnabled ? 1 : 0)} />
          ) : (
            sortedData.map((row) => {
              const id = getRowId(row);
              const selected = selectionEnabled && selectedSet.has(id);
              return (
                // DS table row: 48px, panel at rest, hover layer, accent-soft when selected (with its checked box).
                <tr key={id} className={`h-12 border-b border-line last:border-b-0 ${selected ? "bg-accent-soft" : "hover:bg-hover"}`}>
                  {selectionEnabled ? (
                    <td className={`${cellX} py-3`}>
                      <label className={checkHit}>
                        <input type="checkbox" className={checkMark} aria-label={selectName(row, id)} checked={selectedSet.has(id)} onChange={(event) => changeRow(id, event.target.checked)} />
                      </label>
                    </td>
                  ) : null}
                  {columns.map((column) => (
                    <td key={column.key} className={`${cellX} py-3 align-middle text-ink ${hideLow(column)} ${column.className ?? ""}`}>
                      {column.render ? column.render(row) : String(getCellValue(row, column.key) ?? "")}
                    </td>
                  ))}
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </div>
  );
}

function SortIcon({ direction }: { direction: "asc" | "desc" | null }) {
  const Icon = direction === "asc" ? ArrowUp : direction === "desc" ? ArrowDown : ArrowUpDown;
  return <Icon aria-hidden="true" className={`size-3.5 ${direction ? "text-ink" : "text-ink-disabled"}`} />;
}

function defaultGetRowId<T>(row: T): Key {
  return (row as { id: Key }).id;
}

function getCellValue<T>(row: T, key: string) {
  return (row as Record<string, unknown>)[key];
}

function ariaSort(direction: "asc" | "desc") {
  return direction === "asc" ? "ascending" : "descending";
}

function compareValues(left: unknown, right: unknown, direction: "asc" | "desc") {
  const order = direction === "asc" ? 1 : -1;
  if (left == null && right == null) return 0;
  if (left == null) return -1 * order;
  if (right == null) return 1 * order;
  if (typeof left === "number" && typeof right === "number") return (left - right) * order;
  return String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: "base" }) * order;
}
