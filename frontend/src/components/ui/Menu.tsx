import {
  cloneElement,
  forwardRef,
  isValidElement,
  type ComponentPropsWithoutRef,
  type ElementRef,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
} from "react";
import * as DropdownMenuPrimitive from "@radix-ui/react-dropdown-menu";

import { cn } from "../../lib/cn";

/*
 * Action menu (the "⋯" button), DS docs/components/menu.md. Radix supplies role="menu"/"menuitem", the trigger's
 * aria-haspopup/expanded/controls, Enter/Space/ArrowDown opening at the first item, arrows/Home/End wrapping,
 * type-ahead, Escape restoring the trigger and outside-pointer dismissal. This module adds the rest of the DS
 * keyboard contract: ArrowUp on the trigger opens at the last item, Tab closes the menu (focus returns to the
 * trigger), and a disabled item stays focusable during traversal (aria-disabled, guarded) so its name and reason
 * are announced, as the DS asks, instead of being skipped.
 */
export const Menu = DropdownMenuPrimitive.Root;
export const MenuGroup = DropdownMenuPrimitive.Group;

/** Triggers whose menu should open at its last item (ArrowUp). Read once when that menu's content mounts. */
const openAtLast = new WeakSet<Element>();

export const MenuTrigger = forwardRef<ElementRef<typeof DropdownMenuPrimitive.Trigger>, ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Trigger>>(
  function MenuTrigger({ onKeyDown, ...props }, ref) {
    return (
      <DropdownMenuPrimitive.Trigger
        ref={ref}
        onKeyDown={(event) => {
          onKeyDown?.(event);
          if (event.defaultPrevented || event.key !== "ArrowUp" || props.disabled) return;
          event.preventDefault();
          openAtLast.add(event.currentTarget);
          // Radix opens on ArrowDown; reuse that path, then the content moves focus to its last item.
          event.currentTarget.dispatchEvent(new window.KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true, cancelable: true }));
        }}
        {...props}
      />
    );
  },
);

function triggerOf(content: HTMLElement | null) {
  const id = content?.getAttribute("aria-labelledby");
  return id ? document.getElementById(id) : null;
}

export const MenuContent = forwardRef<ElementRef<typeof DropdownMenuPrimitive.Content>, ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Content>>(
  function MenuContent({ className, sideOffset = 6, align = "end", onKeyDown, ...props }, forwardedRef) {
    const setRef = (node: HTMLDivElement | null) => {
      if (typeof forwardedRef === "function") forwardedRef(node);
      else if (forwardedRef) forwardedRef.current = node;
      const trigger = triggerOf(node);
      if (!node || !trigger || !openAtLast.delete(trigger)) return;
      // After Radix's own open focus (the first item) has run, move to the last item.
      window.requestAnimationFrame(() => {
        const items = node.querySelectorAll<HTMLElement>('[role="menuitem"]');
        items[items.length - 1]?.focus();
      });
    };
    return (
      <DropdownMenuPrimitive.Portal>
        <DropdownMenuPrimitive.Content
          ref={setRef}
          sideOffset={sideOffset}
          align={align}
          onKeyDown={(event: KeyboardEvent<HTMLDivElement>) => {
            onKeyDown?.(event);
            if (event.defaultPrevented || event.key !== "Tab") return;
            // Tab closes the menu and focus returns to its trigger (Radix restores it on close).
            event.preventDefault();
            event.currentTarget.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
          }}
          // DS menu: p-1, w-64 capped to the viewport, internal scroll past min(60dvh, 28rem), panel fill with the
          // overlay shadow, long labels wrap.
          className={cn("sw-menu z-[120] w-64 max-w-[calc(100vw-2rem)] max-h-[min(60dvh,28rem)] overflow-y-auto rounded-lg border border-line bg-panel p-1 text-ink shadow-overlay", className)}
          {...props}
        />
      </DropdownMenuPrimitive.Portal>
    );
  },
);

type MenuItemProps = ComponentPropsWithoutRef<typeof DropdownMenuPrimitive.Item> & {
  /** Destructive items go last, in the danger colour. Labels that open a confirmation end in "…". */
  danger?: boolean;
  icon?: ReactNode;
  description?: ReactNode;
};

export const MenuItem = forwardRef<ElementRef<typeof DropdownMenuPrimitive.Item>, MenuItemProps>(function MenuItem(
  { className, danger, icon, description, children, asChild, disabled, onSelect, onClickCapture, ...props },
  ref,
) {
  const content = (inner: ReactNode) => (
    <>
      {icon ? <span aria-hidden="true" className="inline-flex text-current">{icon}</span> : null}
      <span className="min-w-0 flex-1">
        {inner}
        {description ? <span className="block text-caption text-ink-muted">{description}</span> : null}
      </span>
    </>
  );
  // With asChild (e.g. a <Link>), Radix needs exactly one element child, so the icon and
  // label go inside that element instead of beside it.
  const slotted = asChild && isValidElement(children) ? (children as ReactElement<{ children?: ReactNode }>) : null;
  return (
    <DropdownMenuPrimitive.Item
      ref={ref}
      asChild={Boolean(slotted)}
      aria-disabled={disabled || undefined}
      data-disabled={disabled ? "" : undefined}
      // A disabled item never runs: selecting it keeps the menu open, and a link item does not navigate.
      onSelect={(event) => {
        if (disabled) event.preventDefault();
        else onSelect?.(event);
      }}
      onClickCapture={(event) => {
        if (disabled) event.preventDefault();
        onClickCapture?.(event);
      }}
      className={cn(
        // DS menu item: 44px target at the control radius, 16px icon (brand spec G), hover/keyboard highlight.
        "flex min-h-11 cursor-pointer select-none items-center gap-2.5 rounded-md px-3 py-2 text-body-ui focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus aria-disabled:cursor-not-allowed aria-disabled:text-muted data-[highlighted]:bg-hover [&_svg]:size-4 [&_svg]:shrink-0",
        danger ? "text-danger-fg" : "text-ink",
        className,
      )}
      {...props}
    >
      {slotted ? cloneElement(slotted, undefined, content(slotted.props.children)) : content(children)}
    </DropdownMenuPrimitive.Item>
  );
});

export function MenuLabel({ children }: { children: ReactNode }) {
  return <DropdownMenuPrimitive.Label className="px-3 pb-1 pt-2 text-overline text-ink-muted">{children}</DropdownMenuPrimitive.Label>;
}

export function MenuSeparator() {
  return <DropdownMenuPrimitive.Separator className="my-1.5 h-px bg-line" />;
}
