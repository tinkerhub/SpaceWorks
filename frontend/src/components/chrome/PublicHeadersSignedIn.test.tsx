import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const { publicV1Request } = vi.hoisted(() => ({ publicV1Request: vi.fn() }));
vi.mock("../../lib/api", async () => ({ ...await vi.importActual<typeof import("../../lib/api")>("../../lib/api"), publicV1Request }));

import { clearAccessToken, setAccessToken } from "../../lib/apiSession";
import { accessToken } from "../../test/accessTokens";
import { MakerspaceSiteHeader } from "./PublicHeaders";

afterEach(() => { clearAccessToken(); publicV1Request.mockReset(); });

function renderHeader() {
  return render(
    <MemoryRouter initialEntries={["/m/forge"]}>
      <MakerspaceSiteHeader homePath="/m/forge" name="Forge" moduleEnabled={(key) => key === "member_accounts"} page="Inventory" />
    </MemoryRouter>,
  );
}

describe("MakerspaceSiteHeader signed-in member", () => {
  it("names the signed-in member on the member area link", async () => {
    setAccessToken(accessToken("header-member"));
    publicV1Request.mockResolvedValue({ username: "ada" });
    renderHeader();
    const nav = screen.getByRole("navigation", { name: "Main navigation" });
    const link = await within(nav).findByRole("link", { name: "Member area, signed in as ada" });
    expect(link).toHaveAttribute("href", "/m/forge/member");
    expect(link).toHaveTextContent("ada");
    expect(publicV1Request).toHaveBeenCalledWith("/auth/me");
  });

  it("keeps the plain link and asks nothing when nobody is signed in", () => {
    renderHeader();
    expect(screen.getByRole("link", { name: "Member area" })).toBeInTheDocument();
    expect(publicV1Request).not.toHaveBeenCalled();
  });
});
