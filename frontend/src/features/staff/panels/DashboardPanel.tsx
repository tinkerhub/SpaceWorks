import { Callout, StatTile } from "../../../components/ui";
import { moduleEnabled } from "../../../lib/modules";
import { staffTabPath } from "../staffTabs";
import { errorText, Panel, useStaffGet, type Makerspace } from "./shared";

type DashboardCounts = {
  scope_mode: "machine" | "full";
  overdue_loans?: number;
  pending_requests?: number;
  awaiting_issue?: number;
  open_problem_reports?: number;
  low_stock?: number;
  pending_prints?: number;
  active_prints?: number;
  prints_awaiting_collection?: number;
  failed_emails?: number;
  stocktakes_awaiting_approval?: number;
  warranty_expiring?: number;
  maintenance_overdue?: number;
  pending_payments?: number;
};

// `actionNeeded` tiles turn into the tinted "needs you" StatTile while their count is
// above zero; `danger` keeps the number in the danger colour when something is actually
// wrong. Everything else stays a calm, neutral tile.
type Tile = {
  key: Exclude<keyof DashboardCounts, "scope_mode">;
  label: string;
  actionNeeded: boolean;
  danger?: boolean;
  hint: string;
  // The optional module the count belongs to. A tile for a switched-off module is a
  // permanent zero for a surface that no longer exists, so it is not rendered.
  module?: string;
  // The console tab where the counted things are worked. The tile links there only when
  // the actor can open that tab -- the same `allowedTabs` list the sidebar renders.
  tab?: string;
};

const TILES: Tile[] = [
  { key: "overdue_loans", label: "Overdue loans", actionNeeded: true, danger: true, hint: "Past their return date", tab: "accountability" },
  { key: "pending_requests", label: "Pending requests", actionNeeded: true, hint: "Waiting for a review", tab: "requests" },
  { key: "awaiting_issue", label: "Awaiting issue", actionNeeded: true, hint: "Accepted, not handed out yet", tab: "requests" },
  { key: "open_problem_reports", label: "Problem reports", actionNeeded: true, danger: true, hint: "Open and unresolved", tab: "accountability" },
  // Counts available == 0 server-side, a subset of Inventory's "Low stock" filter (<= 20%),
  // so the label stays "Out of stock" and the hint names the filter that shows them.
  { key: "low_stock", label: "Out of stock", actionNeeded: true, danger: true, hint: "Nothing left to lend; see Low stock in Inventory", tab: "inventory" },
  { key: "pending_prints", label: "Pending prints", actionNeeded: false, hint: "In the print queue", module: "printing", tab: "machines" },
  { key: "active_prints", label: "Active prints", actionNeeded: false, hint: "Printing now", module: "printing", tab: "machines" },
  { key: "prints_awaiting_collection", label: "Ready to collect", actionNeeded: false, hint: "Finished prints", module: "printing", tab: "machines" },
  { key: "failed_emails", label: "Failed emails", actionNeeded: true, danger: true, hint: "Couldn't be delivered", tab: "email-logs" },
  { key: "stocktakes_awaiting_approval", label: "Stocktakes awaiting approval", actionNeeded: true, hint: "Counted, need sign-off", module: "stocktake", tab: "stocktake" },
  { key: "warranty_expiring", label: "Warranties expiring", actionNeeded: true, hint: "Within the warning window", tab: "warranty" },
  { key: "maintenance_overdue", label: "Maintenance overdue", actionNeeded: true, danger: true, hint: "Past the service date", module: "maintenance", tab: "machines" },
  { key: "pending_payments", label: "Pending payments", actionNeeded: true, hint: "Waiting to be reconciled", module: "payments", tab: "payments" },
];

const MACHINE_TILE_KEYS = new Set<Tile["key"]>([
  "pending_prints",
  "active_prints",
  "prints_awaiting_collection",
  "warranty_expiring",
  "maintenance_overdue",
]);

type DashboardPanelProps = {
  makerspace: Makerspace;
  canManageMakerspace: boolean;
  /** The sidebar's tab list; a tile links to its tab only when it is in here. */
  allowedTabs?: readonly string[];
  singleTenantLocked?: boolean;
};

export function DashboardPanel({ makerspace, canManageMakerspace, allowedTabs = [], singleTenantLocked = false }: DashboardPanelProps) {
  const dashboard = useStaffGet<DashboardCounts>(
    ["dashboard", makerspace.id],
    `/admin/makerspace/${makerspace.id}/dashboard`,
  );
  const tiles = TILES.filter((tile) => (
    (dashboard.data?.scope_mode !== "machine" || MACHINE_TILE_KEYS.has(tile.key))
    && (tile.key !== "open_problem_reports" || allowedTabs.includes("accountability"))
    && (tile.key !== "pending_payments" || canManageMakerspace)
    && (!tile.module || moduleEnabled(makerspace.enabled_modules, tile.module))
  ));
  const countOf = (tile: Tile) => dashboard.data?.[tile.key] ?? 0;
  const needsAttention = (tile: Tile) => tile.actionNeeded && countOf(tile) > 0;
  // Tiles that need someone lead; the rest keep their declared order (sort is stable).
  const ordered = [...tiles].sort((a, b) => Number(needsAttention(b)) - Number(needsAttention(a)));
  // The dashboard is never shown to a handover-only console, so the /admin base applies.
  const hrefOf = (tile: Tile) => (tile.tab && allowedTabs.includes(tile.tab)
    ? staffTabPath(tile.tab, false, makerspace.slug, singleTenantLocked)
    : undefined);

  return (
    <Panel title="Dashboard" description={`What needs attention at ${makerspace.name} right now.`}>
      {dashboard.error ? (
        <Callout tone="danger" role="alert" title="Couldn't load the dashboard" className="mb-4">
          {errorText(dashboard.error, "Try again in a moment.")}
        </Callout>
      ) : null}
      {/* DS dashboard: stat tiles sit two across on phones, four from lg. */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-busy={dashboard.isLoading || undefined}>
        {ordered.map((tile) => (
          <StatTile
            key={tile.key}
            label={tile.label}
            value={dashboard.isLoading ? <ValuePlaceholder /> : countOf(tile)}
            hint={tile.hint}
            tone={needsAttention(tile) ? (tile.danger ? "danger" : "attention") : "default"}
            to={hrefOf(tile)}
          />
        ))}
      </div>
    </Panel>
  );
}

/** Still placeholder (DS skeleton: no pulse) where the number will land; a span so it sits inside the tile's value line. */
function ValuePlaceholder() {
  return <span aria-hidden="true" data-skeleton="" className="sw-skeleton inline-block h-8 w-12 rounded-md align-middle" />;
}
