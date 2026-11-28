import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../../lib/api")>("../../../lib/api");
  return { ...actual, staffRequest };
});
vi.mock("./EmailTemplateEditor", () => ({ EmailTemplateEditor: () => null }));

import { StructuredApiError } from "../../../lib/api";
import { EmailTemplatesPanel } from "./EmailTemplatesPanel";
import type { Makerspace } from "./shared";

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <EmailTemplatesPanel makerspace={{ id: 7 } as Makerspace} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  staffRequest.mockReset();
});

describe("EmailTemplatesPanel for an actor with no reachable stream", () => {
  it("reads the list's 404 as nothing to edit, not an error", async () => {
    // A machine-only role whose printing/maintenance streams reach no type here: the
    // server refuses the list with 404 by design (pinned in test_machine_type_email_templates).
    staffRequest.mockRejectedValue(new StructuredApiError(404, { detail: "Not found." }));
    renderPanel();
    expect(await screen.findByText("No templates to edit")).toBeInTheDocument();
    expect(screen.queryByText("Not found.")).toBeNull();
  });

  it("still surfaces any other failure", async () => {
    staffRequest.mockRejectedValue(new StructuredApiError(500, { detail: "Server exploded." }));
    renderPanel();
    expect(await screen.findByText(/Server exploded\./)).toBeInTheDocument();
    expect(screen.queryByText("No templates to edit")).toBeNull();
  });
});
