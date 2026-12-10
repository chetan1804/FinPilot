import { expect, test } from "./fixtures";

test("memory page lists, adds and forgets memories", async ({ page, backend }) => {
  let items = [{ id: "m1", kind: "goal", content: "Saving for a bike by June", created_at: "2026-12-01T00:00:00Z" }];
  backend.json.set("GET /memories", () => items);
  backend.json.set("POST /memories", (body: unknown) => {
    const b = body as { kind: string; content: string };
    const m = { id: "m2", kind: b.kind, content: b.content, created_at: "2026-12-10T00:00:00Z" };
    items = [m, ...items];
    return m;
  });
  backend.json.set("DELETE /memories/m1", () => {
    items = items.filter((m) => m.id !== "m1");
    return {};
  });
  await page.goto("/memories");
  await expect(page.getByTestId("memories")).toContainText("Saving for a bike by June");
  await page.getByLabel("New memory").fill("Salary arrives on the 1st");
  await page.getByRole("button", { name: "Remember" }).click();
  await expect(page.getByTestId("memories")).toContainText("Salary arrives on the 1st");
  await page.getByRole("button", { name: "Forget: Saving for a bike by June" }).click();
  await expect(page.getByTestId("memories")).not.toContainText("Saving for a bike");
});

test("a receipt upload opens a review form that flags low-confidence fields", async ({ page, backend }) => {
  backend.json.set("GET /documents", []);
  backend.json.set("GET /accounts", [{ id: "a1", name: "HDFC Savings" }]);
  backend.json.set("GET /categories", [{ id: "c1", name: "Food & Dining", kind: "expense" }]);
  backend.json.set("POST /documents/receipts", {
    document_id: "d1",
    created: true,
    draft: {
      merchant: "Cafe Monsoon",
      posted_at: "2026-01-24",
      amount: "735.00",
      tax: "35.00",
      category: "Food & Dining",
      items: [{ description: "Masala Chai", amount: "90.00" }],
      confidence: { merchant: 0.95, date: 0.9, total: 0.55 },
      needs_review: ["total"],
    },
  });
  backend.json.set("POST /transactions", (b: unknown) => ({ id: "t1", ...(b as object) }));
  await page.goto("/documents");
  await page.locator('input[type="file"]').setInputFiles({
    name: "receipt.png",
    mimeType: "image/png",
    buffer: Buffer.from("89504e470d0a1a0a", "hex"),
  });
  const review = page.getByTestId("receipt-review");
  await expect(review).toContainText("please check");
  await expect(review.getByLabel(/Merchant/)).toHaveValue("Cafe Monsoon");
  await review.getByLabel(/Total/).fill("745");
  await review.getByRole("button", { name: "Add transaction" }).click();
  await expect(page.getByText("Added ₹745.00 at Cafe Monsoon.")).toBeVisible();
  const tx = backend.requests.find((r) => r.path === "/transactions")?.body as Record<string, unknown>;
  expect(tx).toMatchObject({ account_id: "a1", amount: "-745.00", description: "Cafe Monsoon", category_id: "c1" });
});

test("pages redirect to login without a session", async ({ browser }) => {
  const page = await browser.newPage();
  await page.goto("/memories");
  await expect(page).toHaveURL(/\/login\?next=%2Fmemories/);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await page.close();
});

test("admins see a Usage link and the usage dashboard", async ({ page, backend }) => {
  backend.json.set("GET /auth/me", { id: "u1", email: "a@example.com", display_name: "A", is_admin: true });
  const row = (key: string, calls: number) => ({
    key,
    calls,
    errors: 1,
    cache_hits: 2,
    prompt_tokens: 1000,
    completion_tokens: 200,
    cost_usd: 0,
    latency_ms_p50: 1800,
    latency_ms_p95: 4200,
  });
  backend.json.set("GET /admin/usage", {
    since: "2026-11-11",
    totals: row("total", 40),
    by_day: [
      { day: "2026-12-09", calls: 15, errors: 0, cache_hits: 1, tokens: 900, cost_usd: 0 },
      { day: "2026-12-10", calls: 25, errors: 1, cache_hits: 1, tokens: 1300, cost_usd: 0 },
    ],
    by_task_model: [row("router · ollama_chat/llama3.2:3b", 30)],
    by_agent: [row("supervisor", 30), row("analyst", 10)],
    recent_errors: [{ at: "2026-12-10T10:00:00Z", task: "router", model: "m", error: "Timeout" }],
  });
  await page.goto("/admin");
  await expect(page.getByRole("link", { name: "Usage" })).toBeVisible();
  await expect(page.getByText("2.5%")).toBeVisible(); // 1 error of 40 calls
  await expect(page.getByText("router · ollama_chat/llama3.2:3b")).toBeVisible();
  await expect(page.getByText("Timeout")).toBeVisible();
});

test("non-admins get no Usage link and a clear message", async ({ page, backend }) => {
  backend.json.set("GET /auth/me", { id: "u2", email: "b@example.com", display_name: "B", is_admin: false });
  await page.route("**/api/backend/admin/usage**", (r) =>
    r.fulfill({ status: 403, contentType: "application/json", body: '{"error":{"code":"forbidden","message":"admin only"}}' }),
  );
  await page.goto("/admin");
  await expect(page.getByText("Admins only.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Usage" })).toHaveCount(0);
});
