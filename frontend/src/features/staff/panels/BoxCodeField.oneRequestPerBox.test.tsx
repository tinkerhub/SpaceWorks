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
  hardwareHttp((call) => call.method === "GET" && call.path.includes("/containers")
    ? json(page([{ ...containers[0], held_by_request_id: 40 }, { ...containers[1], held_by_request_id: null }])) : undefined);
}

function Picker({ forRequestId, initial = "" }: { forRequestId?: number; initial?: string }) {
  const [value, setValue] = useState(initial);
  return <BoxCodeField makerspaceId={7} pending={false} value={value} onChange={setValue} forRequestId={forRequestId} />;
}

it("disables a container another request holds and names that request", async () => {
  listContainers();
  mountHardware(<Picker forRequestId={41} />);
  await waitForChoice("Available container", "BOX-B");
  expect(field("Available container").querySelector('option[value="BOX-A"]')).toBeDisabled();
  expect(field("Available container").querySelector('option[value="BOX-B"]')).not.toBeDisabled();
});

it("warns when the chosen code belongs to a container another request holds", async () => {
  listContainers();
  mountHardware(<Picker forRequestId={41} initial="BOX-A" />);
  expect(await screen.findByText(/This container is in use by request #40\./)).toBeVisible();
  // The native options carry no text here; the trigger shows the chosen option's label.
  expect(screen.getByRole("combobox", { name: "Available container" })).toHaveTextContent("Blue container (in use by request #40)");
});

it("keeps the request's own container selectable, and the return form unmarked", async () => {
  listContainers();
  const view = mountHardware(<Picker forRequestId={40} />);
  await waitForChoice("Available container", "BOX-A");
  expect(field("Available container").querySelector('option[value="BOX-A"]')).not.toBeDisabled();
  view.unmount();
  mountHardware(<Picker initial="BOX-A" />);
  await waitForChoice("Available container", "BOX-A");
  expect(field("Available container").querySelector('option[value="BOX-A"]')).not.toBeDisabled();
  expect(screen.getByRole("combobox", { name: "Available container" })).toHaveTextContent(/^Blue container$/);
  expect(screen.queryByText(/is in use by request/)).not.toBeInTheDocument();
});
