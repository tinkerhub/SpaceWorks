import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { DetailDrawer } from "../../components/ui";
import { CollaboratorList, type CollaboratorRow } from "./CollaboratorList";

it.each(["Event partners", "Series partners"])("can confirm removing %s inside the detail drawer", async (title) => {
  const user = userEvent.setup();
  const row: CollaboratorRow = { id: 7, makerspace_name: "Partner Lab", makerspace_slug: "partner", status: "accepted" };
  const onRemove = vi.fn((_row: CollaboratorRow, done: () => void) => done());
  render(<DetailDrawer open title="Details" onClose={vi.fn()}>
    <CollaboratorList title={title} description="" rows={[row]} loading={false} slug=""
      onSlugChange={vi.fn()} onInvite={vi.fn()} inviting={false} removing={false} onRemove={onRemove} error={null} />
  </DetailDrawer>);

  await user.click(screen.getByRole("button", { name: "Remove…" }));
  const confirm = within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove partner" });
  expect(confirm.closest("[inert]")).toBeNull();
  await user.click(confirm);
  expect(onRemove).toHaveBeenCalledExactlyOnceWith(row, expect.any(Function));
});
