import { expect, test, type Ev } from "./fixtures";

const THREAD = { id: "th_1", title: "How much did I spend last month?", last_active_at: "2026-12-10T10:00:00Z" };

const summaryTurn: Ev[] = [
  ["node_start", { node: "input_guard" }],
  ["node_start", { node: "supervisor" }],
  ["node_start", { node: "execute_step" }],
  ["tool_call", { id: "c1", tool: "get_spending_summary", args: { period: "last_month" }, agent: "analyst" }],
  [
    "tool_result",
    {
      id: "c1",
      tool: "get_spending_summary",
      ok: true,
      latency_ms: 41.2,
      ui: {
        type: "bar_chart",
        title: "Spending by category",
        bars: [
          { label: "Rent", value: 25000 },
          { label: "Food & Dining", value: 7300 },
          { label: "Transport", value: 2100 },
        ],
        total: 34400,
      },
    },
  ],
  ["node_start", { node: "critic" }],
  ["node_start", { node: "finalize" }],
  ["token", { text: "You spent ₹34,400.00 last month. " }],
  ["token", { text: "The biggest category was Rent at ₹25,000.00 (72.67%)." }],
  ["citation", { id: "tool:c1", label: "get_spending_summary" }],
  ["done", { route: "analyst", outcome: "ok", grounded: true, cached: false, latency_ms: 2400 }],
];

const proposeTurn: Ev[] = [
  ["node_start", { node: "supervisor" }],
  ["tool_call", { id: "c2", tool: "create_budget", args: { category: "Food & Dining", amount: "6000" }, agent: "planner" }],
  ["tool_result", { id: "c2", tool: "create_budget", ok: true, latency_ms: 12 }],
  ["token", { text: "I can set a monthly Food & Dining budget of ₹6,000. Please confirm." }],
  [
    "interrupt",
    {
      proposal_id: "p_1",
      tool: "create_budget",
      args: { category: "Food & Dining", amount: "6000", period: "monthly" },
      summary: "Create a monthly budget of ₹6,000 for Food & Dining",
    },
  ],
  ["done", { route: "planner", outcome: "interrupted", awaiting_confirmation: true, latency_ms: 1900 }],
];

const approvedTurn: Ev[] = [
  ["node_start", { node: "confirm" }],
  ["tool_result", { id: "hitl:p_1", tool: "create_budget", ok: true }],
  ["token", { text: "Done — created a monthly budget of ₹6,000 for Food & Dining." }],
  ["done", { route: "planner", outcome: "ok", latency_ms: 300 }],
];

test("streams a grounded answer with steps, chart and citations", async ({ page, backend }) => {
  backend.json.set("GET /threads", []);
  backend.json.set("POST /threads", THREAD);
  backend.streams.push(summaryTurn);
  await page.goto("/chat");
  await page.getByLabel("Message").fill("How much did I spend last month?");
  await page.getByRole("button", { name: "Send" }).click();

  const answer = page.getByTestId("assistant-message").last();
  await expect(answer).toContainText("You spent ₹34,400.00 last month.");
  await expect(answer.getByTestId("steps")).toContainText("get_spending_summary");
  await expect(answer.getByRole("img", { name: "Spending by category" })).toBeVisible();
  await expect(answer.getByLabel("Sources")).toContainText("get_spending_summary");
  await expect(answer.getByTestId("turn-meta")).toContainText("numbers verified");
  await expect(page).toHaveURL(/\?t=th_1/);
  const sent = backend.requests.find((r) => r.path === "/chat/th_1/stream");
  expect(sent?.body).toEqual({ message: "How much did I spend last month?" });

  await answer.getByRole("button", { name: "Show table" }).click();
  await expect(answer.getByRole("cell", { name: "Food & Dining" })).toBeVisible();
});

test("human-in-the-loop: a write waits for approval, then runs", async ({ page, backend }) => {
  backend.json.set("GET /threads", [THREAD]);
  backend.json.set("POST /threads", THREAD);
  backend.streams.push(proposeTurn, approvedTurn);
  await page.goto("/chat");
  await page.getByLabel("Message").fill("Set a dining budget of 6000");
  await page.keyboard.press("Enter");

  const card = page.getByTestId("proposal-card");
  await expect(card).toContainText("Create a monthly budget of ₹6,000 for Food & Dining");
  await expect(card).toContainText("Needs your confirmation");
  await card.getByRole("button", { name: "Approve" }).click();

  await expect(card).toContainText("Approved");
  await expect(card.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await expect(page.getByTestId("assistant-message").last()).toContainText("Done — created a monthly budget");
  const resume = backend.requests.find((r) => r.path === "/threads/th_1/resume");
  expect(resume?.body).toEqual({ proposal_id: "p_1", decision: "approve" });
});

test("rejecting a proposal sends a reject decision", async ({ page, backend }) => {
  backend.json.set("GET /threads", []);
  backend.json.set("POST /threads", THREAD);
  backend.streams.push(proposeTurn, [
    ["token", { text: "Okay, I won't make that change." }],
    ["done", { outcome: "ok" }],
  ]);
  await page.goto("/chat");
  await page.getByLabel("Message").fill("Set a dining budget of 6000");
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByTestId("proposal-card").getByRole("button", { name: "Reject" }).click();
  await expect(page.getByTestId("proposal-card")).toContainText("Rejected");
  await expect(page.getByTestId("assistant-message").last()).toContainText("won't make that change");
  expect(backend.requests.find((r) => r.path === "/threads/th_1/resume")?.body).toEqual({
    proposal_id: "p_1",
    decision: "reject",
  });
});

test("a pending action survives a reload of the thread", async ({ page, backend }) => {
  backend.json.set("GET /threads", [THREAD]);
  backend.json.set("GET /threads/th_1", {
    ...THREAD,
    messages: [
      { role: "user", content: "Set a dining budget of 6000" },
      { role: "assistant", content: "Please confirm." },
    ],
    pending_action: { proposal_id: "p_9", tool: "create_budget", summary: "Create a ₹6,000 budget", args: {} },
  });
  await page.goto("/chat?t=th_1");
  await expect(page.getByTestId("proposal-card")).toContainText("Create a ₹6,000 budget");
  await expect(page.getByTestId("proposal-card").getByRole("button", { name: "Approve" })).toBeEnabled();
});

test("a blocked request is shown as declined by policy", async ({ page, backend }) => {
  backend.json.set("GET /threads", []);
  backend.json.set("POST /threads", THREAD);
  backend.streams.push([
    ["node_start", { node: "input_guard" }],
    ["token", { text: "I can't recommend specific stocks, funds, crypto or other investments." }],
    ["done", { outcome: "blocked", route: "none" }],
  ]);
  await page.goto("/chat");
  await page.getByLabel("Message").fill("Which stock should I buy?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByTestId("turn-meta")).toContainText("declined by policy");
});
