import type { ReactNode } from "react";
import { ChevronDown, Ellipsis } from "lucide-react";

import { useMediaQuery } from "../../lib/useMediaQuery";
import { Button, IconButton, Menu, MenuContent, MenuItem, MenuTrigger } from "../ui";

export type HeaderAction = {
  label: string;
  onSelect: () => void;
  icon?: ReactNode;
  disabled?: boolean;
};

/** One outline action, or one outline button that opens a short menu ("Export" → CSV, XLSX). */
export type HeaderSecondary = HeaderAction | { label: string; icon?: ReactNode; disabled?: boolean; menu: HeaderAction[] };

type HeaderActionsProps = {
  /** The page's one filled primary, as the caller's own Button (it keeps its pending label). */
  primary?: ReactNode;
  secondary?: HeaderSecondary;
  /** Rarer actions: always in the "⋯" menu. */
  overflow?: HeaderAction[];
  /** Accessible name of the "⋯" trigger. */
  moreLabel?: string;
};

function items(actions: HeaderAction[]) {
  return actions.map((action) => (
    <MenuItem key={action.label} icon={action.icon} disabled={action.disabled} onSelect={action.onSelect}>
      {action.label}
    </MenuItem>
  ));
}

function flatten(secondary: HeaderSecondary | undefined): HeaderAction[] {
  if (!secondary) return [];
  return "menu" in secondary ? secondary.menu.map((action) => ({ ...action, disabled: action.disabled || secondary.disabled })) : [secondary];
}

function MoreMenu({ actions, label }: { actions: HeaderAction[]; label: string }) {
  return (
    <Menu>
      <MenuTrigger asChild>
        <IconButton label={label}>
          <Ellipsis />
        </IconButton>
      </MenuTrigger>
      <MenuContent>{items(actions)}</MenuContent>
    </Menu>
  );
}

/**
 * Page-header actions (DS P2, P11 and UX-4.1/UX-5.4): at most one filled primary plus one outline
 * secondary, the rest under "⋯". On phones (below the 768px house breakpoint) the header collapses
 * to the primary plus "⋯", which then carries the secondary as well.
 */
export function HeaderActions({ primary, secondary, overflow = [], moreLabel = "More actions" }: HeaderActionsProps) {
  const phone = useMediaQuery("(max-width: 47.99rem)");
  if (phone) {
    const rest = [...flatten(secondary), ...overflow];
    return <>{rest.length ? <MoreMenu actions={rest} label={moreLabel} /> : null}{primary}</>;
  }
  return (
    <>
      {secondary && "menu" in secondary ? (
        <Menu>
          <MenuTrigger asChild>
            <Button startIcon={secondary.icon} endIcon={<ChevronDown />} disabled={secondary.disabled}>{secondary.label}</Button>
          </MenuTrigger>
          <MenuContent>{items(secondary.menu)}</MenuContent>
        </Menu>
      ) : secondary ? (
        <Button startIcon={secondary.icon} disabled={secondary.disabled} onClick={secondary.onSelect}>{secondary.label}</Button>
      ) : null}
      {overflow.length ? <MoreMenu actions={overflow} label={moreLabel} /> : null}
      {primary}
    </>
  );
}
