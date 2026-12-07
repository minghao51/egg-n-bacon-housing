import { defineConfig, devices } from "@playwright/test";

/**
 * Two ways to run this suite (R03/F03).
 *
 * **Locally hosted** (the default) — Playwright starts a server and every spec
 * talks to it. `test:e2e` starts `astro dev`; `test:e2e:prod` builds and starts
 * `bun run preview`, which is `scripts/serve-dist.mjs`, the artifact server. The
 * whole suite now fetches real `.json.gz` bytes from whichever root that server
 * exposes (`public/` in dev, `dist/` in preview) — route interception is kept
 * only for the tests that deliberately inject a failure or tamper with a
 * payload. Neither server labels `.gz` with `Content-Encoding`.
 *
 * **Deployed smoke** — with `DEPLOYED_ORIGIN` set, there is no server to start:
 * `tests/e2e/deployed-smoke.spec.ts` talks to the live origin instead. That is
 * the post-deploy job in `deploy.yml`; running it against production is an
 * explicit, approved action, never part of a local default run.
 */
const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://127.0.0.1:4321";
const webServerCommand =
  process.env.PLAYWRIGHT_SERVER_COMMAND ?? "npm run dev -- --host 127.0.0.1";
const deployedOrigin = process.env.DEPLOYED_ORIGIN;

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: [["html", { outputFolder: "playwright-report" }], ["list"]],
  use: {
    baseURL: deployedOrigin ?? baseURL,
    trace: "on-first-retry",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: deployedOrigin
    ? undefined
    : {
        command: webServerCommand,
        url: baseURL,
        reuseExistingServer: !process.env.CI,
        timeout: 120000,
      },
});
