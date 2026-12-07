import { test, expect } from "@playwright/test";

/**
 * Pages-base release verification (S10).
 *
 * The root suite runs against `astro preview`, where every URL starts at `/`.
 * GitHub Pages serves the same build under `/egg-n-bacon-housing/`, so this spec
 * runs against a static mount of a `ASTRO_PAGES=true` build:
 *
 *   bun run build:pages
 *   PAGES_ORIGIN=http://127.0.0.1:4402 PAGES_BASE_PATH=/egg-n-bacon-housing \
 *   PLAYWRIGHT_BASE_URL=http://127.0.0.1:4402/egg-n-bacon-housing/ \
 *   PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages' \
 *   bunx playwright test tests/e2e/pages-base.spec.ts
 *
 * It is skipped during a normal root run so a missing Pages server never reads
 * as a failure. Every URL here is absolute on purpose: Playwright's `baseURL`
 * does not prefix a path that starts with `/`.
 */

const ORIGIN = process.env.PAGES_ORIGIN ?? "";
const BASE = process.env.PAGES_BASE_PATH ?? "/egg-n-bacon-housing";
const at = (pathname = "/") => `${ORIGIN}${BASE}${pathname}`;

test.skip(
  !ORIGIN,
  "Set PAGES_ORIGIN after `bun run build:pages` and `bun run serve:pages`.",
);

