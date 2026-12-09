import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ScanLine } from "lucide-react";

import {
  Button, Dropdown, EmptyState, ErrorText, Field, Input, SectionHeading, SegmentedControl, SkeletonRows,
  Table, TBody, TD, TH, THead, TR, useToast,
} from "../../../components/ui";
import QrScanner from "../../../components/ui/QrScanner";
import { staffRequest } from "../../../lib/api";
import { useMediaQuery } from "../../../lib/useMediaQuery";
import { errorText, type Makerspace, useStaffGet } from "./shared";

export type StocktakeRow = { id: number; status: string; notes: string; container: number | null; can_approve: boolean; can_apply: boolean };
export type SkippedLine = { line_id: number; product_id: number | null; asset_id: number | null; label: string; reason: string };
type StocktakeLine = {
  id: number;
  product: number | null;
  asset: number | null;
  expected_quantity: number;
  counted_quantity: number;
  variance_quantity: number;
  condition: string;
  container: number | null;
  notes: string;
};
export type StocktakeDetail = StocktakeRow & { lines: StocktakeLine[] };
type ProductOption = { id: number; name: string; tracking_mode: string; box?: number | null };
export type ContainerOption = { id: number; label: string; location?: string };
type AssetOption = { id: number; asset_tag: string; status: string; box?: number | null };
type StocktakeScanResult = {
  type: "box" | "asset" | "product";
  container_id?: number | null;
  asset_id?: number;
  product_id?: number;
  label?: string;
  asset_tag?: string;
  name?: string;
  product?: string;
  status?: string;
  tracking_mode?: string;
};

const CONDITIONS = ["available", "damaged", "lost", "unknown"];
const COUNTABLE_ASSET_STATUSES = ["available", "damaged", "lost"];
const LINE_COLUMNS = ["Item", "Container", "Expected", "Counted", "Variance", "Condition", "Notes"];
const sentence = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);
function withScan<T extends { id: number }>(results: T[] = [], scan: T | null): T[] {
  return scan ? [scan, ...results.filter(({ id }) => id !== scan.id)] : results;
}

