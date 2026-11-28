import { useEffect, useState, useSyncExternalStore } from "react";

import { memberRequest } from "../../lib/api";
import { getAccessToken, getSessionGeneration, getSessionRevision, subscribeSession } from "../../lib/apiSession";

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
    Promise.resolve()
      .then(() => memberRequest<{ username: string }>("/auth/me"))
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
