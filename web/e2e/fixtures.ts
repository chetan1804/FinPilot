import { test as base, type Page, type Route } from "@playwright/test";

export type Ev = [event: string, data: Record<string, unknown>];

export const sse = (events: Ev[]) =>
  events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");

/** A tiny in-memory backend behind /api/backend/*: JSON routes plus scripted SSE turns. */
export class FakeBackend {
  json = new Map<string, unknown>();
  streams: Ev[][] = [];
  requests: { method: string; path: string; body: unknown }[] = [];

  async install(page: Page) {
    await page.context().addCookies([
      { name: "fp_rt", value: "e2e", domain: "localhost", path: "/" },
    ]);
    await page.route("**/api/backend/**", (route) => this.handle(route));
  }

  private async handle(route: Route) {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace("/api/backend", "");
    let body: unknown = null;
    try {
      body = req.postDataJSON();
    } catch {
      body = req.postData();
    }
    this.requests.push({ method: req.method(), path, body });
    const accept = req.headers()["accept"] ?? "";
    if (accept.includes("text/event-stream")) {
      const events = this.streams.shift() ?? [["error", { message: "no scripted turn" }]];
      return route.fulfill({ status: 200, contentType: "text/event-stream", body: sse(events) });
    }
    const key = `${req.method()} ${path}`;
    if (this.json.has(key)) {
      const value = this.json.get(key);
      if (value === 204) return route.fulfill({ status: 204 });
      const v = typeof value === "function" ? (value as (b: unknown) => unknown)(body) : value;
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(v) });
    }
    return route.fulfill({ status: 404, contentType: "application/json", body: '{"error":{"code":"not_found","message":"unmocked"}}' });
  }
}

export const test = base.extend<{ backend: FakeBackend }>({
  backend: async ({ page }, provide) => {
    const backend = new FakeBackend();
    await backend.install(page);
    await provide(backend);
  },
});

export { expect } from "@playwright/test";
