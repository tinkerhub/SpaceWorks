import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { staffRequest } = vi.hoisted(() => ({ staffRequest: vi.fn() }));

vi.mock("../../lib/api", async () => {
  const actual = await vi.importActual<typeof import("../../lib/api")>("../../lib/api");
  return { ...actual, staffRequest };
});
vi.mock("../forms/CustomFormBuilder", () => ({ CustomFormBuilder: () => null }));
vi.mock("./EventFeedbackResponses", () => ({ EventFeedbackResponses: () => null }));

import { EventFeedbackPanel } from "./EventFeedbackPanel";

const HOUR = 60 * 60 * 1000;
const CLOSED_SURVEY = {
  id: 1, title: "How was it?", thank_you_text: "", is_open: false, certificate_enabled: false,
  questions: [{ id: "q1", label: "Rating", type: "short_text", required: false }],
  answered_question_ids: [], opened_at: null, closed_at: null, response_count: 0,
};

function renderPanel(eventStatus: string, endsAt: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <EventFeedbackPanel eventId={5} makerspaceId={7} eventStatus={eventStatus} endsAt={endsAt} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  staffRequest.mockReset();
  staffRequest.mockResolvedValue({ survey: CLOSED_SURVEY });
});

describe("EventFeedbackPanel open window", () => {
  it("enables Open responses once a published event has ended", async () => {
    renderPanel("published", new Date(Date.now() - HOUR).toISOString());
    expect(await screen.findByRole("button", { name: "Open responses" })).toBeEnabled();
  });

  it("withholds Open responses before the event ends and says why", async () => {
    renderPanel("published", new Date(Date.now() + HOUR).toISOString());
    expect(await screen.findByRole("button", { name: "Open responses" })).toBeDisabled();
    expect(screen.getByText("Responses can open once the event has ended.")).toBeInTheDocument();
  });

  it("withholds Open responses on a cancelled event", async () => {
    renderPanel("cancelled", new Date(Date.now() - HOUR).toISOString());
    expect(await screen.findByRole("button", { name: "Open responses" })).toBeDisabled();
  });

  it("requires at least one saved question before opening", async () => {
    staffRequest.mockResolvedValue({ survey: { ...CLOSED_SURVEY, questions: [] } });
    renderPanel("completed", new Date(Date.now() - HOUR).toISOString());
    expect(await screen.findByRole("button", { name: "Open responses" })).toBeDisabled();
    expect(screen.getByText("Save at least one question before opening responses.")).toBeVisible();
  });
});
