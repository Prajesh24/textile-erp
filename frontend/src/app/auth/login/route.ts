import { NextResponse } from "next/server";
import { BACKEND_URL, setSessionCookies } from "@/lib/auth-server";

export async function POST(req: Request) {
  const body = await req.text();
  const upstream = await fetch(`${BACKEND_URL}/api/auth/login/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    cache: "no-store",
  }).catch(() => null);

  if (!upstream) {
    return NextResponse.json({ detail: "Cannot reach the server." }, { status: 502 });
  }
  const data = await upstream.json().catch(() => ({}));
  if (!upstream.ok) {
    return NextResponse.json(data, { status: upstream.status });
  }
  const res = NextResponse.json({ user: data.user });
  setSessionCookies(res, data.access, data.refresh);
  return res;
}
