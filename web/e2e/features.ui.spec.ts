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

test("portfolio imports a statement, then shows holdings, SIPs and a fund", async ({ page, backend }) => {
  const sip = {
    isin: "INF0DEMO0002",
    scheme_name: "Demo Flexi Cap Fund - Direct Growth (synthetic)",
    amount: "5000",
    day_of_month: 7,
    start: "2023-11-07",
    last: "2026-11-09",
    instalments: 37,
    active: true,
  };
  const holding = {
    isin: "INF0DEMO0002",
    scheme_name: sip.scheme_name,
    amc: "Demo AMC (synthetic)",
    category: "Equity Scheme - Flexi Cap Fund",
    asset_class: "equity",
    plan: "direct",
    folios: ["91827364/52"],
    units: "1969.9",
    nav: "124.3871",
    nav_date: "2026-11-30",
    current_value: "245031",
    invested: "185000",
    unrealised_gain: "60031",
    unrealised_gain_pct: "32.45",
    realised_gain: "0",
    xirr_pct: "18.80",
    day_change: "-1200",
    avg_holding_days: 540,
    weight_pct: "100.0",
    sip,
  };
  const empty = {
    as_of: null, current_value: "0", invested: "0", unrealised_gain: "0", unrealised_gain_pct: null,
    realised_gain: "0", xirr_pct: null, day_change: null, day_change_pct: null, holdings_count: 0,
    allocation_by_asset: [], allocation_by_amc: [], holdings: [], sips: [], monthly_sip_total: "0", stale_navs: [], notes: [],
  };
  const full = {
    ...empty,
    as_of: "2026-11-30", current_value: "245031", invested: "185000", unrealised_gain: "60031",
    unrealised_gain_pct: "32.45", xirr_pct: "18.80", day_change: "-1200", day_change_pct: "-0.49", holdings_count: 1,
    allocation_by_asset: [{ key: "equity", value: "245031", pct: "100.00" }],
    allocation_by_amc: [{ key: "Demo AMC (synthetic)", value: "245031", pct: "100.00" }],
    holdings: [holding], sips: [sip], monthly_sip_total: "5000",
  };
  const points = [
    { month: "2026-10", invested: "180000", value: "238000" },
    { month: "2026-11", invested: "185000", value: "245031" },
  ];
  let imported = false;
  backend.json.set("GET /portfolio", () => (imported ? full : empty));
  backend.json.set("GET /portfolio/history", () => ({ points: imported ? points : [] }));
  backend.json.set("POST /portfolio/import", () => {
    imported = true;
    return { kind: "csv", rows_total: 37, rows_imported: 37, rows_duplicate: 0, rows_invalid: 0, schemes_added: 1, errors: [] };
  });
  backend.json.set("GET /portfolio/holdings/INF0DEMO0002", {
    holding,
    transactions: [{ txn_date: "2026-11-09", txn_type: "sip", folio: "91827364/52", amount: "5000", units: "40.2", nav: "124.3871" }],
    history: points,
  });

  await page.goto("/portfolio");
  await expect(page.getByText("No mutual funds yet")).toBeVisible();
  await page.getByLabel("Statement (PDF or CSV)").setInputFiles({
    name: "funds.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("date,isin,scheme_name,folio,type,amount,units,nav\n"),
  });
  await expect(page.getByLabel("PDF password")).toHaveCount(0); // only asked for PDFs
  await page.getByRole("button", { name: "Import" }).click();
  await expect(page.getByText("Imported 37 transactions.")).toBeVisible();

  await expect(page.getByText("₹2,45,031").first()).toBeVisible();
  await expect(page.getByText("+18.80%")).toBeVisible();
  await expect(page.getByText("a month in active SIPs")).toBeVisible();
  await expect(page.getByRole("img", { name: "Value vs invested" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Portfolio" })).toHaveAttribute("aria-current", "page");

  await page.getByRole("link", { name: "Demo Flexi Cap Fund - Direct Growth" }).click();
  await expect(page).toHaveURL(/\/portfolio\/INF0DEMO0002$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Demo Flexi Cap Fund");
  await expect(page.getByText("91827364/52").first()).toBeVisible();
  await expect(page.getByRole("cell", { name: "SIP" })).toBeVisible();
});
