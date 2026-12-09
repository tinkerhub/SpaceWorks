import { useState } from "react";
import { screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { BoxCodeField } from "./QueuesModalShared";
import {
  containers, endHardwareTest, field, hardwareHttp, json, mountHardware, page, startHardwareTest, waitForChoice,
} from "../../../test/hardwareOwnershipHarness";

vi.mock("../../../components/ui/QrScanner", async () => {
  const { ScannerLeaf } = await import("../../../test/hardwareOwnershipHarness");
  return { default: ScannerLeaf };
});
beforeEach(startHardwareTest);
afterEach(endHardwareTest);

// One request per box: BOX-A is held by request #40; BOX-B is free.
function listContainers() {
  hardwareHttp((call) => call.method === "GET" && call.path.startsWith("/admin/qr/containers?")
    ? json(page(containers.map(({ id, label }, index) => ({ id, label, held_by_request_id: index === 0 ? 40 : null, has_active_tool_loan: false }))))
    : undefined);
}

function Picker({ forRequestId, initial = "", returning = false }: { forRequestId?: number; initial?: string; returning?: boolean }) {
  const [value, setValue] = useState(initial);
  return <BoxCodeField makerspaceId={7} pending={false} value={value} onChange={setValue} forRequestId={forRequestId} returnContainer={returning ? containers[0] : undefined} />;
}

it("disables a container another request holds and names that request", async () => {
  listContainers();
  mountHardware(<Picker forRequestId={41} />);
  await waitForChoice("Available container", "32");
  expect(field("Available container").querySelector('option[value="31"]')).toBeDisabled();
  expect(field("Available container").querySelector('option[value="32"]')).not.toBeDisabled();
});

it("warns when the selected container belongs to a container another request holds", async () => {
  listContainers();
  mountHardware(<Picker forRequestId={41} initial="31" />);
  expect(await screen.findByText(/This container is in use by request #40\./)).toBeVisible();
  // The native options carry no text here; the trigger shows the chosen option's label.
  expect(screen.getByRole("combobox", { name: "Available container" })).toHaveTextContent("Blue container (in use by request #40)");
});

it("keeps the request's own container selectable, and the return form unmarked", async () => {
  listContainers();
  const view = mountHardware(<Picker forRequestId={40} />);
  await waitForChoice("Available container", "31");
  expect(field("Available container").querySelector('option[value="31"]')).not.toBeDisabled();
  view.unmount();
  mountHardware(<Picker initial="31" returning />);
  await waitForChoice("Confirm assigned container", "31");
  expect(field("Confirm assigned container").querySelector('option[value="31"]')).not.toBeDisabled();
  expect(screen.getByRole("combobox", { name: "Confirm assigned container" })).toHaveTextContent(/^Blue container$/);
  expect(screen.queryByText(/is in use by request/)).not.toBeInTheDocument();
});
