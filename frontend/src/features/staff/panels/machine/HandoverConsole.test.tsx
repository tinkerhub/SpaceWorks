import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ToastProvider } from "../../../../components/ui";
import { HandoverConsole } from "./HandoverConsole";
import { isolateMachineTestSession, machineConsoleTestClient, machineTestMakerspaces } from "./machineConsoleTestUtils";

isolateMachineTestSession();

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../../../lib/api")>(),
  staffRequest,
}));

describe("HandoverConsole", () => {
  beforeEach(() => {
    staffRequest.mockReset();
    staffRequest.mockImplementation(async (path: string, options?: RequestInit) => {
      if (path === "/admin/makerspaces") return machineTestMakerspaces(3);
      if (options?.method === "POST") return {};
      return [
        {
          id: 17,
          title: "Laser cutting",
          requester_name: "Ada",
          status: "completed",
          completed_at: null,
          machine: null,
          can_record_payment: true,
          payment: { id: 71, status: "pending", amount: "15.00", currency: "usd" },
          payment_status: "none",
          payment_amount: null,
        },
        {
          id: 18,
          title: "Free repair",
          requester_name: "Lin",
          status: "completed",
          completed_at: null,
          machine: null,
          payment: null,
          payment_status: "none",
          payment_amount: null,
        },
      ];
    });
  });

  it("uses the row capability to offer cash settlement before handover", async () => {
    const client = machineConsoleTestClient(3);
    render(
      <QueryClientProvider client={client}>
        <HandoverConsole makerspaceId={3} enabled />
      </QueryClientProvider>,
    );

    const payableRow = (await screen.findByText("Laser cutting")).closest("tr")!;
    const freeRow = screen.getByText("Free repair").closest("tr")!;
    expect(within(payableRow).getByText(/payment owed \$15\.00/i)).toBeVisible();
    expect(within(payableRow).getByRole("button", { name: /record payment/i })).toBeVisible();
    expect(within(freeRow).queryByRole("button", { name: /record payment/i })).not.toBeInTheDocument();
    expect(within(freeRow).getByRole("button", { name: "Hand over" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Record payment · $15.00" }));

    await waitFor(() => expect(staffRequest).toHaveBeenCalledWith(
      "/admin/machine-service/requests/17/record-manual-payment",
      { method: "POST", body: "{}" },
    ));
  });

  it("keeps collection visible while withholding cash settlement for a collect-only role", async () => {
    const list = staffRequest.getMockImplementation()!;
    staffRequest.mockImplementation(async (path: string, options?: RequestInit) => {
      const result = await list(path, options);
      return path.includes("machine-service/requests?") ? result.map((row: object) => ({ ...row, can_record_payment: false })) : result;
    });
    render(<QueryClientProvider client={machineConsoleTestClient(3)}><HandoverConsole makerspaceId={3} enabled /></QueryClientProvider>);
    const row = (await screen.findByText("Laser cutting")).closest("tr")!;
    expect(within(row).getByText(/payment owed/i)).toBeVisible();
    expect(within(row).queryByRole("button", { name: /record payment/i })).not.toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Hand over" })).toBeVisible();
  });

  it("refreshes every payment view after recording a payment", async () => {
    const client = machineConsoleTestClient(3);
    const invalidate = vi.spyOn(client, "invalidateQueries");
    render(
      <QueryClientProvider client={client}>
        <HandoverConsole makerspaceId={3} enabled />
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /record payment/i }));
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["payments", 3] }));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["members", 3] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["machine-service-requests", 3] });
  });

  it("shows the server's reason when recording a payment is refused", async () => {
    const list = staffRequest.getMockImplementation()!;
    staffRequest.mockImplementation(async (path: string, options?: RequestInit) => {
      if (options?.method === "POST") throw new Error("You do not have permission to perform this action.");
      return list(path, options);
    });
    const client = machineConsoleTestClient(3);
    render(
      <QueryClientProvider client={client}>
        <ToastProvider><HandoverConsole makerspaceId={3} enabled /></ToastProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /record payment/i }));
    expect((await screen.findAllByText(/Couldn't record that payment\. You do not have permission/))[0]).toBeVisible();
    expect(screen.queryByText(/settled already/)).not.toBeInTheDocument();
  });
});
