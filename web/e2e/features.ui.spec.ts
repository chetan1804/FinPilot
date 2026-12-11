import { expect, test } from "./fixtures";

test("visitors without a session land on the welcome page", async ({ browser }) => {
  const page = await browser.newPage();
  await page.goto("/");
  await expect(page).toHaveURL(/\/welcome$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Ask your money");
  await page.getByRole("link", { name: "Sign in" }).first().click();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await page.close();
});

test("transactions list, filter and recategorize", async ({ page, backend }) => {
  const txn = {
    id: "t1",
    account_id: "a1",
    posted_at: "2026-12-02",
    amount: "-450.00",
    currency: "INR",
    description_raw: "SWIGGY ORDER 12345",
    merchant_norm: "Swiggy",
    category_id: null,
    category_name: null,
    category_source: "llm",
    category_confidence: 0.62,
    source: "csv",
    notes: null,
  };
  backend.json.set("GET /categories", [
    { id: "c1", name: "Food & Dining", kind: "expense", parent_id: null },
    { id: "c2", name: "Transport", kind: "expense", parent_id: null },
  ]);
  backend.json.set("GET /accounts", [{ id: "a1", name: "HDFC Savings" }]);
  backend.json.set("GET /transactions", { items: [txn], total: 1, limit: 25, offset: 0 });
  backend.json.set("PATCH /transactions/t1", (b: unknown) => ({
    ...txn,
    ...(b as object),
    category_name: "Food & Dining",
    category_source: "user",
  }));

  await page.goto("/transactions");
  await expect(page.getByRole("cell", { name: /Swiggy/ })).toBeVisible();
  await expect(page.getByText("LLM 62%")).toBeVisible();
  await expect(page.getByRole("cell", { name: "−₹450.00" })).toBeVisible();

  await page.getByLabel("Category for Swiggy").selectOption("c1");
  await expect(page.getByText("you", { exact: true })).toBeVisible();
  expect(backend.requests.find((r) => r.method === "PATCH")?.body).toEqual({ category_id: "c1" });

  await page.getByRole("button", { name: "Spent" }).click();
  await expect
    .poll(() => backend.requests.filter((r) => r.path === "/transactions").length)
    .toBeGreaterThan(1);
});

test("budgets and goals show progress and create a goal", async ({ page, backend }) => {
  let goals = [{ id: "g1", name: "Emergency fund", target_amount: "150000", saved_amount: "60000", target_date: null }];
  backend.json.set("GET /categories", []);
  backend.json.set("GET /insights/budgets", [
    {
      budget_id: "b1",
      category: "Food & Dining",
      period: "monthly",
      limit: "6000",
      spent: "7200",
      remaining: "-1200",
      used_pct: "120",
      projected: null,
      projected_over: null,
      period_start: "2026-12-01",
      period_end: "2026-12-31",
    },
  ]);
  backend.json.set("GET /goals", () => goals);
  backend.json.set("POST /goals", (b: unknown) => {
    const g = { id: "g2", saved_amount: "0", target_date: null, ...(b as object) } as (typeof goals)[number];
    goals = [...goals, g];
    return g;
  });

  await page.goto("/budgets");
  await expect(page.getByText("Over by ₹1,200")).toBeVisible();
  await expect(page.getByText("40% saved")).toBeVisible();
  await page.getByRole("button", { name: "New goal" }).click();
  await page.getByLabel("Goal name").fill("New laptop");
  await page.getByLabel("Target amount").fill("90000");
  await page.getByRole("button", { name: "Save goal" }).click();
  await expect(page.getByText("New laptop")).toBeVisible();
});
