import { expect, it } from "vitest";
import { addHardwareQr, MAX_HARDWARE_QR_BATCH } from "./hardwareQrBatch";

it("keeps duplicate codes out and admits the 50th, but not the 51st code", () => {
  const payloads = Array.from({ length: MAX_HARDWARE_QR_BATCH - 1 }, (_, index) => `qr-${index + 1}`);
  expect(addHardwareQr(payloads, "qr-1")).toBe(payloads);
  const full = addHardwareQr(payloads, "qr-50");
  expect(full).toHaveLength(50);
  expect(addHardwareQr(full, "qr-51")).toBe(full);
});
