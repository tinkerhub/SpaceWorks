// The API sends the account's role slug (accounts.User.Role); staff read the label.
const ROLE_NAMES: Record<string, string> = {
  superadmin: "Super Admin",
  space_manager: "Space Manager",
  requester: "Requester",
};

export function roleName(slug: string) {
  return ROLE_NAMES[slug] ?? slug.replace(/_/g, " ").replace(/^\w/, (letter) => letter.toUpperCase());
}

/** "ada (Space Manager)": who acted, with their human role name rather than its slug. */
export function formatActor(actor: { username: string; role?: string | null }) {
  return actor.role ? `${actor.username} (${roleName(actor.role)})` : actor.username;
}
