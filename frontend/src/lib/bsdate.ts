// Bikram Sambat <-> AD conversion (BS 2000-2098), driven by generated month-length tables.
import { BS_EPOCH_AD, BS_MONTH_LENGTHS, BS_START_YEAR } from "./bs-data";

export const BS_MONTH_NAMES = [
  "Baisakh",
  "Jestha",
  "Ashadh",
  "Shrawan",
  "Bhadra",
  "Ashwin",
  "Kartik",
  "Mangsir",
  "Poush",
  "Magh",
  "Falgun",
  "Chaitra",
];

export interface BsDate {
  year: number;
  month: number; // 1 = Baisakh
  day: number;
}

const DAY_MS = 86_400_000;
const utc = (iso: string) => {
  const [y, m, d] = iso.split("-").map(Number);
  return Date.UTC(y, m - 1, d);
};
const EPOCH = utc(BS_EPOCH_AD);

const isoFromUtc = (ms: number) => new Date(ms).toISOString().slice(0, 10);

/** AD ISO date ("2026-12-01") -> BS date, or null if out of the supported range. */
export function adToBs(iso: string): BsDate | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
  let days = Math.round((utc(iso) - EPOCH) / DAY_MS);
  if (days < 0) return null;
  for (let yi = 0; yi < BS_MONTH_LENGTHS.length; yi++) {
    for (let mi = 0; mi < 12; mi++) {
      const len = BS_MONTH_LENGTHS[yi][mi];
      if (days < len) return { year: BS_START_YEAR + yi, month: mi + 1, day: days + 1 };
      days -= len;
    }
  }
  return null;
}

/** BS date -> AD ISO date, or null if invalid / out of range. */
export function bsToAd({ year, month, day }: BsDate): string | null {
  const yi = year - BS_START_YEAR;
  if (yi < 0 || yi >= BS_MONTH_LENGTHS.length || month < 1 || month > 12) return null;
  if (day < 1 || day > BS_MONTH_LENGTHS[yi][month - 1]) return null;
  let days = 0;
  for (let i = 0; i < yi; i++) days += BS_MONTH_LENGTHS[i].reduce((a, b) => a + b, 0);
  for (let m = 0; m < month - 1; m++) days += BS_MONTH_LENGTHS[yi][m];
  return isoFromUtc(EPOCH + (days + day - 1) * DAY_MS);
}

const pad = (n: number, w = 2) => String(n).padStart(w, "0");

/** "2083-08-15" */
export function formatBs(iso: string | null | undefined): string {
  if (!iso) return "";
  const b = adToBs(iso);
  return b ? `${pad(b.year, 4)}-${pad(b.month)}-${pad(b.day)}` : "";
}

/** "15 Mangsir 2083" */
export function formatBsLong(iso: string | null | undefined): string {
  const b = iso ? adToBs(iso) : null;
  return b ? `${b.day} ${BS_MONTH_NAMES[b.month - 1]} ${b.year}` : "";
}

/** Parse "2083-08-15" (also 2083/8/15) into a BS date. */
export function parseBs(text: string): BsDate | null {
  const m = text.trim().match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
  return m ? { year: Number(m[1]), month: Number(m[2]), day: Number(m[3]) } : null;
}
