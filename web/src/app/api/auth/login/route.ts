import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import {
  BACKEND_URL,
  errorResponse,
  sameOrigin,
  setSession,
  type TokenPair,
} from "@/lib/server/session";

export async function POST(req: NextRequest) {
  if (!sameOrigin(req)) return errorResponse(403, "bad_origin", "cross-site request refused");
  const body = await req.text();
  const r = await fetch(`${BACKEND_URL}/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body,
    cache: "no-store",
  });
  if (!r.ok) return new NextResponse(await r.text(), { status: r.status, headers: json });
  return setSession(NextResponse.json({ ok: true }), (await r.json()) as TokenPair);
}

const json = { "content-type": "application/json" };
