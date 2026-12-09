import { QueryClient } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it } from "vitest";

import { cleanUploadSession, http, json, mountStaff, resetUploadSession } from "../../../test/staffUploadHarness";
import { machineKeys, type Machine } from "../machinesApi";
import { MachinePublicSettings } from "./MachinePublicSettings";
import { testMachine } from "./machine/machineTestFixtures";

beforeEach(resetUploadSession);
afterEach(cleanUploadSession);

it.each([true, false])("refreshes both public catalogs after setting machine publicity to %s", async (isPublic) => {
  const machine = { ...testMachine, is_public: !isPublic };
  const preview = { name: machine.name, machine_type: { name: "Printer", icon: "" }, image_url: null, status: "idle", usage_hours: "0" };
  const net = http(() => json(preview));
  const { client } = mountStaff(<MachinePublicSettings machine={machine} makerspaceId={1} />, new QueryClient());
  const keys = [machineKeys.list(1), ["public-machines", "forge"], ["public-service-types", "forge"]];
  for (const key of keys) client.setQueryData(key, []);
  client.setQueryData(machineKeys.detail(machine.id), machine);

  await userEvent.setup().click(screen.getByRole("switch", { name: /^Show publicly/ }));

  await waitFor(() => {
    expect(net.writes()).toMatchObject([{ path: `/admin/machines/${machine.id}/publicity`, method: "PATCH", body: { is_public: isPublic } }]);
    for (const key of keys) expect(client.getQueryState(key)?.isInvalidated).toBe(true);
    expect(client.getQueryData<Machine>(machineKeys.detail(machine.id))?.is_public).toBe(isPublic);
  });
});
