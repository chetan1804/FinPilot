import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import {
  ACCESS_COOKIE,
  BACKEND_URL,
  REFRESH_COOKIE,
  clearSession,
  errorResponse,
  refreshTokens,
  sameOrigin,
  setSession,
  type TokenPair,
} from "@/lib/server/session";

/**
 * Authenticated pass-through to the FastAPI backend. Only these top-level resources are
 * reachable (auth is handled by /api/auth/*), and the upstream URL is rebuilt from validated
 * path segments, so a crafted path cannot send the user's token to another host.
 */
const ALLOWED = new Set([
  "auth", // only /auth/me and /auth/api-tokens: see BLOCKED
  "accounts",
  "categories",
  "transactions",
  "budgets",
  "goals",
  "retirement",
  "upcoming",
  "insurance",
  "emergency-fund",
  "family",
  "insights",
  "simulate",
  "portfolio",
  "tax-saver",
  "net-worth",
  "imports",
  "threads",
  "chat",
  "documents",
  "memories",
  "sql",
  "admin",
]);
const BLOCKED_AUTH = new Set(["login", "register", "refresh", "logout"]);
const SEGMENT = /^[A-Za-z0-9._~-]+$/;
const HOP_BY_HOP = ["connection", "keep-alive", "transfer-encoding", "content-length", "host"];

function upstreamUrl(segments: string[], search: string): URL | null {
  if (!segments.length || !ALLOWED.has(segments[0])) return null;
  if (segments[0] === "auth" && BLOCKED_AUTH.has(segments[1] ?? "")) return null;
  if (!segments.every((s) => SEGMENT.test(s) && s !== "." && s !== "..")) return null;
  const url = new URL(`${BACKEND_URL}/${segments.map(encodeURIComponent).join("/")}${search}`);
  return url.origin === new URL(BACKEND_URL).origin ? url : null;
}

async function forward(req: NextRequest, url: URL, body: ArrayBuffer | null, token?: string) {
  const headers = new Headers();
  for (const name of ["content-type", "accept", "x-request-id", "last-event-id"]) {
    const v = req.headers.get(name);
    if (v) headers.set(name, v);
  }
  if (token) headers.set("authorization", `Bearer ${token}`);
  return fetch(url, { method: req.method, headers, body, cache: "no-store", redirect: "manual" });
}

async function handle(req: NextRequest, ctx: RouteContext<"/api/backend/[...path]">) {
  if (!sameOrigin(req)) return errorResponse(403, "bad_origin", "cross-site request refused");
  const { path } = await ctx.params;
  const url = upstreamUrl(path, req.nextUrl.search);
  if (!url) return errorResponse(404, "not_found", "unknown API path");

  const body = ["GET", "HEAD"].includes(req.method) ? null : await req.arrayBuffer();
  let access = req.cookies.get(ACCESS_COOKIE)?.value;
  const refresh = req.cookies.get(REFRESH_COOKIE)?.value;
  let renewed: TokenPair | null = null;

  if (!access && refresh) {
    renewed = await refreshTokens(refresh);
    access = renewed?.access_token;
  }
  let upstream = await forward(req, url, body, access);
  if (upstream.status === 401 && refresh && !renewed) {
    renewed = await refreshTokens(refresh);
    if (renewed) upstream = await forward(req, url, body, renewed.access_token);
  }

  const headers = new Headers(upstream.headers);
  for (const h of HOP_BY_HOP) headers.delete(h);
  if (headers.get("content-type")?.includes("text/event-stream")) {
    headers.set("cache-control", "no-cache, no-transform");
    headers.set("x-accel-buffering", "no");
  }
  // Stream the body through untouched (SSE chat events arrive as the agent produces them).
  const res = new NextResponse(upstream.body, { status: upstream.status, headers });
  if (renewed) setSession(res, renewed);
  else if (upstream.status === 401 && refresh) clearSession(res);
  return res;
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
