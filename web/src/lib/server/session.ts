import "server-only";

import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

/**
 * Backend-for-frontend session: the FastAPI JWT pair lives in httpOnly cookies, so browser
 * JavaScript never sees a token. Route handlers attach the access token server-side and refresh
 * it when it expires. The backend rotates refresh tokens with reuse detection (a reused token
 * revokes the whole family), so concurrent refreshes of the same token are coalesced.
 */

export const BACKEND_URL = (process.env.FINPILOT_API_URL ?? "http://localhost:8000").replace(
  /\/$/,
  "",
);
export const ACCESS_COOKIE = "fp_at";
export const REFRESH_COOKIE = "fp_rt";
const REFRESH_MAX_AGE_S = 30 * 24 * 3600;

export type TokenPair = {
  access_token: string;
  refresh_token: string;
  expires_in: number;
};

const secure = process.env.NODE_ENV === "production";

export function setSession(res: NextResponse, tokens: TokenPair): NextResponse {
  const base = { httpOnly: true, sameSite: "lax" as const, secure, path: "/" };
  res.cookies.set(ACCESS_COOKIE, tokens.access_token, {
    ...base,
    maxAge: Math.max(30, tokens.expires_in - 30),
  });
  res.cookies.set(REFRESH_COOKIE, tokens.refresh_token, { ...base, maxAge: REFRESH_MAX_AGE_S });
  return res;
}

export function clearSession(res: NextResponse): NextResponse {
  res.cookies.delete(ACCESS_COOKIE);
  res.cookies.delete(REFRESH_COOKIE);
  return res;
}

const inflight = new Map<string, Promise<TokenPair | null>>();

/** Exchange a refresh token once, however many requests ask at the same moment. */
export function refreshTokens(refreshToken: string): Promise<TokenPair | null> {
  const existing = inflight.get(refreshToken);
  if (existing) return existing;
  const p = (async () => {
    const r = await fetch(`${BACKEND_URL}/auth/refresh`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
      cache: "no-store",
    });
    return r.ok ? ((await r.json()) as TokenPair) : null;
  })().finally(() => {
    // keep the result briefly so requests that read the old cookie still coalesce
    setTimeout(() => inflight.delete(refreshToken), 10_000);
  });
  inflight.set(refreshToken, p);
  return p;
}

/** Mutating requests must come from our own pages (defence in depth on top of SameSite). */
export function sameOrigin(req: NextRequest): boolean {
  if (["GET", "HEAD", "OPTIONS"].includes(req.method)) return true;
  const origin = req.headers.get("origin");
  if (!origin) return false;
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host");
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

export function errorResponse(status: number, code: string, message: string): NextResponse {
  return NextResponse.json({ error: { code, message } }, { status });
}
