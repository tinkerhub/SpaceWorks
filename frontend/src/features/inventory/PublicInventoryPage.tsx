import { useMemo, useState } from "react";
import type { FormEvent } from "react";

import { MakerspaceSiteHeader } from "../../components/chrome/PublicHeaders";
import { PublicContainer, PublicShell } from "../../components/chrome/PublicShell";
import { StaggerGroup } from "../../components/delight/StaggerGroup";
import { MakerspaceBrand } from "../../components/MakerspaceBrand";
import { MakerspaceMapLink } from "../../components/MakerspaceMapLink";
import { Button, Chip, Field, PageHeader, Pagination, SearchInput } from "../../components/ui";
import { featureEnabled } from "../../lib/features";
import { useModules } from "../../lib/modules";
import type { Product, RequestCartItem } from "../../types/inventory";
import { MAX_REQUEST_LINES, MAX_REQUEST_QUANTITY } from "./borrowRequestLimits";
import { ProductCard } from "./ProductCard";
import { ProductQuickViewModal } from "./ProductQuickViewModal";
import { CatalogFilters, EmptyState, ErrorState, LoadingState, type View } from "./PublicInventoryParts";
import { PublicRequestPanel } from "./PublicRequestPanel";
import { RequestCartBar } from "./RequestCartBar";
import { useMakerspacePublic } from "./useMakerspacePublic";
import { usePublicCategories, usePublicInventory } from "./usePublicInventory";

const PAGE_SIZE = 24;

export function PublicInventoryPage() {
  const space = useMakerspacePublic();
  return <PublicInventoryContent key={space.makerspaceSlug} space={space} />;
}

