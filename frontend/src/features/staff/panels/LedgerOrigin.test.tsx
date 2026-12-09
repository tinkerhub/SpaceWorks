import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import type { StaffAuthUser } from "../../../lib/api";
import { TenantProvider } from "../../../lib/tenant";
import { staffMeKey } from "../paymentsApi";
import { Ledger } from "./Ledger";
import type { Makerspace } from "./shared";

const { staffRequest, downloadStaffFile } = vi.hoisted(() => ({ staffRequest: vi.fn(), downloadStaffFile: vi.fn() }));
vi.mock("../../../lib/api", () => ({ staffRequest, downloadStaffFile }));

it.each(["CSV", "XLSX"])("keeps the %s export scoped to the makerspace on a tenant origin", async (format) => {
  const pointer = userEvent.setup();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(staffMeKey, { staff_context: { scope_kind: "makerspace" } } as StaffAuthUser);
  staffRequest.mockResolvedValue({ count: 0, results: [] });
  downloadStaffFile.mockResolvedValue(undefined);
  const makerspace = { id: 2, slug: "forge", name: "Forge" } as Makerspace;
  render(
    <QueryClientProvider client={client}>
      <TenantProvider><Ledger makerspace={makerspace} isSuperadmin /></TenantProvider>
    </QueryClientProvider>,
  );

  await screen.findByText("No items are currently out");
  expect(screen.queryByRole("switch", { name: "All makerspaces" })).not.toBeInTheDocument();
  await pointer.click(screen.getByRole("button", { name: "Export" }));
  await pointer.click(await screen.findByRole("menuitem", { name: `Export ${format}` }));
  await waitFor(() => expect(downloadStaffFile).toHaveBeenCalledWith(
    expect.stringMatching(new RegExp(`^/admin/makerspace/2/ledger/export[?].*format=${format.toLowerCase()}`)),
    `ledger-forge.${format.toLowerCase()}`,
  ));
});
