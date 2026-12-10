import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import {
  BACKEND_URL,
  REFRESH_COOKIE,
  clearSession,
  errorResponse,
  sameOrigin,
} from "@/lib/server/session";

export async function POST(req: NextRequest) {
  if (!sameOrigin(req)) return errorResponse(403, "bad_origin", "cross-site request refused");
  const refresh = req.cookies.get(REFRESH_COOKIE)?.value;
  if (refresh) {
    await fetch(`${BACKEND_URL}/auth/logout`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
      cache: "no-store",
    }).catch(() => undefined); // the cookies go regardless
  }
  return clearSession(new NextResponse(null, { status: 204 }));
}
