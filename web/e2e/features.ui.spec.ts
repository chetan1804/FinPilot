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

test("tax page shows harvesting room, capital gains by year and locked ELSS units", async ({ page, backend }) => {
  const gains = (fy: string) => ({
    fy, slab_rate_pct: "30", stcg_equity: fy === "2025-26" ? "2085" : "0", ltcg_equity: fy === "2025-26" ? "70" : "0",
    stcg_slab: "0", ltcg_other: "0", st_losses: "0", lt_losses: "0", ltcg_exemption: "125000",
    exemption_used: fy === "2025-26" ? "70" : "0", exemption_left: "125000", taxable: [],
    estimated_tax: fy === "2025-26" ? "417" : "0",
    realised: fy === "2025-26"
      ? [{ scheme_name: "Demo Small Cap Fund - Direct Growth (synthetic)", tax_class: "equity", bought_on: "2024-05-07",
           sold_on: "2025-09-15", units: "120.5", cost: "3000", proceeds: "5085", gain: "2085", term: "short", rate: "20%" }]
      : [],
    schedule_112a: fy === "2025-26"
      ? [{ isin: "INF0DEMO0002", scheme_name: "Demo Flexi Cap Fund - Direct Growth (synthetic)", units: "10", sale_value: "1570",
           actual_cost: "1500", fmv_2018: null, cost: "1500", gain: "70" }]
      : [],
    periods: ["Up to 15 Jun", "16 Jun to 15 Sep", "16 Sep to 15 Dec", "16 Dec to 15 Mar", "16 Mar to 31 Mar"].map((label, i) => ({
      label, stcg_equity: fy === "2025-26" && i === 2 ? "2085" : "0", ltcg_equity: fy === "2025-26" && i === 2 ? "70" : "0", stcg_slab: "0", ltcg_other: "0",
    })),
    available_years: ["2026-27", "2025-26"],
    notes: ["estimate before surcharge and 4% cess; slab-rate gains use the slab rate given"],
  });
  let calls = 0;
  backend.json.set("GET /portfolio/capital-gains", () => gains(calls++ === 0 ? "2026-27" : "2025-26"));
  backend.json.set("GET /portfolio/tax-harvest", {
    fy: "2026-27", as_of: "2026-12-10", ltcg_exemption: "125000", realised_ltcg: "0", room: "125000",
    steps: [{ scheme_name: "Demo Flexi Cap Fund - Direct Growth (synthetic)", units: "1501.676", amount: "186791", gain: "56791" }],
    total_gain: "56791", tax_avoided: "7099",
    unrealised: [
      { scheme_name: "Demo ELSS Tax Saver Fund - Direct Growth (synthetic)", tax_class: "equity", value: "177173",
        lt_value: "122723", lt_gain: "22723", st_value: "54450", st_gain: "4450", locked_value: "177173",
        unlocks_on: "2026-12-15", next_long_term_on: "2026-12-16", next_long_term_gain: "4450" },
      { scheme_name: "Demo Short Duration Fund - Direct Growth (synthetic)", tax_class: "debt", value: "54439",
        lt_value: "0", lt_gain: "0", st_value: "54439", st_gain: "4439", locked_value: "0", unlocks_on: null,
        next_long_term_on: null, next_long_term_gain: null },
    ],
    notes: ["ELSS units are locked in for 3 years from each purchase and are left out until then"],
  });

  await page.goto("/tax");
  await expect(page.getByRole("link", { name: "Tax" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("₹56,791").first()).toBeVisible();
  await expect(page.getByText("₹7,099")).toBeVisible();
  await expect(page.getByText("1,501.676")).toBeVisible();
  await expect(page.getByText(/₹1,77,173 locked/)).toBeVisible();
  await expect(page.getByText("taxed at slab")).toBeVisible();
  await expect(page.getByText("No fund sales in FY 2026-27.")).toBeVisible();

  await page.getByLabel("Financial year").selectOption("2025-26");
  await expect(page.getByText("₹417")).toBeVisible();
  await expect(page.getByRole("cell", { name: "20%" })).toBeVisible();

  // ITR layout and the CSV download for the chosen year (ADR-0026)
  await expect(page.getByRole("link", { name: "Download CSV" })).toHaveAttribute("href", "/api/backend/portfolio/capital-gains.csv?fy=2025-26");
  await expect(page.getByRole("cell", { name: "16 Sep to 15 Dec" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "₹1,570" })).toBeVisible();
});

test("tax saver shows 80C room and the regimes, and edits deductions", async ({ page, backend }) => {
  const regime = (r: "old" | "new", tax: string, deductions: string) => ({
    regime: r, gross_income: "1742181", standard_deduction: r === "old" ? "50000" : "75000", deductions,
    taxable: "1600000", rebate: "0", cess: "0", tax, marginal_rate_pct: "30",
  });
  const status = (ruledOut: boolean) => {
    const lic = { id: null, key: "txn:lic", section: "80C", label: "Life insurance premium", amount: "23560", on: "2026-06-25",
                  source: "bank", evidence: "LIC PREMIUM 4455" };
    const epf = { id: "e1", key: null, section: "80C", label: "EPF", amount: "86400", on: null, source: "manual", evidence: null };
    const used = ruledOut ? "86400" : "109960";
    return {
      fy: "2026-27", as_of: "2026-12-10", days_left: 111, salary: "1740000", salary_source: "estimated",
      salary_monthly_credit: "145000", other_income: "2181", parents_senior: false,
      items: ruledOut ? [epf] : [lic, epf], excluded: ruledOut ? [lic] : [],
      sections: [{ section: "80C", label: "80C", claimed: used, limit: "150000", allowed: used, left: String(150000 - Number(used)) }],
      used_80c: used, left_80c: String(150000 - Number(used)),
      comparison: { old: regime("old", "305323", "88581"), new: regime("new", "138773", "0"), better: "new", saving: "166550", breakeven_deductions: null },
      notes: ["FY 2026-27 uses the FY 2025-26 rules; Budget 2026 changes aren't modelled"],
    };
  };
  backend.json.set("GET /tax-saver", status(false));
  backend.json.set("POST /tax-saver/exclusions", () => {
    backend.json.set("GET /tax-saver", status(true));
    return status(true);
  });
  backend.json.set("POST /tax-saver/entries", { id: "e2" });
  backend.json.set("PUT /tax-saver/profile", { ...status(true), salary_source: "entered", salary: "1800000" });

  await page.goto("/tax");
  await expect(page.getByText("₹1,09,960").first()).toBeVisible();
  await expect(page.getByText("₹1,66,550")).toBeVisible();
  await expect(page.getByText("costs less")).toBeVisible();
  await expect(page.getByText(/Salary estimated from take-home credits/)).toBeVisible();
  await expect(page.getByText("Budget 2026 changes aren't modelled.")).toBeVisible();

  await page.getByRole("button", { name: "Not a deduction: Life insurance premium" }).click();
  await expect(page.getByText("Ruled out:")).toBeVisible();
  await expect(page.getByText("80C: ₹86,400")).toBeVisible();
  expect(backend.requests.find((r) => r.path === "/tax-saver/exclusions")?.body).toEqual({
    fy: "2026-27", key: "txn:lic", label: "Life insurance premium",
  });

  await page.getByLabel("What it is").fill("Home loan principal");
  await page.getByLabel("Amount").fill("40000");
  await page.getByRole("button", { name: "Add" }).click();
  await expect.poll(() => backend.requests.find((r) => r.path === "/tax-saver/entries")?.body).toEqual({
    fy: "2026-27", section: "80C", label: "Home loan principal", amount: 40000,
  });

  await page.getByLabel("Gross salary").fill("1800000");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText(/Salary estimated/)).toHaveCount(0);
  expect(backend.requests.find((r) => r.method === "PUT")?.body).toEqual({ fy: "2026-27", annual_salary: 1800000, parents_senior: false });
});

test("net worth shows totals, trend and allocation, and adds a loan", async ({ page, backend }) => {
  const line = (o: Record<string, unknown>) => ({
    id: "i1", side: "asset", kind: "fd", kind_label: "Fixed deposit", name: "SBI FD", asset_class: "debt", value: "322495",
    entered: "300000", as_of: "2025-11-30", rate_pct: "7.10", emi: null, account_id: null, method: "", months_left: null, ...o,
  });
  const status = (withLoan: boolean) => ({
    as_of: "2026-12-10", net_worth: withLoan ? "-2875000" : "1125420", assets: "1125420", liabilities: withLoan ? "4000420" : "0",
    mutual_funds: "802925", change_12m: "326545", change_12m_pct: "40.9", debt_to_assets_pct: withLoan ? "355.5" : null,
    monthly_emi: withLoan ? "36000" : "0",
    lines: [
      line({ id: null, kind: "mutual_funds", kind_label: "Mutual funds", name: "6 fund(s)", asset_class: null, value: "802925", entered: null, as_of: "2026-12-09", rate_pct: null }),
      line({}),
      ...(withLoan ? [line({ id: "i2", side: "liability", kind: "home_loan", kind_label: "Home loan", name: "Home loan", asset_class: null,
                             value: "4000000", entered: "4000000", as_of: "2026-12-10", rate_pct: "8.75", emi: "36000", months_left: 229 })] : []),
    ],
    allocation: [
      { key: "debt", label: "Debt", value: "622495", pct: "55.3" },
      { key: "equity", label: "Equity", value: "502925", pct: "44.7" },
    ],
    trend: [
      { month: "2025-12", assets: "798875", liabilities: "0", net_worth: "798875" },
      { month: "2026-11", assets: "1120000", liabilities: "0", net_worth: "1120000" },
      { month: "2026-12", assets: "1125420", liabilities: "0", net_worth: "1125420" },
    ],
    notes: ["mutual funds use the latest NAV stored; other items are valued from the amount and date you gave"],
  });
  backend.json.set("GET /net-worth", status(false));
  backend.json.set("GET /accounts", [{ id: "a1", name: "HDFC Savings" }]);
  backend.json.set("POST /net-worth/items", () => {
    backend.json.set("GET /net-worth", status(true));
    return status(true).lines[2];
  });

  await page.goto("/net-worth");
  await expect(page.getByRole("link", { name: "Net worth" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("₹11,25,420").first()).toBeVisible();
  await expect(page.getByText("+₹3,26,545")).toBeVisible();
  await expect(page.getByText("7.1% a year · ₹3,00,000 on 30 Nov 2025")).toBeVisible();
  await expect(page.getByText("Debt", { exact: true })).toBeVisible();
  await expect(page.getByText("No loans recorded. Nice.")).toBeVisible();

  await page.getByRole("button", { name: "Add loan" }).click();
  const form = page.getByRole("form", { name: "Add liability" });
  await form.getByLabel("Name").fill("Home loan");
  await form.getByLabel("Outstanding").fill("4000000");
  await form.getByLabel("Interest rate").fill("8.75");
  await form.getByLabel("EMI", { exact: true }).fill("36000");
  await form.getByLabel("EMI day").fill("5");
  await form.getByRole("button", { name: "Add" }).click();
  await expect(page.getByText("229 EMIs left", { exact: false })).toBeVisible();
  expect(backend.requests.find((r) => r.path === "/net-worth/items")?.body).toEqual({
    side: "liability", kind: "home_loan", name: "Home loan", amount: 4000000, as_of: null, rate_pct: 8.75, emi: 36000, emi_day: 5, account_id: null,
  });
});

test("portfolio health check shows findings, overlap, stock exposure and fund costs", async ({ page, backend }) => {
  backend.json.set("GET /portfolio/health", {
    as_of: "2026-12-10", funds_count: 5, value: "347595", weighted_ter_pct: "0.91", ter_coverage_pct: "100.0", annual_cost: "3163",
    regular_extra_per_year: "1403", holdings_coverage_pct: "100.0",
    findings: [
      { kind: "regular_plan", severity: "warn", title: "Regular plan: Demo Mid Cap Fund", amount: "1403",
        detail: "The direct plan of the same fund charges 1.05% a year less (0.60% vs 1.65%). Moving units across is a redemption: capital gains tax and any exit load apply." },
      { kind: "overlap", severity: "info", title: "Demo Flexi Cap Fund and Demo Large Cap Index Fund overlap 35.5%", amount: null,
        detail: "They hold 6 of the same companies among their disclosed top holdings." },
    ],
    direct_savings: [{ scheme_name: "Demo Mid Cap Fund - Regular Growth (synthetic)", direct_scheme_name: "Demo Mid Cap Fund - Direct Growth (synthetic)",
      value: "133603", regular_ter_pct: "1.65", direct_ter_pct: "0.60", cost_per_year: "1403", horizon_years: 10, assumed_return_pct: "12.0", horizon_difference: "35536" }],
    overlaps: [{ fund_a: "Demo Flexi Cap Fund - Direct Growth (synthetic)", fund_b: "Demo Large Cap Index Fund - Direct Growth (synthetic)", pct: "35.5", common: 6 }],
    top_exposures: [{ holding: "Aster Bank Ltd (synthetic)", sector: "Financials", value: "19577", pct: "6.10", funds: 3 }],
    sectors: [{ sector: "Financials", value: "40000", pct: "30.0" }],
    costs: [{ scheme_name: "Demo Mid Cap Fund - Regular Growth (synthetic)", plan: "regular", value: "133603", expense_ratio_pct: "1.65", cost_per_year: "2205" }],
    notes: ["facts about your funds, not advice: switching a fund is a sale with tax and exit loads to weigh"],
  });

  await page.goto("/portfolio/health");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Portfolio health check");
  await expect(page.getByText("₹1,403/yr")).toBeVisible();
  await expect(page.getByText("Regular plan: Demo Mid Cap Fund")).toBeVisible();
  await expect(page.getByText("Demo Flexi Cap Fund & Demo Large Cap Index Fund", { exact: false })).toBeVisible();
  await expect(page.getByRole("cell", { name: /Aster Bank Ltd/ })).toBeVisible();
  await expect(page.getByText("₹35,536").first()).toBeVisible();
  await expect(page.getByText("Moving across is a sale", { exact: false })).toBeVisible();
  await expect(page.getByText("(synthetic)")).toHaveCount(0);
});

test("goal planner shows each goal's SIP gap, saves a plan and runs the calculator", async ({ page, backend }) => {
  const goal = {
    id: "g1", name: "House down payment", target_amount: "700000", target_date: "2031-11-01", saved_amount: "0",
    funds_value: "270202", corpus: "270202", monthly_sip: "7000", inflation_pct: "6.00", expected_return_pct: "10.00", step_up_pct: "0.00",
    months_left: 58, target_future: "927705", projected: "941953", required_sip: "6806", extra_sip: "0", progress_pct: "101.5", funded_pct: "38.6",
    status: "on_track", reach_date: "2031-09-10",
    linked_funds: [{ isin: "INF0DEMO0001", scheme_name: "Demo Large Cap Index Fund - Direct Growth (synthetic)", value: "215763", monthly_sip: "5000" }],
  };
  const college = { ...goal, id: "g2", name: "Daughter's college", status: "behind", target_future: "6215191", projected: "4917972", progress_pct: "79.1",
    required_sip: "10793", extra_sip: "2793", monthly_sip: "8000", reach_date: "2041-06-10", linked_funds: [] };
  backend.json.set("GET /goals/plan", {
    as_of: "2026-12-12", goals: [college, goal], total_required_sip: "17599", total_current_sip: "15000", total_extra_sip: "2793",
    unlinked_sips: [{ isin: "INF0DEMO0006", scheme_name: "Demo ELSS Tax Saver Fund - Direct Growth (synthetic)", amount: "1500" }], unlinked_value: "177173",
    notes: ["an illustration under the stated return, inflation and step-up, not a forecast"],
  });
  backend.json.set("GET /portfolio", { holdings: [{ isin: "INF0DEMO0001", scheme_name: "Demo Large Cap Index Fund - Direct Growth (synthetic)", current_value: "215763" }] });
  backend.json.set("PUT /goals/g2/plan", { ...college, step_up_pct: "10.00" });
  backend.json.set("POST /goals/plan/calculate", { months: 180, target_today: "5000000", target_future: "11982791", required_sip: "14619",
    required_sip_no_step_up: "25416", last_year_sip: "55514", total_invested: "5573637", step_up_pct: "10" });

  await page.goto("/goals");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Goal planner");
  await expect(page.getByText("₹17,599")).toBeVisible();
  await expect(page.getByText("₹2,793/mo")).toBeVisible();
  await expect(page.getByText("on track", { exact: true })).toBeVisible();
  await expect(page.getByText("Demo Large Cap Index Fund · ₹2,15,763")).toBeVisible();
  await expect(page.getByText("SIPs not linked to a goal")).toBeVisible();

  await page.getByRole("button", { name: "Edit plan for Daughter's college" }).click();
  const form = page.getByRole("form", { name: "Plan for Daughter's college" });
  await form.getByLabel("Raise SIP every year by %").fill("10");
  await form.getByLabel("Demo Large Cap Index Fund").check();
  await expect(form.getByText("(now in House down payment)")).toBeVisible();
  const put = page.waitForRequest((r) => r.url().includes("/goals/g2/plan") && r.method() === "PUT");
  await form.getByRole("button", { name: "Save plan" }).click();
  const body = (await put).postDataJSON();
  expect(body.step_up_pct).toBe(10);
  expect(body.isins).toEqual(["INF0DEMO0001"]);

  await page.getByRole("button", { name: "Calculate" }).click();
  await expect(page.getByText("₹14,619")).toBeVisible();
  await expect(page.getByText("(synthetic)")).toHaveCount(0);
});

test("retirement planner shows the corpus gap, tries another age and saves the plan", async ({ page, backend }) => {
  const plan = { birth_year: 1992, retire_age: 58, life_expectancy: 85, monthly_expenses: null, inflation_pct: "6.00", pre_return_pct: "12.00",
    post_return_pct: "7.00", step_up_pct: "5.00", monthly_contribution: "9600.00", isins: ["INF0DEMO0006"] };
  const base = {
    as_of: "2026-12-12", status: "behind", age: 34, retire_age: 58, life_expectancy: 85, years_to_retire: 24, monthly_expenses: "82779", expenses_source: "spending",
    expenses_at_retirement: "335167", corpus_needed: "95959171", corpus_today: "1289600", corpus_future: "9462804", monthly_sip: "9600", projected: "30194728",
    required_sip: "40052", extra_sip: "30452", progress_pct: "31.5", lasts_until_age: "66.2", inflation_pct: "6.00", pre_return_pct: "12.00", post_return_pct: "7.00",
    step_up_pct: "5.00", plan,
    sources: [
      { kind: "epf", name: "EPF balance", value: "661761", rate_pct: "8.25" },
      { kind: "fund", name: "Demo ELSS Tax Saver Fund - Direct Growth (synthetic)", value: "177173", rate_pct: "12.00" },
    ],
    options: [
      { retire_age: 53, corpus_needed: "83103372", projected: "1", required_sip: "69973", status: "behind" },
      { retire_age: 58, corpus_needed: "95959171", projected: "1", required_sip: "40052", status: "behind" },
      { retire_age: 63, corpus_needed: "107023458", projected: "1", required_sip: "22596", status: "behind" },
    ],
    notes: ["an illustration under the stated inflation and returns, not a forecast"],
  };
  backend.json.set("GET /retirement", base);
  backend.json.set("GET /portfolio", { holdings: [{ isin: "INF0DEMO0006", scheme_name: "Demo ELSS Tax Saver Fund - Direct Growth (synthetic)", current_value: "177173" }] });
  backend.json.set("GET /goals/plan", { goals: [] });
  backend.json.set("PUT /retirement", { ...base, retire_age: 60 });

  await page.goto("/retirement");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Retirement planner");
  await expect(page.getByText("₹9.60 Cr")).toBeVisible();
  await expect(page.getByText("age 66")).toBeVisible();
  await expect(page.getByText("₹30,452 more")).toBeVisible();
  await expect(page.getByText("Demo ELSS Tax Saver Fund").first()).toBeVisible();

  const tried = page.waitForRequest((r) => r.url().includes("/retirement?retire_age=63"));
  await page.getByRole("button", { name: /Retire at 63/ }).click();
  await tried;

  await page.getByRole("button", { name: "Edit retirement plan" }).click();
  const form = page.getByRole("form", { name: "Retirement plan" });
  await form.getByLabel("Retire at age").fill("60");
  const put = page.waitForRequest((r) => r.url().endsWith("/retirement") && r.method() === "PUT");
  await form.getByRole("button", { name: "Save plan" }).click();
  const body = (await put).postDataJSON();
  expect(body.retire_age).toBe(60);
  expect(body.monthly_expenses).toBeNull();
  expect(body.isins).toEqual(["INF0DEMO0006"]);
  await expect(page.getByText("(synthetic)")).toHaveCount(0);
});

test("upcoming payments lists dues by date, warns on a low balance and switches the window", async ({ page, backend }) => {
  const due = (date: string, kind: string, name: string, amount: string | null, status = "upcoming", detail: string | null = null) => ({
    date, kind, name, amount, source: "bank", status, detail,
  });
  const base = {
    as_of: "2026-12-10", days: 30, data_through: "2026-11-28",
    items: [
      due("2026-12-05", "subscription", "Netflix", "799", "not_imported"),
      due("2026-12-12", "subscription", "Spotify", "119"),
      due("2026-12-15", "tax", "Advance tax, 3rd instalment", null, "upcoming", "75% of the year's tax not covered by TDS"),
      due("2027-01-05", "emi", "Car loan", "11500"),
    ],
    due_7d: "119", due_window: "11619", not_imported_total: "799",
    by_kind: [{ kind: "emi", label: "Loan EMIs", total: "11500", count: 1 }, { kind: "subscription", label: "Subscriptions", total: "119", count: 1 }],
    weeks: [{ start: "2026-12-10", total: "119", count: 1 }],
    bank_balance: "100", after_window: "-11519", low_balance: true,
    notes: ["Income such as salary isn't counted in the balance check."],
  };
  const week = { ...base, days: 7, items: base.items.slice(0, 2), due_window: "119", low_balance: false };
  backend.json.set("GET /upcoming", base);

  await page.goto("/upcoming");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Upcoming payments");
  const warning = page.getByRole("alert").filter({ hasText: "bank balance" });
  await expect(warning).toContainText("below the ₹119 due in the next 7 days");
  const list = page.getByRole("list", { name: "Upcoming payments" });
  await expect(list.getByText("Car loan")).toBeVisible();
  await expect(list.getByText("75% of the year's tax not covered by TDS")).toBeVisible();
  await expect(list.getByText("Netflix")).toHaveCount(0);
  await expect(page.getByRole("list", { name: "Not imported yet" }).getByText(/Netflix/)).toBeVisible();
  await expect(page.getByText("-₹11,519")).toBeVisible();

  backend.json.set("GET /upcoming", week);
  const asked = page.waitForRequest((r) => r.url().includes("/upcoming?days=7"));
  await page.getByRole("button", { name: "7 days" }).click();
  await asked;
  await expect(page.getByRole("button", { name: "7 days" })).toHaveAttribute("aria-pressed", "true");
  await expect(list.getByText("Car loan")).toHaveCount(0);
  await expect(warning).toHaveCount(0);
});

test("insurance check shows the cover gap and adds a premium found in the bank", async ({ page, backend }) => {
  const term = { id: "p1", kind: "term", name: "Demo Life Term Plan (synthetic)", cover: "10000000", premium: "1150", frequency: "monthly", next_due: "2027-01-09", employer: false, yearly_premium: "13800" };
  const base = {
    as_of: "2026-12-10",
    profile: { annual_income: null, dependents: 2, income_multiple: 10, health_target: "1000000" },
    income: "1740000", income_source: "estimated", policies: [term],
    life: { status: "short", need: "14827523", income_part: "17400000", loans: "317514", savings: "2889991", have: "10000000", gap: "4827523", share_pct: "67.4" },
    health: { status: "none", target: "1000000", personal: "0", employer: "0", gap: "1000000" },
    yearly_premiums: "13800", premiums_pct_income: "0.8",
    suggestions: [{ kind: "life", name: "LIC Premium", premium: "23560", last_paid: "2026-03-25", times: 1 }],
    notes: ["Income is estimated from salary credits; enter it for accuracy."],
  };
  backend.json.set("GET /insurance", base);
  backend.json.set("POST /insurance/policies", { ...term, id: "p2", kind: "life", name: "LIC Premium", cover: "500000", premium: "23560", frequency: "yearly", yearly_premium: "23560" });

  await page.goto("/insurance");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Insurance check");
  await expect(page.getByText("₹1.00 Cr", { exact: true })).toBeVisible();
  await expect(page.getByText("₹48,27,523 more cover would close the gap.")).toBeVisible();
  const how = page.getByRole("definition").filter({ hasText: "₹1,48,27,523" });
  await expect(how).toBeVisible();
  await expect(page.getByText("No cover", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Add LIC Premium" }).click();
  const form = page.getByRole("form", { name: "Add policy" });
  await expect(form.getByLabel("Name")).toHaveValue("LIC Premium");
  await expect(form.getByLabel("Premium", { exact: true })).toHaveValue("23560");
  await form.getByLabel("Cover").fill("500000");
  const post = page.waitForRequest((r) => r.url().endsWith("/insurance/policies") && r.method() === "POST");
  await form.getByRole("button", { name: "Add" }).click();
  expect((await post).postDataJSON()).toEqual({ kind: "life", name: "LIC Premium", cover: 500000, premium: 23560, frequency: "yearly", next_due: null, employer: false });

  await page.getByRole("button", { name: "Edit details" }).click();
  const details = page.getByRole("form", { name: "Insurance details" });
  await details.getByLabel("Dependents").fill("3");
  backend.json.set("PUT /insurance/profile", base);
  const put = page.waitForRequest((r) => r.url().endsWith("/insurance/profile") && r.method() === "PUT");
  await details.getByRole("button", { name: "Save details" }).click();
  expect((await put).postDataJSON()).toEqual({ annual_income: null, dependents: 3, income_multiple: 10, health_target: 1000000 });
});

test("emergency fund shows months covered by tier and switches the target", async ({ page, backend }) => {
  const check = (months: number) => ({
    as_of: "2026-12-10", status: months <= 6 ? "enough" : "partial", monthly_expenses: "80000", monthly_emis: "14000", monthly_need: "94000",
    target_months: months, target_source: months === 9 ? "dependents" : "chosen", target: String(94000 * months),
    have: "735000", months_covered: "7.8", gap: months <= 6 ? "0" : String(94000 * months - 735000), surplus: months <= 6 ? String(735000 - 94000 * months) : "0",
    tiers: [
      { tier: "instant", label: "Bank balance (today)", value: "435000" },
      { tier: "days", label: "Liquid and short-term debt funds (1 to 2 days)", value: "0" },
      { tier: "fd", label: "Fixed deposits (break early, small penalty)", value: "300000" },
    ],
    sources: [{ tier: "instant", name: "HDFC Savings", value: "435000" }, { tier: "fd", name: "SBI fixed deposit", value: "300000" }],
    not_counted: "2500000", notes: ["Breaking an FD early usually costs 0.5 to 1% of interest."],
  });
  backend.json.set("GET /emergency-fund", check(9));

  await page.goto("/emergency-fund");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Emergency fund");
  await expect(page.getByRole("link", { name: "Emergency fund" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("7.8", { exact: true })).toBeVisible();
  await expect(page.getByText("Target: 9 months, because someone relies on your income")).toBeVisible();
  await expect(page.getByText("Building", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "9 months" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("list", { name: "Counted accounts" }).getByText("SBI fixed deposit")).toBeVisible();

  backend.json.set("GET /emergency-fund", check(6));
  const req = page.waitForRequest((r) => r.url().includes("/emergency-fund?months=6"));
  await page.getByRole("button", { name: "6 months" }).click();
  await req;
  await expect(page.getByText("Enough", { exact: true })).toBeVisible();
  await expect(page.getByText("Above target")).toBeVisible();
});

test("family view adds up shared summaries and shares and stops sharing by email", async ({ page, backend }) => {
  const member = (name: string, me: boolean, net: string) => ({
    name, is_me: me, share_id: me ? null : "s1", net_worth: net, assets: net, liabilities: "0", funds_value: "500000",
    funds_invested: "400000", funds_gain: "100000", xirr_pct: me ? "14.2" : null, monthly_emis: "0", emergency_months: me ? "7.8" : null, emergency_status: "partial",
  });
  const rohan = { id: "s1", name: "Rohan (demo)", email: "rohan@finpilot.dev", since: "2026-12-01" };
  const base = {
    as_of: "2026-12-10",
    members: [member("Asha (demo)", true, "3000000"), member("Rohan (demo)", false, "900000")],
    combined: { net_worth: "3900000", assets: "4400000", liabilities: "500000", funds_value: "1000000", monthly_emis: "14000" },
    shared_with_me: [rohan], i_share_with: [], notes: ["Family members see totals only."],
  };
  backend.json.set("GET /family", base);

  await page.goto("/family");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Family");
  await expect(page.getByText("₹39.00 L", { exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Asha (demo) (you)" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "₹9,00,000" }).first()).toBeVisible();

  const shared = { ...base, i_share_with: [{ ...rohan, id: "s2" }] };
  backend.json.set("POST /family/shares", shared);
  const form = page.getByRole("form", { name: "Share my summary" });
  await form.getByLabel("Their email").fill(" rohan@finpilot.dev ");
  const post = page.waitForRequest((r) => r.url().endsWith("/family/shares") && r.method() === "POST");
  await form.getByRole("button", { name: "Share my summary" }).click();
  expect((await post).postDataJSON()).toEqual({ email: "rohan@finpilot.dev" });
  await expect(page.getByRole("list", { name: "You share with" }).getByText("Rohan (demo)")).toBeVisible();

  backend.json.set("DELETE /family/shares/s1", { ...shared, members: [base.members[0]], shared_with_me: [] });
  page.once("dialog", (d) => void d.accept());
  const del = page.waitForRequest((r) => r.url().endsWith("/family/shares/s1") && r.method() === "DELETE");
  await page.getByRole("button", { name: "Remove Rohan (demo)" }).click();
  await del;
  await expect(page.getByRole("cell", { name: "Rohan (demo)" })).toHaveCount(0);
});