test.describe("Pages base path", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("serves HTML, CSS and JS under the repository prefix", async ({
    page,
  }) => {
    await page.goto(at("/"));
    await expect(page).toHaveTitle(/Egg n Bacon/);
    // The root is the Overview destination since D12: the editorial question is
    // the page's one `h1`, in the same eyebrow-to-h1 shape as every other page.
    await expect(
      page.getByRole("heading", {
        level: 1,
        name: /What does a home cost here\?/,
      }),
    ).toBeVisible();

    const stylesheets = await page
      .locator('link[rel="stylesheet"]')
      .evaluateAll((links) => links.map((link) => link.getAttribute("href")));
    const scripts = await page
      .locator("script[src]")
      .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("src")));

    // The external KaTeX stylesheet is allowed; every local asset must carry
    // the base prefix or the Pages deployment would 404 it.
    const local = [...stylesheets, ...scripts].filter((href): href is string =>
      Boolean(href && href.startsWith("/")),
    );
    expect(local.length).toBeGreaterThan(0);
    for (const href of local) {
      expect(href.startsWith(`${BASE}/`)).toBe(true);
    }
  });

  test("hydrates an island and fetches data under the prefix", async ({
    page,
  }) => {
    const failed: string[] = [];
    page.on("response", (response) => {
      if (response.url().startsWith(ORIGIN) && response.status() >= 400) {
        failed.push(`${response.status()} ${response.url()}`);
      }
    });

    await page.goto(at("/explore/"));
    await expect(
      page.getByRole("heading", {
        level: 1,
        name: /Same year\. Same housing type\./,
      }),
    ).toBeVisible();
    // The shipped default is a published window: this status only appears after
    // the island fetches the manifest and hashes the payloads under the base
    // prefix, so it proves hydration + base-prefixed data URLs in one assertion.
    await expect(
      page.getByText(
        /The manifest, payload sizes and sha256 digests were checked/,
      ),
    ).toBeVisible({ timeout: 30_000 });
    await expect(page.getByLabel("Search planning areas")).toBeVisible();
    await expect(page.getByLabel("Area results")).toBeVisible();
    // The bare URL adopted the published default and says so.
    await expect(
      page.locator('[data-observed-default-notice="true"]'),
    ).toBeVisible();

    expect(failed).toEqual([]);
    await expect(
      page.locator('input[type="search"], input[type="text"]').first(),
    ).toBeVisible();
  });

  test("every shipped route renders its heading", async ({ page }) => {
    const routes: Array<[string, RegExp]> = [
      ["/", /What does a home cost here\?/],
      ["/dashboard/", /What does a home cost here\?/],
      ["/dashboard/map/", /A layer is a claim/],
      ["/dashboard/trends/", /Make the assumptions editable/],
      ["/dashboard/segments/", /Find an archetype/],
      ["/dashboard/leaderboard/", /Compare Areas/],
      ["/explore/", /Same year\. Same housing type\./],
      ["/data/", /Know what you.re comparing/],
      ["/research/trends/", /A year of prices, with the sales behind them/],
      ["/research/map/", /A layer is a claim/],
      ["/research/tools/", /Make the assumptions editable/],
      ["/research/segments/", /Find an archetype/],
      ["/analytics/", /Stories with a visible evidence trail\./],
      ["/analytics/lease-decay/", /Lease Decay Impact/],
      ["/analytics/personas/investor/", /Property Investor/],
      ["/catalog/", /Data Catalog/],
      ["/catalog/platinum/unified_dataset/", /Unified Dataset/],
      ["/areas/bishan/", /Bishan/],
    ];

    for (const [pathname, heading] of routes) {
      const response = await page.goto(at(pathname));
      expect(response?.status(), pathname).toBe(200);
      await expect(
        page.getByRole("heading", { level: 1 }).first(),
        pathname,
      ).toHaveText(heading, { timeout: 15_000 });
    }
  });

  test("keeps deep links and their query state", async ({ page }) => {
    await page.goto(
      at("/research/tools/?tool=mrt&ref=QUEENSTOWN&rt=condo&rv=1"),
    );
    await expect(page.getByText("Model review required")).toBeVisible({
      timeout: 30_000,
    });
    await expect
      .poll(() => new URL(page.url()).searchParams.get("tool"), {
        timeout: 10_000,
      })
      .toBe("mrt");
    let url = new URL(page.url());
    expect(url.pathname).toBe(`${BASE}/research/tools/`);
    expect(url.searchParams.get("tool")).toBe("mrt");
    expect(url.searchParams.get("ref")).toBe("QUEENSTOWN");
    expect(url.searchParams.get("rt")).toBe("condo");
    expect(url.searchParams.get("rv")).toBe("1");

    await page.goto(
      at(
        "/dashboard/map/?metric=median_psf&timeBasis=year_2025&propertyType=hdb&area=TAMPINES&layers=spatial.lisa",
      ),
    );
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      /A layer is a claim/,
    );
    await expect(page.getByText("Stored LISA class")).toBeVisible({
      timeout: 30_000,
    });
    await expect
      .poll(() => new URL(page.url()).searchParams.get("area"), {
        timeout: 10_000,
      })
      .toBe("TAMPINES");
    url = new URL(page.url());
    expect(url.searchParams.get("metric")).toBe("median_psf");
    expect(url.searchParams.get("timeBasis")).toBe("year_2025");
    expect(url.searchParams.get("propertyType")).toBe("hdb");
    expect(url.searchParams.get("area")).toBe("TAMPINES");
    expect(url.searchParams.get("layers")).toBe("spatial.lisa");
  });

  test("research map withholds unsupported metrics and keeps scoped filters", async ({
    page,
  }) => {
    await page.goto(
      at(
        "/research/map/?area=TAMPINES&metric=yoy_change_pct&timeBasis=whole&propertyType=all",
      ),
    );
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      /A layer is a claim/,
    );
    await expect(page.locator(".leaflet-container")).toBeVisible({
      timeout: 30_000,
    });

    const metric = page.getByLabel("Metric", { exact: true });
    await expect(metric).toHaveValue("yoy_change_pct");
    await expect
      .poll(() => new URL(page.url()).searchParams.get("metric"), {
        timeout: 10_000,
      })
      .toBe("yoy_change_pct");
    await expect(page.locator("#map-metric-support-note")).toContainText(
      /whole-population margin/,
    );
    const legend = page.locator("div.absolute");
    await expect(
      legend.getByText("Unit: Not published for this scope"),
    ).toBeVisible();

    const inspector = page
      .locator("aside")
      .filter({ has: page.getByRole("heading", { name: "Area Inspector" }) });
    await expect(inspector.getByText("Not ranked", { exact: true })).toBeVisible();
    await expect(inspector.getByText("Withheld", { exact: true })).toHaveCount(
      3,
    );

    // A preset deliberately moves to a supported metric, and the filters keep
    // changing the scoped median under the Pages base path.
    await page
      .getByRole("button", { name: "Show expensive areas", exact: true })
      .click();
    await expect(metric).toHaveValue("median_price");
    await expect(page.locator("#map-metric-support-note")).toHaveCount(0);

    const current = inspector
      .locator("dl > div", { hasText: "Current Metric" })
      .locator("dd");
    const wholeMedian = await current.textContent();
    await page.getByRole("button", { name: "CONDO", exact: true }).click();
    await page.getByRole("button", { name: "Recent", exact: true }).click();
    await expect.poll(() => current.textContent()).not.toBe(wholeMedian);
    await expect(inspector.getByText("Withheld", { exact: true })).toHaveCount(
      3,
    );
  });

  test("never emits a root-relative internal link", async ({ page }) => {
    await page.goto(at("/dashboard/"));
    const hrefs = await page
      .locator('a[href^="/"]')
      .evaluateAll((links) =>
        links.map((link) => link.getAttribute("href") ?? ""),
      );
    expect(hrefs.length).toBeGreaterThan(5);
    const outside = hrefs.filter(
      (href) => !href.startsWith(`${BASE}/`) && href !== BASE,
    );
    expect(outside).toEqual([]);
  });

  test("every same-origin home link resolves", async ({ page, request }) => {
    await page.goto(at("/"));
    const hrefs = await page
      .locator('a[href^="/"]')
      .evaluateAll((links) =>
        links.map((link) => link.getAttribute("href") ?? ""),
      );
    const unique = [...new Set(hrefs)]
      .map((href) => href.split("#")[0])
      .filter((href) => href.startsWith(`${BASE}/`))
      .slice(0, 30);

    for (const href of unique) {
      const response = await request.get(`${ORIGIN}${href}`);
      expect(response.status(), href).toBe(200);
    }
  });

  test("key routes load without a same-origin 4xx or page error", async ({
    page,
  }) => {
    const failed: string[] = [];
    const errors: string[] = [];
    page.on("response", (response) => {
      if (response.url().startsWith(ORIGIN) && response.status() >= 400) {
        failed.push(`${response.status()} ${response.url()}`);
      }
    });
    page.on("pageerror", (error) => errors.push(String(error)));

    for (const pathname of [
      "/",
      "/dashboard/",
      "/research/tools/",
      "/research/segments/",
      "/research/trends/",
      "/analytics/",
      "/catalog/",
      "/data/",
      "/explore/",
    ]) {
      await page.goto(at(pathname));
      // Wait for the browser to settle outstanding chunk/data requests rather
      // than guessing a fixed delay; prefetch can keep this busy on slow hosts.
      await page
        .waitForLoadState("networkidle", { timeout: 5_000 })
        .catch(() => undefined);
    }

    expect(errors).toEqual([]);
    expect(failed).toEqual([]);
  });
});

