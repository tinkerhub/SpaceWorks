export const invitationCallbackToken = "continue";
const prefix = "spaceworks.organization-invite.";

export function invitationProviderRedirect(token: string) {
  return {
    path: `/organization-invitations/redeem/${invitationCallbackToken}`,
    prepare: (state: string) => window.sessionStorage.setItem(prefix + state, token),
  };
}

export function invitationProviderReturn() {
  const state = new URLSearchParams(window.location.search).get("state");
  if (!state) return null;
  try {
    const token = window.sessionStorage.getItem(prefix + state);
    return token ? { token, clear: () => {
      try { window.sessionStorage.removeItem(prefix + state); } catch { /* Storage can be revoked mid-visit. */ }
    } } : null;
  } catch {
    return null;
  }
}
