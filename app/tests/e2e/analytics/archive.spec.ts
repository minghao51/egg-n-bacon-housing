import { test, expect } from "@playwright/test";
import { expectPageToLoadWithoutErrors } from "../utils/pageHealth";

/**
 * Frozen edition archive (RF07).
 *
 * The archive renders RF00's originals with their own identity and status. The
 * assertions bind to the edition identity in the path, the historical status,
 * the frozen source path and the link back to the series entry — never to a
 * claim that the edition is current.
 */

const LEGACY = "/analytics/archive/2026/legacy-2026-11-12";

test.describe("Analytics archive", () => {
  test("renders the frozen edition with its own identity and status", async ({
    page,
  }) => {
    const response = await page.goto(`${LEGACY}/mrt-impact`);
    expect(response?.status()).toBe(200);

    // One H1: the shell owns it, the article's leading H1 is stripped. Scoped to
    // `main` because `page.locator` also pierces the Astro dev toolbar's open
    // shadow root, which contributes hidden `h1`s under `astro dev` only.
    await expect(page.locator("main h1")).toHaveCount(1);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "MRT Impact",
    );

    const status = page.locator('[data-edition-status="historical"]');
    await expect(status).toBeVisible();
    await expect(status).toContainText("Historical edition");
    await expect(status).toContainText("legacy-2026-11-12");
    await expect(status).toContainText(
      "docs/analytics/editions/legacy/2026-11-12/mrt-impact.md",
    );

    // The link back to the series entry is present and resolves.
    await status
      .getByRole("link", { name: "Open the current series entry" })
      .click();
    await expect(page).toHaveURL(/\/analytics\/mrt-impact$/);
  });

  test("a unit-review study keeps its charts withheld in the archive", async ({
    page,
  }) => {
    await page.goto(`${LEGACY}/lease-decay`);

    const status = page.locator('[data-edition-status="historical"]');
    await expect(status).toContainText("Charts stay withheld");
    // The chart island is not mounted on a withheld study.
    await expect(
      page.locator('astro-island[component-url*="InlineChartRenderer"]'),
    ).toHaveCount(0);
  });

  test("every series offers its approved edition after the RF08 close-out", async ({
    page,
  }) => {
    // All fifteen series carry an approved current edition now, so the honest
    // assertion is that each one names it rather than claiming there is none.
    // The "no approved current edition" state is still covered as a unit-level
    // case in edition-registry.test.ts, where the register can be constructed.
    const closed = [
      { series: "findings", edition: "findings-2026-11-20" },
      { series: "lease-decay", edition: "lease-decay-2026-11-20" },
      {
        series: "spatial-autocorrelation",
        edition: "spatial-autocorrelation-2026-11-20",
      },
    ];

    for (const { series, edition } of closed) {
      await expectPageToLoadWithoutErrors(page, `/analytics/${series}`);

      const panel = page.locator('[data-edition-status="approved"]');
      await expect(panel).toBeVisible();
      await expect(panel).toContainText(`Approved edition ${edition}`);
      await expect(
        panel.getByRole("link", { name: /Read the approved edition/ }),
      ).toHaveAttribute("href", `/analytics/archive/2026/${edition}/${series}`);
      await expect(
        page.locator('[data-edition-status="no-approved-edition"]'),
      ).toHaveCount(0);
    }
  });

  test("an approved edition is offered as the series' current edition", async ({
    page,
  }) => {
    // RF08: the three sign-offs exist for these two editions, so the series entry
    // must name the approved edition and link it, not claim there is none.
    const approved = [
      { series: "data-sources", edition: "data-sources-2026-11-14" },
      { series: "rental-yields", edition: "rental-yields-2026-11-14" },
    ];

    for (const { series, edition } of approved) {
      await expectPageToLoadWithoutErrors(page, `/analytics/${series}`);

      const panel = page.locator('[data-edition-status="approved"]');
      await expect(panel).toBeVisible();
      await expect(panel).toContainText(`Approved edition ${edition}`);
      await expect(
        panel.getByRole("link", { name: /Read the approved edition/ }),
      ).toHaveAttribute("href", `/analytics/archive/2026/${edition}/${series}`);

      // The approved edition renders as approved, not as a frozen historical one.
      const archive = page.locator('[data-edition-status="approved"]');
      await page.goto(`/analytics/archive/2026/${edition}/${series}`);
      await expect(archive).toHaveCount(1);
    }
  });

  test("every archived edition route loads without page errors", async ({
    page,
  }) => {
    for (const slug of [
      "amenity-impact",
      "findings",
      "price-forecasts",
      "spatial-hotspots",
      "temporal-evolution",
    ]) {
      await expectPageToLoadWithoutErrors(page, `${LEGACY}/${slug}`);
    }
  });
});

/**
 * R07/F09 — chart-column intent on the frozen archive.
 *
 * The 2026-11-12 MRT marker asks for "MRT Premium", while its table header is
 * "MRT Premium per 100m". The renderer used to drop the unmatched request and
 * draw PSF and transaction counts under the title "Town-level MRT premium
 * variation" — a chart claiming the premium variation it was not showing. The
 * frozen markdown is never edited to fix that.
 */
test.describe("chart column intent", () => {
  test("charts the MRT premium column the frozen marker names", async ({
    page,
  }) => {
    await page.goto(`${LEGACY}/mrt-impact`);

    const article = page.locator("#article-content");
    await expect
      .poll(async () => article.locator(".chart-container").count(), {
        timeout: 15_000,
      })
      .toBeGreaterThan(0);

    // The registered presentation alias resolves the marker's short label to
    // the frozen header, so the premium is charted rather than silently absent.
    await expect(
      article.getByText("MRT Premium per 100m", { exact: true }).first(),
    ).toBeVisible();
    await expect(
      article.getByText("Mean Price PSF", { exact: true }).first(),
    ).toBeVisible();
    await expect(
      article.getByText("Transactions", { exact: true }).first(),
    ).toBeVisible();

    // Nothing about this table was withheld, and the source table stays.
    await expect(article.locator("[data-chart-withheld]")).toHaveCount(0);
    await expect(article.locator("table").first()).toBeVisible();
  });

  test("withholds a chart whose requested columns are incomplete and names them", async ({
    page,
  }) => {
    // Partially missing: "95% CI Width" exists but only holds "±18.58%" cells.
    await page.goto(`${LEGACY}/price-forecasts`);
    const article = page.locator("#article-content");
    await expect
      .poll(async () => article.locator("[data-chart-withheld]").count(), {
        timeout: 15_000,
      })
      .toBeGreaterThan(0);

    const withheld = article.locator("[data-chart-withheld]").first();
    await expect(withheld).toContainText("95% CI Width");
    await expect(withheld).toContainText("no single numeric value");
    await expect(withheld).toContainText("source of record");
    // No chart is drawn from the incomplete request.
    await expect(article.locator(".chart-container")).toHaveCount(0);
    await expect(article.locator("table").first()).toBeVisible();

    // All missing: the core macro table asks for headers it does not have.
    await page.goto(`${LEGACY}/macro-sensitivity`);
    const macro = page.locator("#article-content");
    await expect
      .poll(async () => macro.locator("[data-chart-withheld]").count(), {
        timeout: 15_000,
      })
      .toBeGreaterThan(0);
    await expect(macro.locator("[data-chart-withheld]").first()).toContainText(
      "SORA Rate (%)",
    );
    await expect(macro.locator(".chart-container")).toHaveCount(0);
  });
});
