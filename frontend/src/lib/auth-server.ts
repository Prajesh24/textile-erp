// Server-only helpers for the cookie-based JWT session (BFF pattern).
// Tokens live in httpOnly cookies; browser JS never sees them.
import type { NextResponse } from "next/server";

export const ACCESS_COOKIE = "erp_access";
export const REFRESH_COOKIE = "erp_refresh";
const ACCESS_MAX_AGE = 29 * 60; // access token lasts 30 min; expire the cookie a bit earlier
const REFRESH_MAX_AGE = 7 * 24 * 60 * 60;

export const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";

const cookieBase = () => ({
  httpOnly: true,
  sameSite: "lax" as const,
  secure: process.env.COOKIE_SECURE === "1",
  path: "/",
});

export function setAccessCookie(res: NextResponse, access: string) {
  res.cookies.set(ACCESS_COOKIE, access, { ...cookieBase(), maxAge: ACCESS_MAX_AGE });
}

export function setSessionCookies(res: NextResponse, access: string, refresh: string) {
  setAccessCookie(res, access);
  res.cookies.set(REFRESH_COOKIE, refresh, { ...cookieBase(), maxAge: REFRESH_MAX_AGE });
}

export function clearSessionCookies(res: NextResponse) {
  res.cookies.set(ACCESS_COOKIE, "", { ...cookieBase(), maxAge: 0 });
  res.cookies.set(REFRESH_COOKIE, "", { ...cookieBase(), maxAge: 0 });
}

/** Exchange a refresh token for a new access token. Returns null if rejected. */
export async function refreshAccessToken(refresh: string): Promise<string | null> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/auth/refresh/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh }),
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = (await res.json()) as { access?: string };
    return data.access ?? null;
  } catch {
    return null;
  }
}
