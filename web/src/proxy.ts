import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

/**
 * Optimistic check only (no token verification here): send visitors without a session cookie to
 * the login page. Real authorization happens in the backend on every API call.
 */
const PUBLIC = ["/login", "/register"];
/** Open to everyone, signed in or not. */
const LANDING = "/welcome";

export function proxy(req: NextRequest) {
  const { pathname } = req.nextUrl;
  const hasSession = req.cookies.has("fp_rt");
  if (pathname === LANDING) return NextResponse.next();
  const isPublic = PUBLIC.some((p) => pathname === p || pathname.startsWith(`${p}/`));
  if (!hasSession && pathname === "/") return NextResponse.redirect(new URL(LANDING, req.url));
  if (!hasSession && !isPublic) {
    const url = new URL("/login", req.url);
    if (pathname !== "/") url.searchParams.set("next", pathname);
    return NextResponse.redirect(url);
  }
  if (hasSession && isPublic) return NextResponse.redirect(new URL("/", req.url));
  return NextResponse.next();
}

export const config = {
  // pages only: never run on API routes (Proxy buffers request bodies) or static assets
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|manifest.webmanifest|.*\\.(?:png|svg|ico|jpg)$).*)"],
};
