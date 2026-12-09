import { useEffect, useState, useSyncExternalStore } from "react";

import { publicV1Request, StructuredApiError } from "../../lib/api";
import { getAccessToken, getSessionGeneration, getSessionRevision, refreshAccessToken, subscribeSession } from "../../lib/apiSession";

// One /auth/me per session generation, shared by every header on the page and across navigations.
let cached: { generation: number; username: string } | null = null;

/**
 * The signed-in account's username for the public header, or undefined when nobody is signed
 * in (or the lookup failed: the header then keeps its plain "Member area" link). Plain state,
 * not a query, so the header needs no query client.
 */
export function useSignedInUsername(enabled: boolean) {
  useSyncExternalStore(subscribeSession, getSessionRevision, getSessionRevision);
  const generation = getSessionGeneration();
  const signedIn = enabled && Boolean(getAccessToken());
  const [, setLoaded] = useState(0);

  useEffect(() => {
    if (!signedIn || cached?.generation === generation) return;
    let live = true;
    const read = () => publicV1Request<{ username: string }>("/auth/me");
    Promise.resolve()
      .then(read)
      .catch(async (error: unknown) => {
        if (!(error instanceof StructuredApiError) || error.status !== 401) throw error;
        return await refreshAccessToken() && generation === getSessionGeneration() ? read() : undefined;
      })
      .then((me) => {
        if (!me?.username || generation !== getSessionGeneration()) return;
        cached = { generation, username: me.username };
        if (live) setLoaded((count) => count + 1);
      })
      .catch(() => undefined);
    return () => { live = false; };
  }, [signedIn, generation]);

  return signedIn && cached?.generation === generation ? cached.username : undefined;
}
