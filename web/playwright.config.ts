import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.E2E_PORT ?? 3100);

/**
 * `ui` tests mock the backend at the BFF boundary (/api/backend/*) with scripted SSE streams:
 * deterministic, no models, run in CI. `live` tests (E2E_LIVE=1) drive the real stack.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: process.env.E2E_LIVE ? 240_000 : 30_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${PORT}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `npm run start -- -p ${PORT}`,
    url: `http://localhost:${PORT}/login`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    env: { FINPILOT_API_URL: process.env.FINPILOT_API_URL ?? "http://localhost:8001" },
  },
});
