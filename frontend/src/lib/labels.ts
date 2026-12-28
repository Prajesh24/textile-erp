/** "Cotton · 30s · White · Acme": a raw material / yarn as shown in dropdowns. */
export const materialLabel = (r: Record<string, unknown>): string =>
  [r.name, r.count_denier, r.color_name, r.company]
    .filter((x) => x !== null && x !== undefined && String(x).trim() !== "")
    .join(" · ");
