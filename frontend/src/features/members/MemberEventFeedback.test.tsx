import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { MemberEventFeedback } from "./MemberEventFeedback";

const { memberRequest } = vi.hoisted(() => ({ memberRequest: vi.fn() }));
vi.mock("../../lib/api", async () => ({
  ...await vi.importActual<typeof import("../../lib/api")>("../../lib/api"), memberRequest,
}));

it("submits an explicit No as false for a required feedback question", async () => {
  const user = userEvent.setup();
  const path = "/member/makerspaces/2/event-registrations/4/feedback/";
  memberRequest.mockResolvedValue({
    survey: {
      title: "Event feedback",
      questions: [{ id: "again", label: "Would you attend again?", type: "yes_no", required: true, options: [] }],
    },
    requires_auth: false,
    certificate: null,
  });
  render(<QueryClientProvider client={new QueryClient()}>
    <MemberEventFeedback makerspaceId={2} makerspaceSlug="forge" registrationId={4} feedbackPath={path} certificate={null} />
  </QueryClientProvider>);
  await user.click(screen.getByRole("button", { name: "Leave feedback" }));
  const no = await screen.findByRole("radio", { name: "No" });
  expect(no).not.toBeChecked();
  expect(screen.getByRole("radio", { name: "Yes" })).not.toBeChecked();
  await user.click(screen.getByRole("button", { name: "Send feedback" }));
  expect(memberRequest).toHaveBeenCalledTimes(1);
  await user.click(no);
  await user.click(screen.getByRole("button", { name: "Send feedback" }));
  await waitFor(() => expect(memberRequest).toHaveBeenCalledWith(path, {
    method: "POST", body: JSON.stringify({ answers: { again: false } }),
  }));
});
