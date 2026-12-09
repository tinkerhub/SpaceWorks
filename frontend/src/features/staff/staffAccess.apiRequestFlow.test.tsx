import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { ApiClientsPanel } from "./ApiClientsPanel";
import type { Makerspace } from "./panels/shared";
import { getStaffAccess } from "./staffAccess";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../lib/api")>(),
  staffRequest,
}));

it("lets a local staffer submit an API-key request from their allowed tab", async () => {
  const pointer = userEvent.setup();
  const makerspace = { id: 4, slug: "forge", name: "Forge", public_code: "FRG" } as Makerspace;
  const access = getStaffAccess(["edit_inventory"], false, false);
  staffRequest.mockResolvedValue({ results: [] });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      {access.allowedTabs.includes("api") ? (
        <ApiClientsPanel makerspace={makerspace} isSuperadmin={false} canManageMakerspace={access.canManageMakerspace} />
      ) : null}
    </QueryClientProvider>,
  );

  await pointer.type(screen.getByRole("textbox", { name: "Request label" }), "Reporting");
  await pointer.type(screen.getByRole("textbox", { name: "Reason for API access" }), "Read inventory");
  await pointer.type(screen.getByRole("textbox", { name: "Allowed browser origins" }), "https://reports.example");
  await pointer.click(screen.getByRole("button", { name: "Request API access" }));
  expect(await screen.findByText(/Request submitted/)).toBeVisible();
  expect(staffRequest).toHaveBeenCalledWith("/admin/api-key-requests", {
    method: "POST",
    body: JSON.stringify({
      makerspace: 4, label: "Reporting", reason: "Read inventory", allowed_origins: ["https://reports.example"],
    }),
  });
  expect(screen.queryByRole("button", { name: "Create API client" })).not.toBeInTheDocument();
});
