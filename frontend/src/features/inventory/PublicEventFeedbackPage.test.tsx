import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { PublicEventFeedbackPage } from "./PublicEventFeedbackPage";

const { tenantPublicRequest } = vi.hoisted(() => ({ tenantPublicRequest: vi.fn() }));
vi.mock("../../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../lib/api")>()),
  tenantPublicRequest,
}));
vi.mock("./useMakerspacePublic", () => ({
  useMakerspacePublic: () => ({
    makerspaceSlug: "lab",
    tenantPath: (section: string) => "/m/lab/" + section,
    header: { homePath: "/m/lab", name: "Lab" },
  }),
}));
vi.mock("../../lib/modules", () => ({ useModules: () => ({ moduleEnabled: () => true }) }));
vi.mock("../../components/chrome/PublicHeaders", () => ({ MakerspaceSiteHeader: () => null }));

it("submits No as false and leaves an unanswered required question unsubmitted", async () => {
  const user = userEvent.setup();
  const path = "/public/lab/events/example/feedback/";
  tenantPublicRequest.mockImplementation(async (_slug, _path, init) => init?.method === "POST"
    ? { thank_you_text: "Thanks for sharing.", certificate: null }
    : {
      event: { title: "Open studio" },
      survey: {
        title: "Studio feedback",
        questions: [{ id: "again", label: "Would you return?", type: "yes_no", required: true, options: [] }],
      },
      mode: "anonymous", requires_auth: false, certificate: null,
    });

  render(<QueryClientProvider client={new QueryClient()}>
    <MemoryRouter initialEntries={["/m/lab/events/example/feedback"]}>
      <Routes><Route path="/m/:slug/events/:publicToken/feedback" element={<PublicEventFeedbackPage />} /></Routes>
    </MemoryRouter>
  </QueryClientProvider>);

  const submit = await screen.findByRole("button", { name: "Send feedback" });
  const no = screen.getByRole("radio", { name: "No" });
  expect(no).not.toBeChecked();
  await user.click(submit);
  expect(tenantPublicRequest).toHaveBeenCalledExactlyOnceWith("lab", path);
  await user.click(no);
  await user.click(submit);
  await waitFor(() => expect(tenantPublicRequest).toHaveBeenCalledWith("lab", path, {
    method: "POST", body: JSON.stringify({ answers: { again: false } }),
  }));
  expect(await screen.findByText("Thanks for sharing.")).toBeVisible();
});
