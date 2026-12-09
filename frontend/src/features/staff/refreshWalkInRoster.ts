import type { QueryClient } from "@tanstack/react-query";
import { staffRequest } from "../../lib/api";
import { listResults, type DirectLoanMemberResponse } from "./DirectLoanTypes";

function lookupWalkIn(client: QueryClient, makerId: number, userId: number, current: () => boolean) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30_000);
  const canSelect = () => !controller.signal.aborted && current();
  const retire = () => controller.abort();
  const result = (async () => {
    try {
      const path = `/admin/makerspace/${makerId}/direct-loan-members?user_id=${userId}`;
      // 1.0.0 ignores user_id. Follow its paginated results until the exact ID is found.
      for (let page = 1; canSelect(); page += 1) {
        const data = await staffRequest<DirectLoanMemberResponse & { next?: string | null }>(
          `${path}&page=${page}`, { signal: controller.signal },
        );
        if (!canSelect()) return false;
        if (containsPerson(data, userId)) {
          const person = listResults(data).find((row) => row.user_id === userId);
          client.setQueryData(["direct-loan-members", makerId, "person", userId], person);
          void client.invalidateQueries({ queryKey: ["direct-loan-members", makerId, "picker"] });
          return true;
        }
        if (!data.next) return false;
      }
      return false;
    } catch {
      return false;
    } finally {
      clearTimeout(timeout);
    }
  })();
  return { result, retire, canSelect };
}

/** A real canonical option is required; never fill in membership fields from a creation receipt. */
function containsPerson(data: unknown, userId: number): boolean {
  const rows = Array.isArray(data) ? data : data && typeof data === "object" && "results" in data ? data.results : null;
  if (!Array.isArray(rows)) return false;
  const valid = rows.every((row: unknown) => row !== null && typeof row === "object" &&
    "user_id" in row && Number.isSafeInteger(row.user_id) && Number(row.user_id) > 0 &&
    "membership_id" in row && Number.isSafeInteger(row.membership_id) && Number(row.membership_id) > 0 &&
    "display_name" in row && typeof row.display_name === "string" &&
    "username" in row && typeof row.username === "string" &&
    "is_walk_in" in row && typeof row.is_walk_in === "boolean");
  return valid && rows.some((row) => row.user_id === userId);
}

/** Observe only this selection attempt. Retiring it never cancels the shared roster fetch. */
export function refreshWalkInRoster(client: QueryClient, makerId: number, userId: number, current: () => boolean) {
  const picker = client.getQueryCache().find({ queryKey: ["direct-loan-members", makerId, "picker"], type: "active", exact: false });
  let resolve!: (found: boolean) => void;
  const result = new Promise<boolean>((done) => { resolve = done; });
  let active = true;
  let retired = false;
  let unsubscribe = () => {};
  let timeout: ReturnType<typeof setTimeout> | undefined;
  let exactLookup: ReturnType<typeof lookupWalkIn> | undefined;
  let exactFound = false;
  const finish = (found = false) => {
    if (!active) return;
    active = false;
    unsubscribe();
    clearTimeout(timeout);
    if (!found) exactLookup?.retire();
    resolve(found);
  };
  const retire = () => { retired = true; exactLookup?.retire(); finish(); };
  const filters = { queryKey: picker?.queryKey ?? ["direct-loan-members", makerId], exact: true };
  const cache = client.getQueryCache();
  const query = cache.find(filters);
  const eligible = () => Boolean(query && cache.find(filters) === query && query.isActive() &&
    !query.isDisabled() && !query.isStatic() && typeof query.options.queryFn === "function" &&
    ["pending", "error", "success"].includes(query.state.status) &&
    ["idle", "fetching", "paused"].includes(query.state.fetchStatus) &&
    Number.isSafeInteger(query.state.dataUpdateCount) && query.state.dataUpdateCount >= 0);
  if (!query || !Number.isSafeInteger(userId) || userId <= 0 || !current() || !eligible()) {
    finish();
    return { result, retire, canSelect: () => false };
  }

  const roster = query;
  const baseline = roster.state.dataUpdateCount;
  let fetching = false;
  let proof: { data: unknown; count: number } | null = null;
  const canSelect = () => {
    if (exactFound) return Boolean(!retired && exactLookup?.canSelect());
    const state = roster.state;
    return Boolean(!retired && current() && eligible() && proof && state.status === "success" &&
      state.fetchStatus === "idle" && state.error === null && !state.isInvalidated &&
      state.dataUpdateCount === proof.count && state.data === proof.data && containsPerson(state.data, userId));
  };
  unsubscribe = cache.subscribe((event) => {
    if (!active || event.query !== query) return;
    if (!current() || event.type === "removed" || !eligible() || query.state.fetchStatus === "paused") {
      finish();
      return;
    }
    if (event.type !== "updated") return;
    if (event.action.type === "fetch") {
      fetching = true;
      proof = null;
    } else if (event.action.type === "success") {
      // setQueryData also emits success, but its manual write is not evidence of a read.
      proof = fetching && !event.action.manual && query.state.dataUpdateCount > baseline
        ? { data: event.action.data, count: query.state.dataUpdateCount } : null;
    } else if (event.action.type === "error" || event.action.type === "setState") {
      // Cancellation/reversion and unrecognised manual state replacement cannot authorize selection.
      finish();
    }
  });
  // Bound local observation even if a transport never settles. The shared read can still cache later.
  timeout = setTimeout(finish, 30_000);

  async function read() {
    try {
      // Separate invalidation from fetching so we retain the actual fetch promise, even if paused.
      // invalidateQueries' automatic refetch can drop that promise when it starts paused.
      await client.invalidateQueries({ ...filters, refetchType: "none" }, { throwOnError: true });
      if (!active || !current() || !eligible() || roster.state.fetchStatus === "paused") {
        finish();
        return;
      }
      fetching = roster.state.fetchStatus === "fetching";
      await roster.fetch(undefined, { cancelRefetch: false });
      // A retired/paused attempt still consumes eventual rejection, but can never publish.
      if (!active) return;
      if (canSelect()) {
        if (picker) {
          const data = roster.state.data as DirectLoanMemberResponse;
          const person = listResults(data).find((row) => row.user_id === userId);
          client.setQueryData(["direct-loan-members", makerId, "person", userId], person);
        }
        finish(true);
        return;
      }
      if (!picker || !proof || !current() || !eligible()) {
        finish();
        return;
      }
      // The current page is fresh but the new person may sort onto another page
      // or fall outside the search. Resolve their identity with the exact lookup.
      exactLookup = lookupWalkIn(client, makerId, userId, () => !retired && current());
      exactFound = await exactLookup.result;
      finish(exactFound);
    } catch {
      finish();
    }
  }
  void read();
  return { result, retire, canSelect };
}