test.describe("Pages base path on a narrow viewport", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("resolves the verified v2 pack under the prefix", async ({ page }) => {
    const failed: string[] = [];
    page.on("response", (response) => {
      if (response.url().startsWith(ORIGIN) && response.status() >= 400) {
        failed.push(`${response.status()} ${response.url()}`);
      }
    });

    await page.goto(at("/explore/?period=ttm_2026_10"));

    // R06: below `lg` the period list sits inside the settings disclosure, so
    // the resolved scope is read from the always-visible summary first — then
    // the disclosure is opened and the checked radio is asserted as before.
    await expect(
      page.locator('[data-explorer-scope-summary="true"]'),
    ).toContainText("12 months to 2026-10", { timeout: 30_000 });
    await page.locator('[data-explorer-advanced="true"] > summary').click();
    await expect(
      page.getByRole("radio", { name: "12 months to 2026-10" }),
    ).toBeChecked();
    // The pack footer carries the generation the browser verified from the
    // payloads it fetched under the base prefix.
    await expect(
      page.getByText(
        /The manifest, payload sizes and sha256 digests were checked/,
      ),
    ).toBeVisible();
    await expect(
      page.getByText(/National HDB median transaction price: S\$631,000/),
    ).toBeVisible();

    expect(failed).toEqual([]);
  });

  test("opens the drawer and reaches a research route", async ({ page }) => {
    await page.goto(at("/dashboard/"));
    const toggle = page.getByRole("button", { name: /Open navigation menu/i });
    await expect(toggle).toBeVisible();
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await page
      .getByRole("navigation", { name: "Main navigation" })
      .getByRole("link", { name: /Research map/ })
      .click();
    await expect(page).toHaveURL(new RegExp(`${BASE}/research/map(?:/|\\?|$)`));
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      /A layer is a claim/,
    );
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1,
    );
    expect(overflow).toBe(false);
  });
});

