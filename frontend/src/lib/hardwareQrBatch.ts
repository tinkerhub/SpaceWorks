export const MAX_HARDWARE_QR_BATCH = 50;

export function addHardwareQr(payloads: string[], payload: string) {
  return payloads.length >= MAX_HARDWARE_QR_BATCH || payloads.includes(payload)
    ? payloads : [...payloads, payload];
}
