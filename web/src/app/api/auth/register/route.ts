import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import {
  BACKEND_URL,
  errorResponse,
  sameOrigin,
  setSession,
  type TokenPair,
} from "@/lib/server/session";

const json = { "content-type": "application/json" };

/** Register, then log straight in. */
export async function POST(req: NextRequest) {
  if (!sameOrigin(req)) return errorResponse(403, "bad_origin", "cross-site request refused");
  const body = (await req.json()) as { email?: string; password?: string; display_name?: string };
  const reg = await fetch(`${BACKEND_URL}/auth/register`, {
    method: "POST",
    headers: json,
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!reg.ok) return new NextResponse(await reg.text(), { status: reg.status, headers: json });
  const login = await fetch(`${BACKEND_URL}/auth/login`, {
    method: "POST",
    headers: json,
    body: JSON.stringify({ email: body.email, password: body.password }),
    cache: "no-store",
  });
  if (!login.ok) return new NextResponse(await login.text(), { status: login.status, headers: json });
  return setSession(NextResponse.json({ ok: true }, { status: 201 }), (await login.json()) as TokenPair);
}
