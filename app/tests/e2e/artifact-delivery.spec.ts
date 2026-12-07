import { test, expect, type Page } from "@playwright/test";

/**
 * R03 (F03) — the published artifact is delivered as stored bytes.
 *
 * Nothing in this file intercepts a request. Every assertion therefore holds
 * against the bytes the server actually sends, from whichever root is mounted:
 * `public/` under `astro dev`, `dist/` under `bun run preview`
 * (`scripts/serve-dist.mjs`) and `dist/` under the Pages base. A server that
 * labels a `.json.gz` with `Content-Encoding: gzip`, a build whose payloads do
 * not match the manifest, or a 200-HTML fallback for a missing asset all fail
 * here rather than only in a browser someone happens to open.
 *
 * The transport contract itself: the app hashes the bytes it receives
 * (`src/utils/observed-pack-loader.ts`), so a `.gz` response must arrive as
 * `application/gzip` with no transport encoding. Size and sha256 are the
 * manifest's, not recomputed from anything else.
 */

const MANIFEST_PATH = "data/dashboard-release-v2.json";

/** Payloads the explorer verifies eagerly, plus one history payload. */
const SMOKE_ROLES = new Set(["periods", "summary", "area-monthly-hdb"]);

type ManifestAsset = { role: string; path: string; bytes: number; sha256: string };
type V2Manifest = { assets: ManifestAsset[]; generation: string };

type ServedBytes = {
  status: number;
  contentType: string | null;
  contentEncoding: string | null;
  contentLength: string | null;
  byteLength: number;
  sha256: string;
};

/**
 * The base URL with a trailing slash, read from the page that was actually
 * loaded so a Pages-prefixed mount is handled without a second constant.
 */
async function mountedBase(page: Page): Promise<string> {
  await page.goto("./");
  const loaded = new URL(page.url());
  return loaded.pathname.endsWith("/") ? loaded.href : `${loaded.href}/`;
}

/**
 * Fetch an artifact path from inside the page and report exactly what the
 * transport delivered. This is the same fetch/arrayBuffer path the loader uses,
 * so a header that makes the browser inflate the file is observable here.
 *
 * The caller passes a path *below the mounted base*, and the URL is resolved
 * against the page's own origin: this probe cannot be pointed at another host.
 */
async function fetchServedBytes(
  page: Page,
  relativePath: string,
): Promise<ServedBytes> {
  return page.evaluate(async (path: string) => {
    const origin = window.location.origin;
    const url = new URL(path, `${origin}/`);
    if (url.origin !== origin) {
      throw new Error(`refusing off-origin artifact probe: ${path}`);
    }
    // The probe is same-origin by construction (checked immediately above) and
    // runs inside the page, so it goes through the browser's transport layer
    // rather than this test's own HTTP client.
    const browserFetch = window.fetch.bind(window);
    const response = await browserFetch(url.href, { cache: "no-store" });
    const bytes = await response.arrayBuffer();
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    const sha256 = [...new Uint8Array(digest)]
      .map((byte) => byte.toString(16).padStart(2, "0"))
      .join("");
    return {
      status: response.status,
      contentType: response.headers.get("content-type"),
      contentEncoding: response.headers.get("content-encoding"),
      contentLength: response.headers.get("content-length"),
      byteLength: bytes.byteLength,
      sha256,
    };
  }, relativePath);
}

