import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PrinterServiceConsole } from "./PrinterServiceConsole";
import { blankServiceDraft } from "./serviceDrafts";
import { isolateMachineTestSession, machineConsoleTestClient, machineTestMakerspaces } from "./machineConsoleTestUtils";

isolateMachineTestSession();

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../../lib/api", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../../../lib/api")>(),
  staffRequest,
}));

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockImplementation(async (path: string) => {
    if (path === "/admin/makerspaces") return machineTestMakerspaces();
    if (path.includes("machine-service-report")) {
      return {
        printer_metrics: [{
          machine_id: 12,
          machine_name: "Demo Printer",
          model: "MK4",
          completed_hours: 2,
          failed_partial_hours: 0.25,
          manual_hours: 1,
          consumed_grams: "125.00",
          payment_due: "0.00",
          payment_paid: "0.00",
        }],
      };
    }
    return [];
  });
});

describe("PrinterServiceConsole", () => {
  it("renders the printer-specific report response without crashing the staff console", async () => {
    const client = machineConsoleTestClient();
    const machineType = { id: 1, slug: "3d_printer", name: "3D Printer", icon: "", is_builtin: true, managing_action: "", makerspace: null, capability_config: { metering_unit: "weight" as const, requires_booking: false } };
    render(
      <QueryClientProvider client={client}>
        <PrinterServiceConsole makerspaceId={1} canManage printingEnabled machineType={machineType} machines={[]} pools={[]} draft={blankServiceDraft()} setDraft={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Demo Printer")).toBeVisible();
    expect(screen.getByText(/2h complete.*125.00g used/)).toBeVisible();
    expect(screen.queryByText("Printers")).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Printer name")).not.toBeInTheDocument();
  });

  // The report endpoint discriminates on the machine_type SLUG to decide whether to emit
  // `printer_metrics`. Sending the type ID instead returns the generic report, and the render
  // dereferences `printer_metrics` -- taking the whole Machines panel down with it. The mock
  // above answers regardless of query string, so only this assertion catches the regression.
  it("requests the printer report with the slug discriminator, not the type id", async () => {
    const client = machineConsoleTestClient();
    const machineType = { id: 1, slug: "3d_printer", name: "3D Printer", icon: "", is_builtin: true, managing_action: "", makerspace: null, capability_config: { metering_unit: "weight" as const, requires_booking: false } };
    render(
      <QueryClientProvider client={client}>
        <PrinterServiceConsole makerspaceId={1} canManage printingEnabled machineType={machineType} machines={[]} pools={[]} draft={blankServiceDraft()} setDraft={vi.fn()} />
      </QueryClientProvider>,
    );

    await screen.findByText("Demo Printer");
    const reportCall = staffRequest.mock.calls
      .map(([path]) => String(path))
      .find((path) => path.includes("machine-service-report"));
    expect(reportCall).toContain("machine_type=3d_printer");
  });

  it("puts the submitted print settings in view before staff accept a request", async () => {
    staffRequest.mockImplementation(async (path: string) => {
      if (path === "/admin/makerspaces") return machineTestMakerspaces();
      if (path.includes("machine-service/requests")) return [
        {
          id: 13, title: "Outdoor enclosure", status: "pending", planned_grams: "0.00",
          capability_payload: {
            project_brief: "Hinged lid",
            requested_material: "PETG", requested_color: "Blue", quantity: 3, estimated_grams: "12.50",
            preferred_settings: { notes: "Use supports", infill: "25%" },
          },
        },
        {
          id: 14, title: "Filament choice left to staff", status: "pending", planned_grams: "0.00",
          capability_payload: { no_filament_preference: true, requested_material: "PLA", requested_color: "White" },
        },
      ];
      if (path.includes("machine-service-report")) return { printer_metrics: [] };
      return [];
    });
    const machineType = { id: 1, slug: "3d_printer", name: "3D Printer", icon: "", is_builtin: true, managing_action: "", makerspace: null, capability_config: { metering_unit: "weight" as const, requires_booking: false } };
    render(
      <QueryClientProvider client={machineConsoleTestClient()}>
        <PrinterServiceConsole makerspaceId={1} canManage printingEnabled machineType={machineType} machines={[]} pools={[]} draft={blankServiceDraft()} setDraft={vi.fn()} />
      </QueryClientProvider>,
    );

    const specified = within((await screen.findByText("Outdoor enclosure")).closest("article")!);
    expect(specified.getByRole("heading", { name: "Print settings" })).toBeVisible();
    expect(specified.getByText("PETG · Blue")).toBeVisible();
    expect(specified.getByText("3", { selector: "dd" })).toBeVisible();
    expect(specified.getByText("12.50 g")).toBeVisible();
    expect(specified.getByText("Filament plan pending")).toBeVisible();
    expect(specified.getByText("Use supports")).toBeVisible();
    expect(specified.getByText("25%")).toBeVisible();
    expect(specified.getByText("Hinged lid")).not.toBeVisible();
    expect(specified.getByRole("button", { name: "Accept" })).toBeEnabled();

    const unspecified = within(screen.getByText("Filament choice left to staff").closest("article")!);
    expect(unspecified.getByText("No preference")).toBeVisible();
    expect(unspecified.getByText("No slicer settings provided.")).toBeVisible();
  });

  it("uses the nested online payment instead of the manual fallback fields", async () => {
    staffRequest.mockImplementation(async (path: string) => {
      if (path === "/admin/makerspaces") return machineTestMakerspaces();
      if (path.includes("machine-service/requests")) return [{
        id: 9,
        title: "Paid print",
        status: "completed",
        planned_grams: "25.00",
        payment_status: "none",
        payment_amount: null,
        payment: { id: 52, status: "paid_online", amount: "25.00", currency: "inr" },
      }];
      if (path.includes("machine-service-report")) return { printer_metrics: [] };
      return [];
    });
    const client = machineConsoleTestClient();
    const machineType = { id: 1, slug: "3d_printer", name: "3D Printer", icon: "", is_builtin: true, managing_action: "", makerspace: null, capability_config: { metering_unit: "weight" as const, requires_booking: false } };

    render(
      <QueryClientProvider client={client}>
        <PrinterServiceConsole makerspaceId={1} canManage printingEnabled machineType={machineType} machines={[]} pools={[]} draft={blankServiceDraft()} setDraft={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/payment paid ₹25\.00/i)).toBeVisible();
  });

  it("offers settlement only for a completed request with a pending payment row", async () => {
    staffRequest.mockImplementation(async (path: string) => {
      if (path === "/admin/makerspaces") return machineTestMakerspaces();
      if (path.includes("machine-service/requests")) return [
        {
          id: 10,
          title: "Paid print",
          status: "completed",
          planned_grams: "25.00",
          payment_status: "none",
          payment_amount: null,
          can_record_payment: true,
          payment: { id: 53, status: "pending", amount: "25.00", currency: "inr" },
        },
        {
          id: 11,
          title: "Free print",
          status: "completed",
          planned_grams: "10.00",
          payment_status: "none",
          payment_amount: null,
          payment: null,
        },
      ];
      if (path.includes("machine-service-report")) return { printer_metrics: [] };
      return [];
    });
    const client = machineConsoleTestClient();
    const machineType = { id: 1, slug: "3d_printer", name: "3D Printer", icon: "", is_builtin: true, managing_action: "", makerspace: null, capability_config: { metering_unit: "weight" as const, requires_booking: false } };

    render(
      <QueryClientProvider client={client}>
        <PrinterServiceConsole makerspaceId={1} canManage printingEnabled machineType={machineType} machines={[]} pools={[]} draft={blankServiceDraft()} setDraft={vi.fn()} />
      </QueryClientProvider>,
    );

    const payableRequest = (await screen.findByText("Paid print")).closest("article")!;
    const freeRequest = screen.getByText("Free print").closest("article")!;
    expect(within(payableRequest).getByRole("button", { name: "Record payment · ₹25.00" })).toBeVisible();
    expect(within(freeRequest).queryByRole("button", { name: /record payment/i })).not.toBeInTheDocument();
    expect(within(freeRequest).getByRole("button", { name: "Collect" })).toBeVisible();
  });
});
