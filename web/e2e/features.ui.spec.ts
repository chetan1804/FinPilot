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

test("what-if simulator re-runs the projection when an assumption changes", async ({ page, backend }) => {
  const result = (ret: number) => ({
    kind: "prepay_vs_invest",
    assumptions: {
      loan_outstanding: "3000000",
      loan_rate_pct: "8.5",
      remaining_months: 180,
      current_emi: "29542",
      lump_sum: "200000",
      expected_return_pct: String(ret),
      inflation_pct: "6",
      years: 10,
      mode: "reduce_tenure",
      notes: ["expected return is an assumption, not a promise; try other values"],
    },
    new_emi: "29542",
    remaining_months_after_prepay: 158,
    months_saved: 22,
    interest_saved: "460119",
    net_worth_prepay: "-973392",
    net_worth_invest: ret > 8.84 ? "-818751" : "-1008136",
    difference: ret > 8.84 ? "154641" : "34744",
    ahead_at_assumed_return: ret > 8.84 ? "invest" : "prepay",
    breakeven_return_pct: "8.84",
    net_worth_prepay_today_money: "-543537",
    net_worth_invest_today_money: "-457187",
    loan_closed_in_month_if_prepay: null,
    loan_closed_in_month_if_invest: null,
    yearly: Array.from({ length: 10 }, (_, i) => ({ year: i + 1, prepay: String(-2800000 + i * 180000), invest: String(-2700000 + i * 190000) })),
    disclaimer: "An illustration under the stated assumptions, not a recommendation or a forecast.",
  });
  backend.json.set("POST /simulate/prepay-vs-invest", (b: unknown) => result((b as { expected_return_pct: number }).expected_return_pct));

  await page.goto("/what-if");
  const card = page.getByTestId("what-if");
  await expect(card.getByText("₹4,60,119")).toBeVisible();
  await expect(card.getByText("-₹8,18,751")).toBeVisible();
  await expect(page.getByTestId("breakeven")).toContainText("8.84%");
  await expect(card.getByRole("img", { name: "Net worth: prepay vs invest" })).toBeVisible();

  await card.getByRole("slider").first().fill("8");
  await expect(card.getByText("-₹10,08,136")).toBeVisible();
  const runs = backend.requests.filter((r) => r.path === "/simulate/prepay-vs-invest");
  expect(runs.at(-1)?.body).toMatchObject({ expected_return_pct: 8, loan_outstanding: 3000000, remaining_years: 15 });
});
