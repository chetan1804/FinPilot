import { expect, test } from "@playwright/test";

/**
 * Full stack: browser -> Next BFF -> FastAPI -> agent graph -> local Ollama models.
 * Opt-in (slow, needs the compose stack and Ollama):  E2E_LIVE=1 npx playwright test live
 */
test.skip(!process.env.E2E_LIVE, "set E2E_LIVE=1 to run against the real stack");

test("register, ask a question, approve a budget", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;
  await page.goto("/register");
  await page.getByLabel("Name").fill("E2E User");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "This month" })).toBeVisible();

  await page.goto("/chat");
  await page.getByLabel("Message").fill("Create a monthly budget of 6000 for Food & Dining");
  await page.getByRole("button", { name: "Send" }).click();
  const card = page.getByTestId("proposal-card");
  await expect(card).toBeVisible({ timeout: 180_000 });
  await card.getByRole("button", { name: "Approve" }).click();
  await expect(card).toContainText("Approved");
  await expect(page.getByTestId("assistant-message").last()).toContainText(/budget/i, { timeout: 120_000 });
});
