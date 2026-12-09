import { BarChart, ReportTable, StatCards } from "./OperationsReportsParts";

export type InventorySummaryData = {
  products: number;
  assets: number;
  active_loans: number;
  available_quantity: number;
  issued_quantity: number;
  damaged_quantity: number;
  missing_quantity: number;
};

const stockMetrics = [
  ["Available", "available_quantity"],
  ["Issued", "issued_quantity"],
  ["Damaged", "damaged_quantity"],
  ["Missing", "missing_quantity"],
] as const;

const metrics = [
  ["Products", "products"],
  ["Assets", "assets"],
  ["Active loans", "active_loans"],
  ...stockMetrics,
] as const;

export function InventorySummary({ summary }: { summary: InventorySummaryData }) {
  return <>
    <StatCards stats={metrics.map(([label, key]) => [label, summary[key]])} />
    <div className="mt-5">
      <BarChart rows={stockMetrics.map(([label, key]) => ({ label, value: summary[key] ?? 0 }))} valueLabel="units" />
    </div>
    <ReportTable data={{ rows: [["metric", "value"], ...metrics.map(([, key]) => [key, summary[key] ?? 0])] }} />
  </>;
}
