import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { serviceStatus } from "../machineService/serviceTestFixtures";
import { StatusStepper } from "./PublicPrintRequestParts";

it("shows cancellation as a terminal state", () => {
  render(<StatusStepper status={{ ...serviceStatus, status: "cancelled" }} />);
  expect(screen.getByRole("status")).toHaveTextContent("Project enclosure is cancelled.");
  expect(screen.queryByRole("list")).not.toBeInTheDocument();
});