function PublicInventoryContent({ space }: { space: ReturnType<typeof useMakerspacePublic> }) {
  const { makerspaceSlug, bootstrap, displayName } = space;
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState("");
  const [query, setQuery] = useState("");
  const [view, setView] = useState<View>({ kind: "all" });
  const [cart, setCart] = useState<Record<number, RequestCartItem>>({});
  const [selectedProduct, setSelectedProduct] = useState<Product | null>(null);
  const categoryParam = view.kind === "category" ? view.slug : "";
  const sortParam = view.kind === "sort" ? view.sort : "name";
  const categoriesQuery = usePublicCategories(makerspaceSlug);
  const inventoryQuery = usePublicInventory(makerspaceSlug, page, query, categoryParam, sortParam);
  const { moduleEnabled } = useModules();
  const categories = categoriesQuery.data ?? [];
  const products = inventoryQuery.data?.results ?? [];
  const count = inventoryQuery.data?.count;
  const pageCount = Math.max(1, Math.ceil((count ?? 0) / PAGE_SIZE));
  const selectedItems = useMemo(() => Object.values(cart), [cart]);
  const selectedCount = selectedItems.reduce((total, item) => total + item.quantity, 0);

  function incrementItem(product: Product) {
    setCart((current) => {
      const existing = current[product.id];
      if (!existing && Object.keys(current).length >= MAX_REQUEST_LINES) return current;
      const quantity = Math.min((existing?.quantity ?? 0) + 1, MAX_REQUEST_QUANTITY);
      return { ...current, [product.id]: { productId: product.id, name: product.name, quantity } };
    });
  }

  function decrementItem(product: Product) {
    setCart((current) => {
      const existing = current[product.id];
      if (!existing || existing.quantity <= 1) {
        const next = { ...current };
        delete next[product.id];
        return next;
      }
      return { ...current, [product.id]: { ...existing, quantity: existing.quantity - 1 } };
    });
  }

  function submitSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setQuery(searchInput.trim());
    setPage(1);
  }

  function clearSearch() {
    setSearchInput("");
    setQuery("");
    setPage(1);
  }

  function selectView(next: View) {
    setView(next);
    setPage(1);
  }

  return (
    <PublicShell header={<MakerspaceSiteHeader {...space.header} moduleEnabled={moduleEnabled} page="Inventory" />}>
      <PublicContainer className={selectedCount > 0 ? "pb-24 md:pb-10" : undefined}>
        <PageHeader
          kicker="Public inventory"
          title={<MakerspaceBrand name={displayName} logoUrl={bootstrap?.makerspace?.logo_url} size="xl" />}
          description="Shared tools and equipment published by this makerspace."
          actions={<Chip tone="secondary">{count ?? "–"} listed {count === 1 ? "item" : "items"}</Chip>}
        />
        <MakerspaceMapLink makerspace={bootstrap?.makerspace} className="mt-2" />

        <div className="mt-8 grid grid-cols-1 gap-6 md:grid-cols-[minmax(0,1fr)_320px] lg:grid-cols-[minmax(0,1fr)_360px]">
          <div className="min-w-0 space-y-5">
            <div className="space-y-4">
              <form className="flex flex-col gap-2.5 sm:flex-row" role="search" onSubmit={submitSearch}>
                <Field className="min-w-0 flex-1" label="Search inventory" hideLabel>
                  <SearchInput
                    placeholder="Search tools, kits or materials"
                    value={searchInput}
                    onChange={(event) => setSearchInput(event.target.value)}
                    onClear={searchInput || query ? clearSearch : undefined}
                  />
                </Field>
                <Button type="submit" className="shrink-0">Search</Button>
              </form>
              <CatalogFilters categories={categories} view={view} onSelect={selectView} />
              {selectedItems.length >= MAX_REQUEST_LINES ? <p role="status" className="text-caption text-ink-muted">You can request up to {MAX_REQUEST_LINES} different items at a time.</p> : null}
            </div>

            {inventoryQuery.isLoading ? <LoadingState /> : null}
            {inventoryQuery.isError ? <ErrorState error={inventoryQuery.error} /> : null}
            {inventoryQuery.data && products.length === 0 ? <EmptyState query={query} onClear={clearSearch} /> : null}

            {products.length > 0 ? (
              <>
                <StaggerGroup className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3" aria-busy={inventoryQuery.isFetching || undefined}>
                  {products.map((product) => (
                    <ProductCard
                      key={product.id}
                      product={product}
                      quantity={cart[product.id]?.quantity ?? 0}
                      cartFull={selectedItems.length >= MAX_REQUEST_LINES}
                      onDecrement={() => decrementItem(product)}
                      onIncrement={() => incrementItem(product)}
                      onOpenDetails={() => setSelectedProduct(product)}
                    />
                  ))}
                </StaggerGroup>
                <Pagination page={page} totalPages={pageCount} onChange={setPage} count={count} pageSize={PAGE_SIZE} />
              </>
            ) : null}
          </div>

          <div id="request-desk" tabIndex={-1} className="min-w-0 scroll-mt-20 outline-none">
            <PublicRequestPanel
              items={selectedItems}
              makerspaceSlug={makerspaceSlug}
              makerspaceId={bootstrap?.makerspace.id}
              onClear={(admitted) => setCart((current) => {
                if (!admitted) return {};
                // Preserve any selection made after the admitted request body.
                const same = Object.values(current).length === admitted.length &&
                  admitted.every((item) => current[item.productId]?.quantity === item.quantity);
                return same ? {} : current;
              })}
              disabled={!moduleEnabled("request_workflow")}
              requestAccess={bootstrap?.makerspace?.request_access}
              membershipOn={moduleEnabled("membership")}
              selfCheckout={featureEnabled(bootstrap?.features ?? [], "inventory.self_checkout")}
              memberAccountsOn={moduleEnabled("member_accounts")}
              memberAreaHref={`${space.header.homePath.replace(/\/+$/, "")}/member`}
              checkoutHref={`${space.header.homePath.replace(/\/+$/, "")}/checkout`}
              requestStatusHref={`${space.header.homePath.replace(/\/+$/, "")}/request`}
            />
          </div>
        </div>
      </PublicContainer>

      {moduleEnabled("request_workflow") ? <RequestCartBar count={selectedCount} targetId="request-desk" /> : null}
      <ProductQuickViewModal
        product={selectedProduct}
        open={Boolean(selectedProduct)}
        onClose={() => setSelectedProduct(null)}
        cart={selectedProduct && moduleEnabled("request_workflow") ? {
          quantity: cart[selectedProduct.id]?.quantity ?? 0,
          cartFull: selectedItems.length >= MAX_REQUEST_LINES,
          onDecrement: () => decrementItem(selectedProduct),
          onIncrement: () => incrementItem(selectedProduct),
        } : undefined}
      />
    </PublicShell>
  );
}
