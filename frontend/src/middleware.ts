import { NextResponse, type NextRequest } from "next/server";
import {
  ACCESS_COOKIE,
  REFRESH_COOKIE,
  refreshAccessToken,
  setAccessCookie,
} from "@/lib/auth-server";

// Guards every page except /login, the auth/proxy route handlers and static assets.
// If the short-lived access cookie has expired, silently refreshes it using the refresh cookie.
export async function middleware(req: NextRequest) {
  const access = req.cookies.get(ACCESS_COOKIE)?.value;
  if (access) return NextResponse.next();

  const refresh = req.cookies.get(REFRESH_COOKIE)?.value;
  if (refresh) {
    const newAccess = await refreshAccessToken(refresh);
    if (newAccess) {
      // Make the new token visible to this request's server components, and persist it.
      req.cookies.set(ACCESS_COOKIE, newAccess);
      const res = NextResponse.next({ request: { headers: req.headers } });
      setAccessCookie(res, newAccess);
      return res;
    }
  }

  const url = req.nextUrl.clone();
  url.pathname = "/login";
  url.search = "";
  return NextResponse.redirect(url);
}

export const config = {
  matcher: ["/((?!login|auth|proxy|_next/static|_next/image|favicon.ico).*)"],
};