// The count step is what moves a stocktake forward and produces the variance the Apply
// step adjusts on - without it a stocktake has zero lines and Apply is a no-op. Records
// a counted quantity per product, then shows expected/counted/variance from the detail.
export function CountSection({ makerspace, stocktakeId }: { makerspace: Makerspace; stocktakeId: number }) {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [mode, setMode] = useState<"product" | "asset">("product");
  const [productId, setProductId] = useState("");
  const [assetId, setAssetId] = useState("");
  const [containerId, setContainerId] = useState("");
  const [counted, setCounted] = useState("0");
  const [condition, setCondition] = useState("available");
  const [notes, setNotes] = useState("");
  const [scanning, setScanning] = useState(false);
  const [scanNote, setScanNote] = useState<{ text: string; ok: boolean } | null>(null);
  const [scannedProduct, setScannedProduct] = useState<ProductOption | null>(null);
  const [scannedAsset, setScannedAsset] = useState<AssetOption | null>(null);
  const [scannedContainer, setScannedContainer] = useState<ContainerOption | null>(null);
  // Counting happens at the shelf, often on a phone: below sm each recorded line is a card.
  const phone = useMediaQuery("(max-width: 639.98px)");
  const detail = useStaffGet<StocktakeDetail>(["stocktake-detail", stocktakeId], `/admin/stocktakes/${stocktakeId}`);
  const sessionContainer = detail.data?.container;
  const lineContainer = sessionContainer ?? (Number(containerId) || null);
  const products = useStaffGet<{ results: ProductOption[] }>(["inventory-all", makerspace.id], `/admin/makerspace/${makerspace.id}/inventory?page_size=1000`);
  const containers = useStaffGet<{ results: ContainerOption[] }>(["stocktake-containers", makerspace.id], `/admin/makerspace/${makerspace.id}/containers?page_size=1000`);
  const assets = useStaffGet<{ results: AssetOption[] }>(["stocktake-assets", productId], productId ? `/admin/inventory/${productId}/assets?page_size=1000` : "", Boolean(productId));
  const productRows = withScan(products.data?.results, scannedProduct);
  const listedAsset = assets.data?.results.find(({ id }) => id === scannedAsset?.id);
  const assetRows = withScan(assets.data?.results, scannedProduct?.id === Number(productId) && !listedAsset ? scannedAsset : null);
  const containerRows = withScan(containers.data?.results, scannedContainer);
  const productName = (id: number | null) => productRows.find((product) => product.id === id)?.name ?? (id ? `#${id}` : "-");
  const assetName = (id: number | null) => assetRows.find((asset) => asset.id === id)?.asset_tag ?? (id ? `Asset #${id}` : "-");
  const containerName = (id: number | null) => containerRows.find((container) => container.id === id)?.label ?? (id ? `Container #${id}` : "-");

  const record = useMutation({
    mutationFn: () => {
      const payload = {
        ...(mode === "asset" ? { asset_id: Number(assetId) } : { product_id: Number(productId) }),
        ...(lineContainer !== null ? { container_id: lineContainer } : {}),
        counted_quantity: Number(counted),
        condition,
        notes,
      };
      return staffRequest(`/admin/stocktakes/${stocktakeId}/count-lines`, { method: "POST", body: JSON.stringify(payload) });
    },
    onSuccess: () => {
      setProductId("");
      setAssetId("");
      setContainerId("");
      setCounted("0");
      setNotes("");
      setScanNote(null);
      queryClient.invalidateQueries({ queryKey: ["stocktake-detail", stocktakeId] });
      queryClient.invalidateQueries({ queryKey: ["stocktakes", makerspace.id] });
      showToast("Count recorded", { tone: "success" });
    },
    onError: (error) => showToast(errorText(error, "Couldn't record the count"), { tone: "error" }),
  });
  const handleScan = async (payload: string) => {
    try {
      const result = await staffRequest<StocktakeScanResult>(`/admin/stocktakes/${stocktakeId}/resolve-scan`, {
        method: "POST",
        body: JSON.stringify({ payload }),
      });
      let message = `Scanned ${result.asset_tag || result.name || result.label || payload}`;
      if (result.type === "asset" && result.asset_id && result.product_id) {
        if (!result.status || !COUNTABLE_ASSET_STATUSES.includes(result.status)) {
          throw new Error("Only available, damaged, or lost assets can be counted.");
        }
        if (lineContainer !== null && result.container_id !== undefined && result.container_id !== lineContainer) {
          throw new Error("This asset is outside the selected container.");
        }
        setScannedProduct({ id: result.product_id, name: result.product || `#${result.product_id}`, tracking_mode: "individual" });
        setScannedAsset({ id: result.asset_id, asset_tag: result.asset_tag || `Asset #${result.asset_id}`,
          status: result.status, box: result.container_id });
        setMode("asset");
        setProductId(String(result.product_id));
        setAssetId(String(result.asset_id));
      } else if (result.type === "product" && result.product_id) {
        const product = result.tracking_mode && result.container_id !== undefined
          ? { id: result.product_id, name: result.name || `#${result.product_id}`, tracking_mode: result.tracking_mode, box: result.container_id }
          : await staffRequest<ProductOption>(`/admin/inventory/${result.product_id}`);
        const individual = product.tracking_mode === "individual";
        if (!individual && lineContainer !== null && product.box !== lineContainer) {
          throw new Error("This item is outside the selected container.");
        }
        setMode(individual ? "asset" : "product");
        setScannedProduct(product);
        setScannedAsset(null);
        setProductId(String(result.product_id));
        setAssetId("");
        if (individual) message = `${product.name} is tracked by unit. Scan or select an actual asset to record its count.`;
      } else if (result.type === "box" && result.container_id) {
        if (sessionContainer && result.container_id !== sessionContainer) {
          throw new Error("This container is outside the stocktake scope.");
        }
        setScannedContainer({ id: result.container_id, label: result.label || `Container #${result.container_id}` });
        setContainerId(String(result.container_id));
      }
      setScanNote({ text: message, ok: true });
    } catch (error) {
      setScanNote({ text: errorText(error, "Couldn't resolve scanned QR"), ok: false });
    }
    setScanning(false);
  };
  const lines = detail.data?.lines ?? [];
  const productOptions = productRows.filter((product) => mode === "asset"
    ? product.tracking_mode === "individual"
    : product.tracking_mode === "quantity" && (lineContainer === null || product.box === lineContainer));
  const assetOptions = assetRows.filter((asset) => COUNTABLE_ASSET_STATUSES.includes(asset.status)
    // A legacy scan omits the box. Its scoped count endpoint validates container membership.
    && (lineContainer === null || asset.box === lineContainer || (asset === scannedAsset && asset.box === undefined)));
  const count = Number(counted);
  const validCount = counted.trim() !== "" && Number.isInteger(count) && count >= 0 && count <= (mode === "asset" ? 1 : 1_000_000);
  const selected = mode === "asset" ? assetOptions.some((asset) => asset.id === Number(assetId))
    : productOptions.some((product) => product.id === Number(productId));
  const canSave = Boolean(detail.data) && validCount && selected;
  const containerField = (
    <Field label="Line container">
      <Dropdown value={lineContainer === null ? "" : String(lineContainer)} disabled={Boolean(sessionContainer)} onChange={(event) => setContainerId(event.target.value)}>
        {sessionContainer ? <option value={sessionContainer}>{containerName(sessionContainer)}</option> : (
          <>
            <option value="">No container</option>
            {containerRows.map((container) => <option key={container.id} value={container.id}>{container.label}</option>)}
          </>
        )}
      </Dropdown>
    </Field>
  );

  return (
    <div className="grid gap-6">
      <div className="grid gap-4">
        <SegmentedControl
          ariaLabel="Count type"
          value={mode}
          onValueChange={(next) => { setMode(next); setProductId(""); setAssetId(""); }}
          options={[{ value: "product", label: "Product" }, { value: "asset", label: "Asset" }]}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={mode === "asset" ? "Product for asset" : "Product"}>
            <Dropdown value={productId} disabled={products.isLoading && !scannedProduct} onChange={(event) => { setProductId(event.target.value); setAssetId(""); }}>
              <option value="">Select product</option>
              {productOptions.map((product) => <option key={product.id} value={product.id}>{product.name}</option>)}
            </Dropdown>
          </Field>
          {mode === "asset" ? (
            <Field label="Asset">
              <Dropdown value={assetId} disabled={!productId || (assets.isLoading && !assetOptions.length)} onChange={(event) => setAssetId(event.target.value)}>
                <option value="">Select asset</option>
                {assetOptions.map((asset) => <option key={asset.id} value={asset.id}>{asset.asset_tag} ({asset.status})</option>)}
              </Dropdown>
            </Field>
          ) : containerField}
          <Field label="Counted" helperText={mode === "asset" ? "Enter 0 if missing or 1 if counted." : undefined}>
            <Input type="number" min="0" max={mode === "asset" ? 1 : 1_000_000} inputMode="numeric" value={counted} onChange={(event) => setCounted(event.target.value)} />
          </Field>
          <Field label="Condition">
            <Dropdown value={condition} onChange={(event) => setCondition(event.target.value)}>
              {CONDITIONS.map((value) => <option key={value} value={value}>{sentence(value)}</option>)}
            </Dropdown>
          </Field>
          {mode === "asset" ? containerField : null}
          <Field label="Line notes" optional className={mode === "asset" ? undefined : "sm:col-span-2"}>
            <Input value={notes} onChange={(event) => setNotes(event.target.value)} />
          </Field>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <Button startIcon={<ScanLine />} onClick={() => setScanning(true)}>Scan QR</Button>
          <Button variant="primary" disabled={!canSave} loading={record.isPending} loadingLabel="Saving…" onClick={() => record.mutate()}>Record count</Button>
        </div>
        {scanNote ? (
          scanNote.ok ? <p role="status" className="text-body-ui text-ink-muted">{scanNote.text}</p> : <ErrorText message={scanNote.text} />
        ) : null}
        {record.isError ? <ErrorText message={record.error.message} /> : null}
      </div>
      {scanning ? <QrScanner onClose={() => setScanning(false)} onScan={handleScan} /> : null}

      <section className="grid gap-3">
        <SectionHeading as="h3" title="Recorded counts" />
        {detail.error instanceof Error ? <ErrorText message={detail.error.message} /> : null}
        {!detail.isLoading && !lines.length ? (
          <EmptyState title="No counts recorded yet" description="Pick an item above, or scan its QR, and record what is on the shelf." />
        ) : phone ? (
          detail.isLoading ? <p className="rounded-lg border border-line bg-canvas p-4 text-body-ui text-ink-muted" aria-busy="true">Loading counts…</p> : (
            <ul aria-label="Recorded counts" className="grid gap-3">
              {lines.map((line) => (
                <li key={line.id} className="grid min-w-0 gap-3 rounded-lg border border-line bg-canvas p-4 [overflow-wrap:anywhere]">
                  <p className="font-semibold text-ink">{line.asset ? assetName(line.asset) : productName(line.product)}</p>
                  <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-body-ui">
                    <dt className="text-ink-muted">Container</dt>
                    <dd className="min-w-0 text-ink">{containerName(line.container)}</dd>
                    <dt className="text-ink-muted">Expected</dt>
                    <dd className="tabular-nums text-ink">{line.expected_quantity}</dd>
                    <dt className="text-ink-muted">Counted</dt>
                    <dd className="tabular-nums text-ink">{line.counted_quantity}</dd>
                    <dt className="text-ink-muted">Variance</dt>
                    <dd className={line.variance_quantity === 0 ? "tabular-nums text-ink-muted" : "font-semibold tabular-nums text-danger-fg"}>{line.variance_quantity}</dd>
                    <dt className="text-ink-muted">Condition</dt>
                    <dd className="text-ink">{sentence(line.condition)}</dd>
                    <dt className="text-ink-muted">Notes</dt>
                    <dd className="min-w-0 text-ink">{line.notes || "-"}</dd>
                  </dl>
                </li>
              ))}
            </ul>
          )
        ) : (
          <Table label="Recorded counts" className="min-w-[720px]">
            <THead><tr>{LINE_COLUMNS.map((column) => <TH key={column}>{column}</TH>)}</tr></THead>
            <TBody>
              {detail.isLoading ? <SkeletonRows rows={3} cols={LINE_COLUMNS.length} /> : lines.map((line) => (
                <TR key={line.id}>
                  <TD><span className="block max-w-48 break-words">{line.asset ? assetName(line.asset) : productName(line.product)}</span></TD>
                  <TD>{containerName(line.container)}</TD>
                  <TD className="tabular-nums">{line.expected_quantity}</TD>
                  <TD className="tabular-nums">{line.counted_quantity}</TD>
                  <TD className={line.variance_quantity === 0 ? "tabular-nums text-ink-muted" : "font-semibold tabular-nums text-danger-fg"}>{line.variance_quantity}</TD>
                  <TD>{sentence(line.condition)}</TD>
                  <TD><span className="block max-w-56 break-words">{line.notes || "-"}</span></TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </section>
    </div>
  );
}
