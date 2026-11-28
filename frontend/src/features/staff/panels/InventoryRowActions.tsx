import { useRef } from "react";
import { Archive, ArchiveRestore, MoreHorizontal, ShoppingCart, Wrench } from "lucide-react";

import { Button, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger, iconButtonClasses } from "../../../components/ui";
import type { AdminProduct } from "./inventoryForm";

type Props = {
  product: AdminProduct;
  canEditInventory: boolean;
  showToBuy: boolean;
  unarchivePending: boolean;
  onOpen: (product: AdminProduct) => void;
  onFix: (product: AdminProduct) => void;
  onArchive: (product: AdminProduct) => void;
  onUnarchive: (product: AdminProduct) => void;
  onToBuy: (product: AdminProduct) => void;
};

/** Units that can go to the fix shelf: individual assets may already be damaged. */
function fixableUnits(product: AdminProduct) {
  return product.tracking_mode === "individual" ? product.available_quantity + product.damaged_quantity : product.available_quantity;
}

/**
 * Edit stays visible; the secondary actions live behind one "More actions" menu so the row fits
 * the desktop table. Each item keeps the gate it had as a button.
 */
export function InventoryRowActions({ product, canEditInventory, showToBuy, unarchivePending, onOpen, onFix, onArchive, onUnarchive, onToBuy }: Props) {
  const triggerRef = useRef<HTMLButtonElement>(null);
  // A dialog opened straight from onSelect would lose focus to the trigger when the menu
  // unmounts, so the action runs once the menu has handed focus back (as in StaffAccountMenu).
  const pending = useRef<(() => void) | null>(null);
  const queue = (action: () => void) => () => { pending.current = action; };
  const canFix = canEditInventory && !product.is_archived;
  const hasMenu = showToBuy || canEditInventory;

  return (
    <div className="flex items-center gap-2 sm:justify-end">
      <Button size="sm" onClick={() => onOpen(product)}>{canEditInventory ? "Edit" : "View"}</Button>
      {hasMenu ? (
        <Menu>
          <MenuTrigger ref={triggerRef} aria-label={`More actions for ${product.name}`} className={iconButtonClasses({ variant: "quiet" })}>
            <MoreHorizontal aria-hidden="true" />
          </MenuTrigger>
          <MenuContent
            className="w-56"
            onCloseAutoFocus={(event) => {
              const action = pending.current;
              if (!action) return;
              pending.current = null;
              event.preventDefault();
              triggerRef.current?.focus();
              action();
            }}
          >
            {canFix ? (
              <MenuItem icon={<Wrench />} disabled={fixableUnits(product) <= 0} onSelect={queue(() => onFix(product))}>Move to fix shelf</MenuItem>
            ) : null}
            {showToBuy ? <MenuItem icon={<ShoppingCart />} onSelect={queue(() => onToBuy(product))}>Add to To Buy</MenuItem> : null}
            {canEditInventory ? (
              <>
                {canFix || showToBuy ? <MenuSeparator /> : null}
                {product.is_archived ? (
                  <MenuItem icon={<ArchiveRestore />} disabled={unarchivePending} onSelect={() => onUnarchive(product)}>Unarchive</MenuItem>
                ) : (
                  <MenuItem icon={<Archive />} danger onSelect={queue(() => onArchive(product))}>Archive…</MenuItem>
                )}
              </>
            ) : null}
          </MenuContent>
        </Menu>
      ) : null}
    </div>
  );
}