/**
 * R09/F16 under the deployment prefix: the explorer → fieldnote → explorer round
 * trip must carry the whole selection through the *prefixed* fieldnote path and
 * hand it back to the *prefixed* explorer route. A root-relative link here would
 * pass at `/` and break on GitHub Pages, which is exactly what this file exists
 * to catch.
 */
test.describe("Pages base path - fieldnote round trip (R09)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("the explorer selection survives the round trip under the prefix", async ({
    page,
  }) => {
    await page.goto(
      at(
        "/explore?property=hdb&period=year_2025&metric=volume&sort=volume&minSales=all&search=Bedok&view=table",
      ),
    );

    const table = page.getByRole("region", { name: "Observed values table" });
    await expect(table).toBeVisible({ timeout: 30_000 });

    const rowLink = table.getByRole("link").first();
    const rowHref = await rowLink.getAttribute("href");
    expect(rowHref).not.toBeNull();
    // A prefixed, same-origin fieldnote path.
    expect(rowHref as string).toMatch(
      new RegExp(`^${BASE}/areas/[a-z-]+\\?`),
    );
    const areaUrl = new URL(rowHref as string, page.url());
    expect(areaUrl.searchParams.get("property")).toBe("hdb");
    expect(areaUrl.searchParams.get("period")).toBe("year_2025");
    expect(areaUrl.searchParams.get("metric")).toBe("volume");
    expect(areaUrl.searchParams.get("sort")).toBe("volume");
    expect(areaUrl.searchParams.get("minSales")).toBe("all");
    expect(areaUrl.searchParams.get("search")).toBe("Bedok");
    expect(areaUrl.searchParams.get("view")).toBe("table");

    await rowLink.click();
    const back = page.getByRole("link", { name: /back to explore/i });
    await expect(back).toHaveAttribute("href", /[?&]from=explore/);
    const backHref = await back.getAttribute("href");
    expect(backHref as string).toMatch(
      new RegExp(`^${BASE}/explore\\?`),
    );

    await back.click();
    await expect(page).toHaveURL(new RegExp(`${BASE}/explore\\?`));
    await expect(page.getByRole("tab", { name: "Table" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const restored = new URL(page.url()).searchParams;
    expect(restored.get("metric")).toBe("volume");
    expect(restored.get("minSales")).toBe("all");
    expect(restored.get("search")).toBe("Bedok");
    expect(restored.get("view")).toBe("table");
  });
});

/**
 * R11/F19 — the same keyboard journeys under the deployment prefix.
 *
 * The root spec (`tests/e2e/a11y-journeys.spec.ts`) proves the journeys at `/`.
 * GitHub Pages serves the identical build under `/egg-n-bacon-housing/`, where a
 * root-relative `href`, a mis-based route or an island that only works at the
 * origin would break the very same keyboard path. Every URL is absolute here on
 * purpose: Playwright's `baseURL` does not prefix a path that starts with `/`.
 */
