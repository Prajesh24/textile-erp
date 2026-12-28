// Authenticated pass-through to the Django API. Adds the Bearer token from the httpOnly
// cookie and transparently refreshes it once if the backend answers 401.
import { cookies } from "next/headers";
import { NextResponse, type NextRequest } from "next/server";
import {
  ACCESS_COOKIE,
  BACKEND_URL,
  REFRESH_COOKIE,
  clearSessionCookies,
  refreshAccessToken,
  setAccessCookie,
} from "@/lib/auth-server";

export const dynamic = "force-dynamic";

async function forward(
  req: NextRequest,
  path: string[],
  body: ArrayBuffer | undefined,
  token?: string,
) {
  const url = `${BACKEND_URL}/api/${path.join("/")}/${req.nextUrl.search}`;
  const headers = new Headers();
  const ct = req.headers.get("content-type");
  if (ct) headers.set("Content-Type", ct);
  headers.set("Accept", req.headers.get("accept") ?? "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return fetch(url, { method: req.method, headers, body, cache: "no-store", redirect: "manual" });
}

async function handler(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const jar = await cookies();
  const body = ["GET", "HEAD"].includes(req.method) ? undefined : await req.arrayBuffer();
  let access = jar.get(ACCESS_COOKIE)?.value;
  const refresh = jar.get(REFRESH_COOKIE)?.value;
  let refreshed = false;

  if (!access && refresh) {
    access = (await refreshAccessToken(refresh)) ?? undefined;
    refreshed = !!access;
  }
  let upstream = await forward(req, path, body, access).catch(() => null);
  if (upstream?.status === 401 && refresh && !refreshed) {
    access = (await refreshAccessToken(refresh)) ?? undefined;
    refreshed = !!access;
    if (access) upstream = await forward(req, path, body, access).catch(() => null);
  }
  if (!upstream) return NextResponse.json({ detail: "Cannot reach the server." }, { status: 502 });

  const res = new NextResponse(upstream.status === 204 ? null : upstream.body, {
    status: upstream.status,
  });
  for (const h of ["content-type", "content-disposition"]) {
    const v = upstream.headers.get(h);
    if (v) res.headers.set(h, v);
  }
  if (refreshed && access) setAccessCookie(res, access);
  if (upstream.status === 401 && !refreshed) clearSessionCookies(res);
  return res;
}

export { handler as GET, handler as POST, handler as PUT, handler as PATCH, handler as DELETE };
