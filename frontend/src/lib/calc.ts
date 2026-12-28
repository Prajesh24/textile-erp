// Display-only arithmetic for live totals in forms. The server recomputes everything with Decimal.
const n = (v: unknown) => {
  const x = Number(v);
  return Number.isFinite(x) ? x : 0;
};
const r2 = (x: number) => Math.round((x + Number.EPSILON) * 100) / 100;

export interface LineIn {
  qty?: unknown;
  rate?: unknown;
  discount_pct?: unknown;
  vat_rate?: unknown;
}

export function lineAmounts(l: LineIn, defaultVat = 13) {
  const gross = r2(n(l.qty ?? 1) * n(l.rate));
  const disc = r2((gross * n(l.discount_pct)) / 100);
  const taxable = r2(gross - disc);
  const vatRate = l.vat_rate === "" || l.vat_rate === undefined ? defaultVat : n(l.vat_rate);
  const vat = r2((taxable * vatRate) / 100);
  return { gross, disc, taxable, vat, total: r2(taxable + vat) };
}

export function sumLines(lines: LineIn[] | undefined, defaultVat = 13) {
  const t = { gross: 0, disc: 0, taxable: 0, vat: 0, total: 0 };
  for (const l of lines ?? []) {
    const a = lineAmounts(l, defaultVat);
    t.gross += a.gross;
    t.disc += a.disc;
    t.taxable += a.taxable;
    t.vat += a.vat;
    t.total += a.total;
  }
  return Object.fromEntries(Object.entries(t).map(([k, v]) => [k, r2(v)])) as typeof t;
}