test.describe("Pages base path - keyboard journeys (R11)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("the explorer view tabs and a row's fieldnote round trip are keyboard-only", async ({
    page,
  }) => {
    await page.goto(at("/explore?property=hdb&period=year_2025"));
    const listTab = page.getByRole("tab", { name: "List" });
    await expect(listTab).toBeVisible({ timeout: 45_000 });

    // Arrow keys switch views, focus stays on the selected tab, and the panel
    // follows the tab under the prefix.
    await listTab.focus();
    await page.keyboard.press("ArrowRight");
    const mapTab = page.getByRole("tab", { name: "Map" });
    await expect(mapTab).toBeFocused();
    await expect(mapTab).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("tabpanel")).toHaveAttribute(
      "aria-labelledby",
      "explorer-tab-map",
    );
    await page.keyboard.press("Home");
    await expect(listTab).toBeFocused();

    // Walk the tab order to the first row and activate it with Enter.
    await page.getByLabel("Search planning areas").focus();
    for (let index = 0; index < 40; index += 1) {
      const onRow = await page.evaluate(
        () =>
          document.activeElement?.matches(
            '#explorer-view-panel a[href*="/areas/"]',
          ) ?? false,
      );
      if (onRow) break;
      await page.keyboard.press("Tab");
    }
    const rowLink = page.locator('#explorer-view-panel a[href*="/areas/"]').first();
    await expect(rowLink).toBeFocused();
    const rowHref = await rowLink.getAttribute("href");
    expect(rowHref as string).toMatch(new RegExp(`^${BASE}/areas/[a-z-]+\\?`));

    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`${BASE}/areas/[a-z-]+\\?`));
    // The document load reset focus; the skip link is the first stop again and
    // it must point inside the prefixed page.
    expect(await page.evaluate(() => document.activeElement === document.body)).toBe(
      true,
    );
    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("link", { name: "Skip to main content" }),
    ).toBeFocused();

    const back = page.getByRole("link", { name: /back to explore/i });
    // The link is server-rendered from the static fieldnote and only carries the
    // resolved selection once the island hydrates — the same wait the R09 round
    // trip below performs. Reading the static default would assert an empty
    // query instead of the round-tripped selection.
    await expect(back).toHaveAttribute("href", /[?&]from=explore/);
    const backHref = (await back.getAttribute("href")) as string;
    expect(backHref).toMatch(new RegExp(`^${BASE}/explore\\?`));
    const backUrl = new URL(backHref, page.url());
    expect(backUrl.searchParams.get("property")).toBe("hdb");
    expect(backUrl.searchParams.get("period")).toBe("year_2025");
    await back.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`${BASE}/explore\\?`));
    await expect(page.getByRole("radio", { name: "HDB" })).toBeChecked();
    await expect(page.getByRole("list", { name: "Planning areas" })).toBeVisible({
      timeout: 45_000,
    });
  });

  test("the leaderboard dialog closes on Escape and restores focus under the prefix", async ({
    page,
  }) => {
    await page.goto(at("/dashboard/leaderboard"));
    const trigger = page.getByRole("button", {
      name: "View metric definitions",
    });
    await expect(trigger).toBeVisible({ timeout: 45_000 });
    await trigger.focus();
    await page.keyboard.press("Enter");

    const dialog = page.getByRole("dialog", { name: /Metric Definitions/ });
    await expect(dialog).toBeVisible();
    expect(
      await page.evaluate(
        () =>
          document
            .querySelector('[role="dialog"]')
            ?.contains(document.activeElement) ?? false,
      ),
    ).toBe(true);

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
    expect(
      await page.evaluate(() => document.querySelector('[role="dialog"]') === null),
    ).toBe(true);
  });
});
