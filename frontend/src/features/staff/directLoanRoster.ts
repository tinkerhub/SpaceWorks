import { getSessionGeneration, staffRequest } from "../../lib/api";
import { requireCurrentSession } from "../../lib/apiResponses";
import { listResults, type DirectLoanMember, type DirectLoanMemberResponse } from "./DirectLoanTypes";

export const BORROWERS_PER_PAGE = 24;
type RosterPage = DirectLoanMemberResponse & { count?: number; next?: string | null };

export async function fetchDirectLoanRoster(makerspaceId: number, page: number, search: string, signal?: AbortSignal) {
  const path = `/admin/makerspace/${makerspaceId}/direct-loan-members`;
  const owner = { generation: getSessionGeneration() };
  const read = (number: number, term = "") => {
    requireCurrentSession(owner);
    return staffRequest<RosterPage>(`${path}?page=${number}&search=${encodeURIComponent(term)}`, { signal });
  };
  if (!search) return read(page);

  const filtered = await read(1, search);
  const term = search.toUpperCase();
  const matches = ({ display_name, username }: DirectLoanMember) =>
    display_name.toUpperCase().includes(term) || username.toUpperCase().includes(term);
  const firstMatches = listResults(filtered).every(matches);
  if (firstMatches && !filtered.next) {
    return page === 1 ? filtered : { count: filtered.count ?? listResults(filtered).length, results: [] };
  }

  // 1.0.0 ignores search. Even if every row on page one matches, its count is still
  // unfiltered. Use the same tenant-scoped endpoint for every page of the fallback.
  let unfiltered = await read(1);
  if (firstMatches && filtered.count !== undefined && unfiltered.count !== undefined && filtered.count < unfiltered.count) {
    return page === 1 ? filtered : read(page, search);
  }
  const results = listResults(unfiltered).filter(matches);
  for (let nextPage = 2; unfiltered.next; nextPage += 1) {
    unfiltered = await read(nextPage);
    results.push(...listResults(unfiltered).filter(matches));
  }
  const start = (page - 1) * BORROWERS_PER_PAGE;
  return { count: results.length, results: results.slice(start, start + BORROWERS_PER_PAGE) };
}
