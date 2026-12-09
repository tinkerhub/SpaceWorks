import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { PublicEvidenceUpload } from "./PublicEvidenceUpload";
import { requestPublicEvidenceUpload, uploadPublicEvidenceFile } from "./selfCheckoutApi";

vi.mock("./selfCheckoutApi");

it("uploads the same selected photo again after storage rejects the first attempt", async () => {
  const user = userEvent.setup();
  vi.mocked(requestPublicEvidenceUpload).mockResolvedValue({
    evidence_id: 91, upload_url: "https://storage.example.test", fields: {}, object_key: "staging",
  });
  vi.mocked(uploadPublicEvidenceFile).mockRejectedValueOnce(new Error("Storage unavailable")).mockResolvedValueOnce(undefined);
  const onUploaded = vi.fn();
  render(<PublicEvidenceUpload slug="forge" evidenceType="return" onUploaded={onUploaded} />);
  const file = new File(["photo"], "return.jpg", { type: "image/jpeg" });
  const input = screen.getByLabelText("Return photo");
  await user.upload(input, file);
  expect(await screen.findByText("Storage unavailable")).toBeVisible();
  await user.upload(input, file);
  expect(await screen.findByText("Photo uploaded")).toBeVisible();
  expect(onUploaded).toHaveBeenLastCalledWith(91);
  expect(uploadPublicEvidenceFile).toHaveBeenCalledTimes(2);
});
