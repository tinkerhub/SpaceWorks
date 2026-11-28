// Mirrors `IMPLIED_ACTIONS` in backend/apps/accounts/rbac_actions.py. The server already
// expands these into the `actions` it sends on /auth/me, so this copy exists for the two
// places the console reasons about actions it did not receive from that payload: tab
// visibility for a stale or hand-built action list, and the role editor, which edits the
// STORED grants and must show what they will imply. Change both sides together.
export const IMPLIED_ACTIONS: Readonly<Record<string, readonly string[]>> = {
  manage_machines: ["manage_printing", "collect_service_request"],
  edit_inventory: ["view_inventory"],
  manage_qr: ["view_inventory"],
  issue_direct_loan: ["view_inventory"],
};

export function expandImpliedActions(actions: Iterable<string>): Set<string> {
  const expanded = new Set(actions);
  const pending = [...expanded];
  while (pending.length) {
    for (const implied of IMPLIED_ACTIONS[pending.pop()!] ?? []) {
      if (!expanded.has(implied)) {
        expanded.add(implied);
        pending.push(implied);
      }
    }
  }
  return expanded;
}

/** The checked grants that bring `action` along with them, in table order. */
export function impliedBy(action: string, checked: ReadonlySet<string>): string[] {
  return Object.keys(IMPLIED_ACTIONS).filter(
    (grant) => grant !== action && checked.has(grant) && expandImpliedActions([grant]).has(action),
  );
}
