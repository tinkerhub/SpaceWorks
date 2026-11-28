import { afterEach, describe, expect, it } from "vitest";

import type { TenantBootstrap } from "./api";
import { applyTenantBranding, DEFAULT_FAVICON } from "./branding";

function bootstrap(logoUrl?: string): TenantBootstrap {
  return {
    branding: { display_name: "" },
    makerspace: { name: "Maker Lab" },
    theme: logoUrl ? { logo_url: logoUrl } : {},
  } as unknown as TenantBootstrap;
}

const favicon = () => document.querySelector<HTMLLinkElement>('link[rel="icon"]')?.getAttribute("href");

afterEach(() => {
  document.head.querySelectorAll('link[rel="icon"]').forEach((link) => link.remove());
});

describe("applyTenantBranding favicon", () => {
  it("keeps the platform favicon when the makerspace has no logo", () => {
    applyTenantBranding(bootstrap());
    expect(DEFAULT_FAVICON).toBe("/favicon.png");
    expect(favicon()).toBe("/favicon.png");
  });

  it("uses the makerspace logo when one is set", () => {
    applyTenantBranding(bootstrap("https://cdn.example/logo.png"));
    expect(favicon()).toBe("https://cdn.example/logo.png");
  });

  it("returns to the platform favicon when a later makerspace has no logo", () => {
    const link = document.createElement("link");
    link.rel = "icon";
    link.href = "/favicon.png";
    document.head.appendChild(link);
    applyTenantBranding(bootstrap("https://cdn.example/logo.png"));
    applyTenantBranding(bootstrap());
    expect(document.head.querySelectorAll('link[rel="icon"]')).toHaveLength(1);
    expect(favicon()).toBe("/favicon.png");
  });
});
