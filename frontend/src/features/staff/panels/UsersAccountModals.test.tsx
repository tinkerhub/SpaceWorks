import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { ResetPasswordModal } from "./UsersAccountModals";

it("offers manual copying after the browser denies clipboard access", async () => {
  const pointer = userEvent.setup();
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValueOnce(new Error("Denied"));
  render(
    <ResetPasswordModal open userLabel="Keeper" form={{ password: "" }} pending={false}
      error={null} result={{ username: "keeper", temporary_password: "temporary-password" }}
      onChange={vi.fn()} onClose={vi.fn()} onSubmit={vi.fn()} />,
  );
  await pointer.click(await screen.findByRole("button", { name: "Copy" }));
  expect(screen.getByRole("status")).toHaveTextContent("Select and copy the password above.");
  expect(screen.getByText("temporary-password")).toBeVisible();
});
