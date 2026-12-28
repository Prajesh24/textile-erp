// Nepali/Indian digit grouping: 1,00,000.00
const inr = (min: number, max: number) =>
  new Intl.NumberFormat("en-IN", { minimumFractionDigits: min, maximumFractionDigits: max });

const money = inr(2, 2);
const meters = inr(2, 2);
const kg = inr(3, 3);

export const formatNPR = (v: number | string) => `NPR ${money.format(Number(v))}`;
export const formatAmount = (v: number | string) => money.format(Number(v));
export const formatMeters = (v: number | string) => meters.format(Number(v));
export const formatKg = (v: number | string) => kg.format(Number(v));

/** Compact NPR for tiles and charts: 1,23,456 -> "1.23 L"; 1,23,45,678 -> "1.23 Cr". */
export function formatCompact(v: number | string): string {
  const n = Number(v);
  const a = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  if (a >= 1e7) return `${sign}${(a / 1e7).toFixed(2)} Cr`;
  if (a >= 1e5) return `${sign}${(a / 1e5).toFixed(2)} L`;
  return `${sign}${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(a)}`;
}
