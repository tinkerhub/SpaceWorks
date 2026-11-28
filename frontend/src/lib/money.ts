/**
 * Shared money formatter (design system, voice and content: "Dates, times, numbers and
 * money"). Formats a server-computed decimal amount in its own currency, e.g. "₹1,200.00"
 * or "€12.50"; an unknown currency code falls back to the code plus the value. It never
 * reprices or rounds beyond what the currency itself defines.
 */
export function formatMoney(amount: string, currency: string) {
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: currency.toUpperCase() }).format(Number(amount));
  } catch {
    return `${currency.toUpperCase()} ${amount}`;
  }
}
