import { createHash } from "node:crypto";

import { test, expect, type APIRequestContext, type Page } from "@playwright/test";

/**
 * R03 (F03) — deployed smoke procedure.
 *
 * This spec answers one question the HTML-route smoke cannot: does the live
 * host deliver the published pack as stored bytes, and does the explorer
 * hydrate real observed rows from it? A static HTML 200 proves neither, and a
 * CDN can serve the pages correctly while transport-encoding the payloads.
 *
 * It is **skipped unless `DEPLOYED_ORIGIN` is set**, so a normal local run never
 * contacts a remote host. The post-deploy job in `.github/workflows/deploy.yml`
 * sets it to the deployed Pages URL. Running it against production by hand is an
 * approved action (spec §6), not part of any default command:
 *
 *   # locally, against a locally served artifact (no remote host involved)
 *   bun run build:pages
 *   bun run serve:pages &
 *   DEPLOYED_ORIGIN=http://127.0.0.1:4402/egg-n-bacon-housing/ \
 *     bunx playwright test tests/e2e/deployed-smoke.spec.ts
 *
 * Failures are tagged so an operator can tell them apart:
 *   [NETWORK]  the origin never answered within the bounded retries
 *   [HTML]     a 200 came back but it was not the JSON artifact (an SPA/host
 *              fallback or a login page, not the pack)
 *   [TRANSPORT] the payload was transport-decoded (Content-Encoding present)
 *   [SIZE]     the delivered length is not the manifest's
 *   [DIGEST]   the delivered sha256 is not the manifest's
 *   [HYDRATION] the page loaded but no observed rows were rendered from it
 */

const DEPLOYED_ORIGIN = process.env.DEPLOYED_ORIGIN ?? "";

/** Bounded network retries: a fresh deploy can 404/5xx while the CDN catches up. */
const ATTEMPTS = 4;
const BACKOFF_MS = 750;

test.skip(
  !DEPLOYED_ORIGIN,
  "Set DEPLOYED_ORIGIN to smoke-test a deployed origin (production requires approval).",
);

type ManifestAsset = { role: string; path: string; bytes: number; sha256: string };
type V2Manifest = { assets: ManifestAsset[]; generation: string };

/** The deployed URL with a trailing slash (the Pages base lives in its path). */
function deployedBase(): string {
  const url = new URL(DEPLOYED_ORIGIN);
  return url.pathname.endsWith("/") ? url.href : `${url.href}/`;
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * GET with a bounded number of attempts. 4xx responses other than 404/429 are
 * not retried: a missing artifact will not appear by waiting.
 */
async function getWithRetry(
  request: APIRequestContext,
  url: string,
): Promise<Awaited<ReturnType<APIRequestContext["get"]>>> {
  let lastFailure = "no attempt made";
  for (let attempt = 1; attempt <= ATTEMPTS; attempt += 1) {
    try {
      const response = await request.get(url, {
        timeout: 20_000,
        headers: { "cache-control": "no-cache" },
      });
      if (response.status() === 200) return response;
      lastFailure = `HTTP ${response.status()}`;
      const retryable =
        response.status() >= 500 ||
        response.status() === 404 ||
        response.status() === 429;
      if (!retryable) break;
    } catch (error) {
      lastFailure = error instanceof Error ? error.message : String(error);
    }
    if (attempt < ATTEMPTS) await wait(BACKOFF_MS * 2 ** (attempt - 1));
  }
  throw new Error(
    `[NETWORK] ${url} did not return 200 within ${ATTEMPTS} bounded attempts: ${lastFailure}`,
  );
}

function sha256Hex(bytes: Buffer): string {
  return createHash("sha256").update(bytes).digest("hex");
}

test.describe("deployed pack delivery", () => {
  test("serves the manifest and pack payloads as stored bytes", async ({
    request,
  }) => {
    const base = deployedBase();

    const manifestResponse = await getWithRetry(
      request,
      `${base}data/dashboard-release-v2.json`,
    );
    expect(
      manifestResponse.headers()["content-type"] ?? "",
      `[HTML] ${base}data/dashboard-release-v2.json did not return JSON`,
    ).toContain("json");
    const manifest = (await manifestResponse.json()) as V2Manifest;
    expect(manifest.generation).toMatch(/^[0-9a-f]{64}$/);

    const checked: string[] = [];
    for (const asset of manifest.assets) {
      // The explorer verifies these two eagerly; the history payload is what a
      // fieldnote lazily verifies. Together they cover both pack paths.
      if (!["periods", "summary", "area-monthly-hdb"].includes(asset.role)) {
        continue;
      }
      const url = `${base}data/${asset.path}`;
      const response = await getWithRetry(request, url);

      const encoding = response.headers()["content-encoding"];
      expect(
        encoding ?? "absent",
        `[TRANSPORT] ${asset.path} was transport-decoded (content-encoding: ${encoding}); the host must serve it as opaque application/gzip`,
      ).toBe("absent");
      expect(
        response.headers()["content-type"] ?? "",
        `[TRANSPORT] ${asset.path} is not served as gzip bytes`,
      ).toContain("gzip");

      const body = await response.body();
      expect(
        body.byteLength,
        `[SIZE] ${asset.path}: delivered ${body.byteLength} bytes, manifest pins ${asset.bytes}`,
      ).toBe(asset.bytes);
      expect(
        sha256Hex(body),
        `[DIGEST] ${asset.path}: delivered sha256 does not match the manifest`,
      ).toBe(asset.sha256);
      checked.push(asset.role);
    }

    expect(checked).toContain("periods");
    expect(checked).toContain("summary");
  });

  test("hydrates the explorer from the pack, not from static HTML", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(String(error)));

    await page.goto(`${deployedBase()}explore/`);

    // This sentence is rendered only after the client fetched the manifest and
    // hashed the payloads, so it cannot appear on a static-HTML-only success.
    await expect(
      page.getByText(
        /The manifest, payload sizes and sha256 digests were checked/,
      ),
      "[HYDRATION] the explorer never confirmed the verified pack",
    ).toBeVisible({ timeout: 45_000 });

    const rows = page
      .getByRole("list", { name: "Planning areas" })
      .getByRole("listitem");
    const count = await rows.count();
    // One page of results (`PAGE_SIZE = 12` in ExplorerList.tsx).
    expect(
      count,
      `[HYDRATION] no planning-area rows rendered (found ${count})`,
    ).toBeGreaterThanOrEqual(10);
    await expect(rows.first()).toContainText(/S\$/);

    expect(pageErrors).toEqual([]);
  });

  test("serves ordinary JavaScript and stylesheets", async ({ page }: { page: Page }) => {
    const failed: string[] = [];
    const loaded: string[] = [];
    page.on("response", (response) => {
      const origin = new URL(DEPLOYED_ORIGIN).origin;
      if (!response.url().startsWith(origin)) return;
      const type = response.request().resourceType();
      if (type !== "script" && type !== "stylesheet") return;
      if (response.status() >= 400) failed.push(`${response.status()} ${response.url()}`);
      else loaded.push(response.url());
    });

    await page.goto(deployedBase());
    await page.waitForLoadState("load");
    expect(failed).toEqual([]);
    expect(loaded.length).toBeGreaterThan(0);
  });
});
