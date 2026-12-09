import { useState, type ReactNode } from "react";

import { Button, Card, DetailDrawer, EmptyState, ErrorText, Pagination, SegmentedControl } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { usePaginatedQuery } from "../../lib/usePaginatedQuery";
import type { Container } from "./panels/ContainersPanelDetail";
import { useInventoryListPage } from "./panels/InventoryListPage";
import { BoxContentsList, type BoxContents } from "./panels/ScannerPanelForms";
import { categoryResults, Panel, StatusWord, type Category, type CategoryListResponse, type Makerspace, useStaffGet } from "./panels/shared";

type ShelfItem = { id: number; name: string; needs_fix_quantity: number; is_archived?: boolean };
type Stocktake = {
  id: number;
  status: string;
  notes: string;
  lines: {
    id: number; product: number; asset: number | null; expected_quantity: number;
    counted_quantity: number | null; variance_quantity: number; condition: string; notes: string;
  }[];
};
type Scan = { id: string; context: string; created_at: string };

function ReadOnlyList({ title, loading, error, empty, children }: {
  title: string;
  loading: boolean;
  error: Error | null;
  empty: boolean;
  children: ReactNode;
}) {
  return (
    <Panel title={title} description="View only">
      <div className="grid gap-3">
        <ErrorText message={error?.message} />
        {loading ? <p role="status">Loading…</p> : null}
        {empty && !loading && !error ? <EmptyState title="No records found" /> : null}
        {children}
      </div>
    </Panel>
  );
}

export function ReadOnlyCategories({ makerspace }: { makerspace: Makerspace }) {
  const categories = useInventoryListPage<Category, CategoryListResponse>(
    ["categories", makerspace.id], `/admin/makerspace/${makerspace.id}/categories`,
  );
  const rows = categoryResults(categories.data);
  return (
    <ReadOnlyList title="Categories" loading={categories.isLoading} error={categories.error} empty={!rows.length}>
      {rows.map((row) => <Card key={row.id}><strong>{row.name}</strong> {row.code}</Card>)}
      {categories.pagination}
    </ReadOnlyList>
  );
}

export function ReadOnlyFixShelf({ makerspace }: { makerspace: Makerspace }) {
  const shelf = useInventoryListPage<ShelfItem>(
    ["needs-fix-shelf", makerspace.id], `/admin/inventory/needs-fix?makerspace=${makerspace.id}`,
  );
  const rows = shelf.data?.results ?? [];
  return (
    <ReadOnlyList title="Fix shelf" loading={shelf.isLoading} error={shelf.error} empty={!rows.length}>
      {rows.map((row) => (
        <Card key={row.id}><strong>{row.name}</strong> · {row.needs_fix_quantity} awaiting repair{row.is_archived ? " · Archived" : ""}</Card>
      ))}
      {shelf.pagination}
    </ReadOnlyList>
  );
}

export function ReadOnlyStocktake({ makerspace }: { makerspace: Makerspace }) {
  const stocktakes = usePaginatedQuery<Stocktake>({
    key: ["stocktakes", makerspace.id], path: `/admin/makerspace/${makerspace.id}/stocktakes`,
  });
  const [selected, setSelected] = useState<number | null>(null);
  const detail = useStaffGet<Stocktake>(["stocktake-detail", selected], `/admin/stocktakes/${selected}`, selected !== null);
  return (
    <ReadOnlyList title="Stocktake" loading={stocktakes.isLoading} error={stocktakes.error} empty={!stocktakes.results.length}>
      {stocktakes.results.map((row) => (
        <Card key={row.id} className="flex flex-wrap items-center justify-between gap-2">
          <span>#{row.id} · {row.notes || "Stocktake"}</span>
          <StatusWord status={row.status} />
          <Button size="sm" onClick={() => setSelected(row.id)}>View stocktake #{row.id}</Button>
        </Card>
      ))}
      <Pagination page={stocktakes.page} totalPages={stocktakes.totalPages} onChange={stocktakes.setPage} count={stocktakes.count} pageSize={stocktakes.pageSize} />
      <DetailDrawer open={selected !== null} title={`Stocktake #${selected}`} onClose={() => setSelected(null)}>
        <ErrorText message={detail.error?.message} />
        {detail.isLoading ? <p role="status">Loading count…</p> : null}
        {detail.data?.lines.length === 0 ? <EmptyState title="No count lines" /> : null}
        <ul className="grid gap-2">
          {detail.data?.lines.map((line) => (
            <li key={line.id} className="rounded-lg border border-line p-3 text-body-ui">
              {line.asset ? `Unit #${line.asset}` : `Product #${line.product}`} · Expected {line.expected_quantity} · Counted {line.counted_quantity ?? "—"}
              {line.notes ? <p>{line.notes}</p> : null}
            </li>
          ))}
        </ul>
      </DetailDrawer>
    </ReadOnlyList>
  );
}

export function ReadOnlyContainers({ makerspace }: { makerspace: Makerspace }) {
  const containers = usePaginatedQuery<Container>({
    key: ["containers", makerspace.id], path: `/admin/makerspace/${makerspace.id}/containers`,
  });
  const [container, setContainer] = useState<Container | null>(null);
  return (
    <ReadOnlyList title="Containers" loading={containers.isLoading} error={containers.error} empty={!containers.results.length}>
      {containers.results.map((box) => (
        <Card key={box.id} className="flex flex-wrap items-center justify-between gap-2">
          <span><strong>{box.label}</strong>{box.location ? ` · ${box.location}` : ""}</span>
          <Button size="sm" onClick={() => setContainer(box)}>View {box.label}</Button>
        </Card>
      ))}
      <Pagination page={containers.page} totalPages={containers.totalPages} onChange={containers.setPage} count={containers.count} pageSize={containers.pageSize} />
      <DetailDrawer open={container !== null} title={container?.label ?? "Container"} onClose={() => setContainer(null)}>
        {container ? <ReadOnlyContainerDetail key={container.id} container={container} /> : null}
      </DetailDrawer>
    </ReadOnlyList>
  );
}

function ReadOnlyContainerDetail({ container }: { container: Container }) {
  const [tab, setTab] = useState<"contents" | "history">("contents");
  const contents = useStaffGet<BoxContents & { children?: Container[] }>(
    ["container-contents", container.id], `/admin/containers/${container.id}/contents`, tab === "contents",
  );
  const history = useStaffGet<{ scans: Scan[] }>(
    ["container-history", container.id], `/admin/containers/${container.id}/history`, tab === "history",
  );
  const active = tab === "contents" ? contents : history;
  return (
    <div className="grid gap-4">
      {container.description ? <p>{container.description}</p> : null}
      <SegmentedControl ariaLabel="Container detail" value={tab} onValueChange={setTab}
        options={[{ value: "contents", label: "Contents" }, { value: "history", label: "History" }]} />
      <ErrorText message={active.error?.message} />
      {active.isLoading ? <p role="status">Loading…</p> : null}
      {tab === "contents" && contents.data ? (
        <>
          <BoxContentsList contents={contents.data} />
          {contents.data.children?.map((box) => <p key={box.id}>{box.label}</p>)}
        </>
      ) : null}
      {tab === "history" && history.data ? (
        history.data.scans.length ? (
          <ul className="grid gap-2">
            {history.data.scans.map((scan) => <li key={scan.id}><StatusWord status={scan.context} /> · {formatDateTime(scan.created_at)}</li>)}
          </ul>
        ) : <EmptyState title="No scans recorded" />
      ) : null}
    </div>
  );
}
