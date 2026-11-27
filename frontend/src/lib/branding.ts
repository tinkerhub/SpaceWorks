import type { TenantBootstrap } from "./api";

// A makerspace without its own logo keeps the platform favicon, the Tinker Space Inventory tile that
// index.html links (public/favicon.png); a makerspace logo, when set, is that space's own choice.
export const DEFAULT_FAVICON = "/favicon.png";

function setFavicon(url: string) {
  let link = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
  if (!link) {
    link = document.createElement("link");
    link.rel = "icon";
    document.head.appendChild(link);
  }
  link.href = url;
}

export function applyTenantBranding(bootstrap: TenantBootstrap) {
  const name =
    bootstrap.branding.display_name ||
    bootstrap.makerspace.name ||
    "Space Works";
  document.title = name;
  if (typeof bootstrap.theme.logo_url === "string" && bootstrap.theme.logo_url) {
    setFavicon(bootstrap.theme.logo_url);
  } else {
    setFavicon(DEFAULT_FAVICON);
  }
}
