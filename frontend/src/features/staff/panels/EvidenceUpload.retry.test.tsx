import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { EvidenceUpload } from "./EvidenceUpload";
import { cleanUploadSession, evidenceContract, http, json, mountStaff, noContent, photo, resetUploadSession, storageUrl } from "../../../test/staffUploadHarness";

beforeEach(resetUploadSession);
afterEach(cleanUploadSession);
const props = { makerspaceId: 7, evidenceType: "issue" as const };

it("retries a failed upload when the same file is selected again", async () => {
  const user = userEvent.setup();
  let attempts = 0;
  const publish = vi.fn();
  http((call) => call.path === storageUrl
    ? (++attempts === 1 ? new Response(null, { status: 503 }) : noContent())
    : json(evidenceContract("PUT", 71)));
  mountStaff(<EvidenceUpload {...props} onUploaded={publish} />);
  const input = screen.getByLabelText("issue photo");
  await user.upload(input, photo);
  await waitFor(() => expect(input).toBeEnabled());
  expect(publish).toHaveBeenLastCalledWith(null);
  await user.upload(input, photo);
  await waitFor(() => expect(publish).toHaveBeenLastCalledWith(71));
  expect(attempts).toBe(2);
});