test.describe("published artifact delivery", () => {
  test("every eager pack payload arrives as the manifest's bytes", async ({
    page,
  }) => {
    const base = await mountedBase(page);

    const manifestResponse = await page.request.get(`${base}${MANIFEST_PATH}`);
    expect(manifestResponse.status()).toBe(200);
    const manifest = (await manifestResponse.json()) as V2Manifest;
    expect(manifest.generation).toMatch(/^[0-9a-f]{64}$/);
    expect(manifest.assets.length).toBeGreaterThanOrEqual(2);

    const checked: string[] = [];
    for (const asset of manifest.assets) {
      if (!SMOKE_ROLES.has(asset.role)) continue;
      // Manifest paths are relative to the manifest's own directory.
      const served = await fetchServedBytes(
        page,
        `${new URL(base).pathname}data/${asset.path}`,
      );

      // A transport encoding makes the browser inflate the file, so the pinned
      // size and digest can never match. Name that separately from a bad build.
      expect(
        `${asset.role} content-encoding`,
        `${asset.path} was transport-decoded; serve it as opaque application/gzip`,
      ).toBe(`${asset.role} content-encoding`);
      expect(served.contentEncoding).toBeNull();
      expect(served.status).toBe(200);
      expect(served.contentType).toBe("application/gzip");
      expect(served.contentLength).toBe(String(asset.bytes));
      expect(served.byteLength).toBe(asset.bytes);
      expect(served.sha256).toBe(asset.sha256);
      checked.push(asset.role);
    }

    expect(checked).toContain("periods");
    expect(checked).toContain("summary");
  });

  test("the explorer verifies the pack and renders its rows without interception", async ({
    page,
  }) => {
    await page.goto("explore/");

    await expect(
      page.getByText(
        /The manifest, payload sizes and sha256 digests were checked/,
      ),
    ).toBeVisible({ timeout: 30_000 });

    const rows = page
      .getByRole("list", { name: "Planning areas" })
      .getByRole("listitem");
    await expect(rows.first()).toBeVisible({ timeout: 30_000 });
    // The list renders one page of results (`PAGE_SIZE = 12` in
    // ExplorerList.tsx); a hydrated page is a full page of rows.
    expect(await rows.count()).toBeGreaterThanOrEqual(10);

    // A row carries a published price, not a withheld population.
    await expect(rows.first()).toContainText(/S\$/);
  });

  test("serves its own JavaScript and stylesheets", async ({ page }) => {
    // The origin is fixed for the run; reading it per response would race the
    // navigation (while the document is still `about:blank`, no origin matches).
    const configured = test.info().project.use.baseURL;
    expect(configured).toBeTruthy();
    const origin = new URL(String(configured)).origin;

    const failed: string[] = [];
    const loaded: Array<{ url: string; type: string }> = [];
    page.on("response", (response) => {
      if (!response.url().startsWith(origin)) return;
      const type = response.request().resourceType();
      if (type !== "script" && type !== "stylesheet") return;
      if (response.status() >= 400) failed.push(`${response.status()} ${response.url()}`);
      else loaded.push({ url: response.url(), type });
    });

    await page.goto("explore/");
    await page.waitForLoadState("load");
    // The island's verification footer only appears once JS ran, so this also
    // proves the module graph executed rather than merely being listed.
    await expect(
      page.getByText(
        /The manifest, payload sizes and sha256 digests were checked/,
      ),
    ).toBeVisible({ timeout: 30_000 });

    expect(failed).toEqual([]);
    expect(loaded.some((entry) => entry.type === "script")).toBe(true);

    // `astro dev` injects its stylesheet through the module graph, while the
    // built artifact links `_astro/*.css`; both are ordinary CSS delivery, so
    // every local link is asserted when the document has one.
    const stylesheets = await page
      .locator('link[rel="stylesheet"]')
      .evaluateAll((links) => links.map((link) => link.getAttribute("href")));
    const local = stylesheets.filter(
      (href): href is string => Boolean(href && href.startsWith("/")),
    );
    for (const href of local) {
      const response = await page.request.get(new URL(href, page.url()).href);
      expect(`${href} -> ${response.status()}`).toBe(`${href} -> 200`);
      expect(response.headers()["content-type"]).toContain("text/css");
    }
    const styleSignals = await page.evaluate(
      () => document.querySelectorAll('link[rel="stylesheet"], style').length,
    );
    expect(styleSignals + loaded.length).toBeGreaterThan(0);
  });

  test("refuses traversal attempts and a missing pack asset", async ({
    page,
  }) => {
    const base = await mountedBase(page);

    // Both a decoded `../` and a percent-encoded one, at the mount root and
    // under the data directory. Each must be a refusal, never a file outside
    // the served root (`app/` in dev, `dist/` in preview).
    //
    // `/%2e%2e/package.json` is deliberately absent: under `astro dev` the
    // served root *is* `app/`, so that file is inside the root and a 200 is
    // correct there. Every probe below leaves the root in both modes.
    for (const attack of [
      "/%2e%2e/%2e%2e/pyproject.toml",
      "/data/..%2f..%2f..%2fpackage.json",
      "/data/%00/observed.json.gz",
    ]) {
      const response = await page.request.get(`${base.replace(/\/$/, "")}${attack}`);
      expect(`${attack} -> ${response.status()}`).toBe(`${attack} -> 404`);
      expect(await response.text()).not.toContain("[build-system]");
    }

    // A missing payload is a 404, never a 200 HTML fallback the loader would
    // then fail to hash with a confusing message. (The 404 body itself may be
    // HTML: that is Vite's not-found page under `astro dev`.)
    const missing = await page.request.get(
      `${base}data/observed/does-not-exist/periods.json.gz`,
    );
    expect(missing.status()).toBe(404);
  });
});
