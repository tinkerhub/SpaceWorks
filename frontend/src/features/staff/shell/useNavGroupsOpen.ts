import { useCallback, useState } from "react";

import { readStorage, writeStorage } from "../../../lib/safeStorage";

// A new key rather than the old `navGroupsCollapsed` one: that stored the groups folded SHUT,
// and reading it under open-set semantics would open exactly what the operator had closed.
export const NAV_GROUPS_OPEN_KEY = "spaceworks.staff.navGroupsOpen";

type NavGroupsState = { open: Set<string>; stored: boolean };

function readOpen(): NavGroupsState {
  const raw = readStorage(NAV_GROUPS_OPEN_KEY);
  try {
    const parsed: unknown = JSON.parse(raw || "[]");
    const labels = Array.isArray(parsed) ? parsed.filter((label): label is string => typeof label === "string") : [];
    return { open: new Set(labels), stored: raw !== "" };
  } catch {
    return { open: new Set(), stored: false };
  }
}

function persist(open: Set<string>): NavGroupsState {
  writeStorage(NAV_GROUPS_OPEN_KEY, JSON.stringify([...open]));
  return { open, stored: true };
}

/**
 * Which sidebar groups (Inventory, Admin, ...) are unfolded. Remembered per browser by group
 * label; everything starts closed, and storage errors simply leave every group closed.
 * `stored` says whether this browser holds any choice yet, so a caller can pick a different
 * default (a short console starts fully open) without overriding a choice the operator made.
 */
export function useNavGroupsOpen() {
  const [state, setState] = useState(readOpen);
  const setGroupOpen = useCallback((label: string, next: boolean) => {
    setState((current) => {
      if (next === current.open.has(label)) return current;
      const updated = new Set(current.open);
      if (next) updated.add(label);
      else updated.delete(label);
      return persist(updated);
    });
  }, []);
  /** Records the whole open set at once -- the first explicit fold of a default-open sidebar. */
  const setOpenGroups = useCallback((labels: Iterable<string>) => {
    setState(() => persist(new Set(labels)));
  }, []);
  return { open: state.open, stored: state.stored, setGroupOpen, setOpenGroups };
}
