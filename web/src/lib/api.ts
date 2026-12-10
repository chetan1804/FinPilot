/** Browser-side API client: everything goes through the same-origin BFF (/api/backend/*). */

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

async function parseError(r: Response): Promise<ApiError> {
  try {
    const body = await r.json();
    const err = body?.error ?? {};
    const detail = Array.isArray(body?.detail) ? body.detail[0]?.msg : body?.detail;
    return new ApiError(r.status, err.code ?? "error", err.message ?? detail ?? r.statusText);
  } catch {
    return new ApiError(r.status, "error", r.statusText);
  }
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const r = await fetch(`/api/backend${path}`, { ...init, cache: "no-store" });
  if (r.status === 401 && typeof window !== "undefined") {
    // session is gone (refresh failed): full reload to the login page, outside React
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
  }
  if (!r.ok) throw await parseError(r);
  return r;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const r = await apiFetch(path, init);
  return (r.status === 204 ? undefined : await r.json()) as T;
}

export function postJson<T>(path: string, body: unknown, method = "POST"): Promise<T> {
  return api<T>(path, {
    method,
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

export async function authPost(path: "login" | "register" | "logout", body?: unknown) {
  const r = await fetch(`/api/auth/${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw await parseError(r);
}

export type SseEvent = { event: string; data: Record<string, unknown> };

/** POST + read a text/event-stream response (EventSource cannot POST). */
export async function* streamEvents(
  path: string,
  body: unknown,
  signal?: AbortSignal,
): AsyncGenerator<SseEvent> {
  const r = await apiFetch(path, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.body) return;
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let split: number;
    while ((split = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);
      const parsed = parseBlock(block);
      if (parsed) yield parsed;
    }
  }
}

export function parseBlock(block: string): SseEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  if (!data.length) return null;
  try {
    return { event, data: JSON.parse(data.join("\n")) };
  } catch {
    return null;
  }
}

export const inr = (v: number | string | null | undefined, digits = 0) =>
  v === null || v === undefined || v === ""
    ? "—"
    : new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency: "INR",
        maximumFractionDigits: digits,
      }).format(Number(v));
