import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { MakerspacePrintStatusSettings } from "./MakerspaceAccessSettings";
import type { Makerspace } from "./panels/shared";

it("shows private-link tracking with no editable email lookup even for a legacy settings value", () => {
  const makerspace = { id: 7, public_print_status_lookup_policy: "email_unverified" } as Makerspace;
  render(<MakerspacePrintStatusSettings makerspace={makerspace} settings={makerspace} loading={false} />);

  expect(screen.getByRole("heading", { name: "Public print status" })).toBeVisible();
  expect(screen.getByText(/private status link/)).toBeVisible();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.queryByText(/email lookup/i)).toBeNull();
});
