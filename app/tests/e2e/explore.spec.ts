import { test, expect, type Page } from "@playwright/test";

/**
 * `/explore` observed-comparison workspace.
 *
 * Every assertion below binds to published values (`map_metrics.year_2025_hdb`
 * through the shared dataset builder) or to the URL round trip, so reverting the
 * data binding or the hydration path fails the suite rather than silently
 * rendering an empty shell.
 */

const LIST_NAME = "Planning areas";

function areaList(page: Page) {
  return page.getByRole("list", { name: LIST_NAME });
}

test.describe("Explore - published windows", () => {
  test("shows the verified window panel above the selected table", async ({
    page,
  }) => {
    await page.goto("/explore");
    const panel = page.locator('[data-observed-cutoff="2026-10"]');
    await expect(panel).toBeVisible();
    await expect(panel).toContainText("12 months to 2026-10");
    await expect(panel).toContainText("25,483");
    // The shipped build opens on the published window, so the caption says the
    // table reads the same verified pack (the legacy caption is exercised by
    // the explicit-era tests below).
    await expect(panel).toContainText("same verified pack");
  });
});

test.describe("Explore workspace", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("renders one page heading and a page of observed areas", async ({
    page,
  }) => {
    await page.goto("/explore");

    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "Same year. Same housing type.",
    );

    // v2 is the shipped build: the bare URL adopts D03's window and says so.
    await expect(
      page.locator('[data-observed-default-notice="true"]'),
    ).toBeVisible();

    const list = areaList(page);
    await expect(list.getByRole("listitem")).toHaveCount(12);
    await expect(list.getByText("Ang Mo Kio").first()).toBeVisible();
    // 12 months to 2026-10, HDB: Ang Mo Kio S$513,000 on 889 sales.
    await expect(list.getByText("S$513,000").first()).toBeVisible();
    await expect(list.getByText("889").first()).toBeVisible();
    await expect(page.getByText(/^Page 1 of \d+$/).first()).toBeVisible();

    // The national baseline is the pack's own SG scope, named as such.
    await expect(
      page.getByText(/National HDB median transaction price: S\$631,000/),
    ).toBeVisible({ timeout: 20_000 });
    await expect(
      page.getByText(/observed pack · SG · 12 months to 2026-10/).first(),
    ).toBeVisible();
    await expect(
      page.getByText(/National comparison could not be verified/i),
    ).toHaveCount(0);
    await expect(
      page.getByText(/Assets do not share one publication generation/i),
    ).toHaveCount(0);
  });

  test("a deep link keeps its selection after hydration", async ({ page }) => {
    await page.goto(
      "/explore?property=hdb&period=year_2025&metric=median_price&sort=median_price&direction=asc",
    );

    await expect(page.getByRole("radio", { name: "HDB" })).toBeChecked();
    await expect(
      page.getByRole("radio", { name: "2025 complete year" }),
    ).toBeChecked();
    await expect(
      page.getByRole("radio", { name: "At least 150 sales" }),
    ).toBeChecked();
    await expect(page.getByLabel("Sort by")).toHaveValue("median_price");
    await expect(page.getByLabel("Search planning areas")).toHaveValue("");

    await expect(areaList(page).getByText("S$499,000").first()).toBeVisible();
    await expect(page.getByText(/^Page 1 of \d+$/).first()).toBeVisible();

    // Re-opening whatever the writer left in the address bar reproduces the
    // same comparison (the serializer drops parameters that equal the default).
    await page.goto(page.url());
    await expect(areaList(page).getByText("S$499,000").first()).toBeVisible();
    await expect(page.getByText(/^Page 1 of \d+$/).first()).toBeVisible();
  });

  test("a non-default deep link is applied, not overwritten by defaults", async ({
    page,
  }) => {
    await page.goto(
      "/explore?property=condo&period=whole&metric=volume&sort=volume&direction=desc&minSales=all&search=tampines",
    );

    await expect(page.getByRole("radio", { name: "Condo" })).toBeChecked();
    await expect(
      page.getByRole("radio", { name: "All history" }),
    ).toBeChecked();
    await expect(
      page.getByRole("radio", { name: "Show thin samples" }),
    ).toBeChecked();
    await expect(page.getByLabel("Sort by")).toHaveValue("volume");
    await expect(page.getByLabel("Search planning areas")).toHaveValue(
      "tampines",
    );

    const list = areaList(page);
    await expect(list.getByRole("listitem")).toHaveCount(1);
    await expect(list.getByText("Tampines").first()).toBeVisible();
    await expect(list.getByText("8,203 sales").first()).toBeVisible();
    await expect(
      page.getByText("map_metrics.whole_condo").first(),
    ).toBeVisible();

    const params = new URL(page.url()).searchParams;
    expect(params.get("property")).toBe("condo");
    expect(params.get("period")).toBe("whole");
    expect(params.get("metric")).toBe("volume");
    expect(params.get("sort")).toBe("volume");
    expect(params.get("direction")).toBe("desc");
    expect(params.get("minSales")).toBe("all");
    expect(params.get("search")).toBe("tampines");
  });

  test("search narrows the list to the matching area", async ({ page }) => {
    await page.goto("/explore");
    await expect(areaList(page).getByRole("listitem")).toHaveCount(12);

    await page.getByLabel("Search planning areas").fill("tampines");

    const list = areaList(page);
    await expect(list.getByRole("listitem")).toHaveCount(1);
    await expect(list.getByText("Tampines").first()).toBeVisible();
    await expect(list.getByText("S$720,000").first()).toBeVisible();
    expect(new URL(page.url()).searchParams.get("search")).toBe("tampines");
  });

  test("changing the period changes the published section shown", async ({
    page,
  }) => {
    await page.goto("/explore");
    // The default is a published window, not a map_metrics era.
    await expect(
      page.getByText("observed pack", { exact: false }).first(),
    ).toBeVisible();

    await page.getByRole("radio", { name: "All history" }).check();

    await expect(page.getByText("map_metrics.whole_hdb").first()).toBeVisible();
    await expect(page.getByText(/observed pack · ttm_2026_10/)).toHaveCount(0);
    expect(new URL(page.url()).searchParams.get("period")).toBe("whole");
  });

  test("the 150-sale rule hides thin samples and can be turned off", async ({
    page,
  }) => {
    await page.goto("/explore");
    // 12 months to 2026-10 HDB: 45 areas, 21 below the threshold.
    await expect(
      page.getByText(/21 thin-sample areas hidden/).first(),
    ).toBeVisible();

    await page.goto("/explore?minSales=all");

    await expect(
      page.getByRole("radio", { name: "Show thin samples" }),
    ).toBeChecked();
    await expect(page.getByText(/thin-sample areas hidden/)).toHaveCount(0);
    // Every published area is back: 45 rows, four pages of twelve.
    const list = areaList(page);
    await expect(page.getByText(/^Page 1 of 4$/).first()).toBeVisible();
    await expect(list.getByRole("listitem")).toHaveCount(12);
  });

  test("sort direction flips the first row", async ({ page }) => {
    await page.goto("/explore");

    const list = areaList(page);
    await expect(list.getByRole("listitem").first()).toContainText(
      "Ang Mo Kio",
    );

    await page.getByRole("button", { name: /sort direction/i }).click();

    const first = list.getByRole("listitem").first();
    await expect(first).toContainText("Queenstown");
    await expect(first).toContainText("S$863,944");
    expect(new URL(page.url()).searchParams.get("direction")).toBe("desc");
  });
});

/**
 * The baseline gate is runtime-verified against `dashboard-release.json`. These
 * tests synthesise manifests from the real asset bytes and serve them through
 * route interception, so both directions stay covered: matching hashes reveal
 * the national number, a tampered hash withholds it with the incompatibility
 * wording.
 */
test.describe("Explore baseline gate", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  const ASSETS = [
    "dashboard_overview.json.gz",
    "dashboard_trends.json.gz",
    "dashboard_segments.json.gz",
    "dashboard_leaderboard.json.gz",
    "map_metrics.json.gz",
    "hotspots.json.gz",
    "amenity_summary.json.gz",
  ] as const;

  function canonical(value: unknown): string {
    if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
    if (value && typeof value === "object") {
      const entries = Object.entries(value as Record<string, unknown>)
        .filter(([, v]) => v !== undefined)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
      return `{${entries
        .map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`)
        .join(",")}}`;
    }
    return JSON.stringify(value);
  }

  async function buildManifest(tamper: boolean) {
    const { createHash } = await import("node:crypto");
    const { readFileSync } = await import("node:fs");
    const { gunzipSync } = await import("node:zlib");
    const { join } = await import("node:path");
    const dataDir = join(process.cwd(), "public", "data");
    const assets = ASSETS.map((path) => {
      const bytes = readFileSync(join(dataDir, path));
      const sha256 = createHash("sha256").update(bytes).digest("hex");
      const text = gunzipSync(bytes).toString("utf8");
      const contentSha256 = createHash("sha256")
        .update(new TextEncoder().encode(text))
        .digest("hex");
      return {
        path,
        sha256:
          tamper && path === "map_metrics.json.gz" ? "0".repeat(64) : sha256,
        contentSha256:
          tamper && path === "map_metrics.json.gz"
            ? "0".repeat(64)
            : contentSha256,
        bytes: bytes.length,
        shape: text.trimStart()[0] === "[" ? "array" : "object",
        metricScopes: ["median_price"],
      };
    });
    const body = {
      schemaVersion: "1.0.0",
      generatedAt: "2026-11-02T00:00:00Z",
      observationRange: {
        startMonth: "1990-01",
        endMonth: "2026-09",
        completeYear: 2025,
      },
      periodDefinitions: {},
      inclusionRules: {},
      provenance: { sources: [] },
      assets,
    };
    // The generation hashes the manifest content without `generation` or
    // `generatedAt`, mirroring the Python exporter.
    const { generatedAt: _ignored, ...content } = body;
    const generation = createHash("sha256")
      .update(canonical(content))
      .digest("hex");
    return { ...body, generation };
  }

  test("matching hashes reveal the national baseline", async ({ page }) => {
    const manifest = await buildManifest(false);
    await page.route("**/data/dashboard-release.json", (route) =>
      route.fulfill({ json: manifest }),
    );
    // The generation gate is a legacy-asset check; the pack carries its own
    // verification. Pin the era that uses the two assets named below.
    await page.goto("/explore?period=year_2025");

    await expect(
      page.getByText(/National HDB median transaction price:\s*S\$628,000/),
    ).toBeVisible({ timeout: 20_000 });
    await expect(
      page.getByText(/dashboard_overview\.stats\.year_2025_hdb/).first(),
    ).toBeVisible();
    await expect(
      page.getByText(/National comparison could not be verified/i),
    ).toHaveCount(0);
  });

  test("a tampered manifest withholds the national baseline", async ({
    page,
  }) => {
    const manifest = await buildManifest(true);
    await page.route("**/data/dashboard-release.json", (route) =>
      route.fulfill({ json: manifest }),
    );
    await page.goto("/explore?period=year_2025");

    await expect(
      page.getByText(/Assets do not share one publication generation/i),
    ).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/628,000/)).toHaveCount(0);
  });
});

/**
 * Published-period rows: the same workspace, reading the verified v2 pack
 * instead of `map_metrics`. The figures below come from the pack published with
 * this tree (`ttm_2026_10`, HDB: 24 areas at or above the 150-sale threshold,
 * national median S$631,000, 25,483 sales).
 */
test.describe("Explore - published period rows", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("a concrete period id reads the verified pack", async ({ page }) => {
    await page.goto("/explore?period=ttm_2026_10");

    await expect(
      page.getByRole("radio", { name: "12 months to 2026-10" }),
    ).toBeChecked();

    const list = areaList(page);
    await expect(list.getByRole("listitem")).toHaveCount(12);
    // Cheapest 2025-11..2026-10 HDB area at or above 150 sales.
    await expect(list.getByText("S$513,000").first()).toBeVisible();

    await expect(
      page.getByText(/National HDB median transaction price: S\$631,000/),
    ).toBeVisible({ timeout: 20_000 });
    await expect(
      page.getByText(/observed pack · SG · 12 months to 2026-10/).first(),
    ).toBeVisible();
    await expect(
      page.getByText(
        /The manifest, payload sizes and sha256 digests were checked/,
      ),
    ).toBeVisible();
    // Scoped to `main`: the dev toolbar's inspector shadow root echoes the page's
    // data URLs (including `map_metrics.json.gz`), which is not a legacy citation.
    await expect(page.locator("main").getByText(/map_metrics\./)).toHaveCount(0);

    expect(new URL(page.url()).searchParams.get("period")).toBe("ttm_2026_10");
  });

  test("an unpublished concrete id is reported, not replaced", async ({
    page,
  }) => {
    await page.goto("/explore?period=ttm_2026_07");

    await expect(
      page.getByText("ttm_2026_07 is not available in this build"),
    ).toBeVisible({ timeout: 20_000 });
    await expect(
      page.getByText(/does not publish a period with the id ttm_2026_07/),
    ).toBeVisible();

    // No other window's numbers are rendered in its place.
    await expect(page.getByRole("group", { name: "Area results" })).toHaveCount(
      0,
    );
    await expect(page.getByText(/National HDB median/)).toHaveCount(0);
    expect(new URL(page.url()).searchParams.get("period")).toBe("ttm_2026_07");

    // The historical eras stay selectable, and choosing one resolves again.
    // The era stays in the URL because the route's active default is the
    // concrete published window, not the legacy era.
    await page.getByRole("radio", { name: "2025 complete year" }).check();
    await expect(
      page.getByText(/map_metrics\.year_2025_hdb/).first(),
    ).toBeVisible();
    expect(new URL(page.url()).searchParams.get("period")).toBe("year_2025");
  });

  test("a limited-display scope shows its values but cannot be ranked", async ({
    page,
  }) => {
    await page.goto("/explore?period=ttm_2026_10&property=ec");

    await expect(
      page.getByText(/Coverage is limited for this scope/),
    ).toBeVisible({ timeout: 20_000 });
    await expect(
      page.getByText(/Areas are listed by name, not ranked, for this scope\./),
    ).toBeVisible();
    await expect(
      page.getByText(/National EC median transaction price/),
    ).toBeVisible();

    // No ranking control, and the row order is the name order.
    await expect(page.getByLabel("Sort by")).toHaveCount(0);
    await expect(page.getByLabel("Show metric")).toBeVisible();
    await expect(page.getByText(/listed by name · page 1 of/)).toBeVisible();
  });
});

/**
 * RF10: a rolling-quarter window carries its prior-year comparison in the list,
 * with the same D05 verdict the fieldnote shows. The numbers are asserted as
 * *shapes* (a count, a signed percentage, a stated reason) because the pack is
 * republished per release and its values are pinned by the unit tests instead.
 */
test.describe("Explore activity", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("a rolling quarter row shows the prior-year comparison", async ({
    page,
  }) => {
    await page.goto("/explore?period=rolling3_2026_10&minSales=0");

    await expect(
      page.getByRole("radio", { name: /3 months to 2026-10/ }).first(),
    ).toBeChecked({ timeout: 20_000 });

    const list = areaList(page);
    await expect(list.getByRole("listitem").first()).toBeVisible();

    // The activity line is a sentence, not a colour or a badge.
    const activity = page.locator("[data-explorer-activity]").first();
    await expect(activity).toBeVisible();
    await expect(activity).toContainText(/Prior-year same window: \d/);
    await expect(activity).toContainText(/[+−]\d+\.\d%\)/);

    // A thin area states why it cannot be compared/ranked instead of a zero.
    // A row under the floor says so in words. It may still carry a computable
    // percentage (a small prior-year base is a real comparison), so the floor
    // verdict — not the absence of a number — is what the sentence must state.
    const ineligible = page
      .locator('[data-explorer-activity="ineligible"]')
      .first();
    if ((await ineligible.count()) > 0) {
      await expect(ineligible).toContainText(
        /below the 150-sale floor|Prior-year comparison: (no prior-year|no observed)/,
      );
    }
  });

  test("a limited-display scope keeps activity numbers but stays unranked", async ({
    page,
  }) => {
    await page.goto("/explore?period=rolling3_2026_10&property=ec&minSales=0");

    await expect(
      page.getByText(/Areas are listed by name, not ranked, for this scope\./),
    ).toBeVisible({ timeout: 20_000 });
    await expect(page.getByLabel("Sort by")).toHaveCount(0);
    // The activity line may still carry a percentage; it must never become a
    // ranking or a colour-coded verdict.
    // Thin rows are visible with the threshold off, so the activity line is
    // present and marked ineligible rather than dropped or ranked.
    const activity = page.locator("[data-explorer-activity]").first();
    await expect(activity).toBeVisible();
    await expect(activity).toHaveAttribute(
      "data-explorer-activity",
      "ineligible",
    );
  });
});

/**
 * R06 (F08, F15) — responsive explorer and bounded provenance.
 *
 * These are measurements, not opinions: every assertion below reads a real
 * layout box out of the built page. The two defects they pin are a 64-character
 * generation id that widened `/explore`'s *document* to 477px at 320–390px, and
 * a settings rail whose full period list pushed the first results heading to
 * y=2176 at 390x844.
 *
 * The table is allowed to scroll sideways inside its own named region; the
 * document is not. `+1` CSS px is the tolerance in the acceptance criteria.
 */

const VIEWPORT_TOLERANCE = 1;

/** Every state the acceptance criteria name, and how to reach it. */
const RESPONSIVE_STATES = [
  { name: "default", query: "" },
  { name: "long-error", query: "", longError: true },
  { name: "list", query: "?view=list" },
  { name: "map", query: "?view=map" },
  { name: "table", query: "?view=table" },
] as const;

const WIDTHS = [320, 360, 390, 768, 1440] as const;

const V2_MANIFEST_GLOB = "**/data/dashboard-release-v2.json";

/**
 * Turn the v2 pack manifest's first asset path into one very long unbroken
 * token. The loader then reports `HTTP 404 for /data/observed-asset-xxx….json.gz`
 * — a real long error path through the real code path, not injected DOM text.
 */
async function serveLongErrorPath(page: Page): Promise<void> {
  await page.route(V2_MANIFEST_GLOB, async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as {
      assets: { path: string }[];
    };
    body.assets[0].path = `observed-asset-${"x".repeat(96)}.json.gz`;
    await route.fulfill({ json: body });
  });
}

/** Wait for the island to reach one of its terminal states. */
async function settleWorkspace(page: Page, state: string): Promise<void> {
  await page.waitForFunction(
    () =>
      document.querySelector("#explorer-view-panel") !== null ||
      document.querySelector('[role="alert"]') !== null,
    undefined,
    { timeout: 45_000 },
  );
  if (state === "map") {
    // The geometry asset is 2 MB and only fetched on this view; the legend is
    // rendered from the same model as the shapes.
    await page
      .locator("#explorer-view-panel svg")
      .first()
      .waitFor({ state: "visible", timeout: 45_000 });
    await expect(page.getByRole("list", { name: "Map legend" })).toBeVisible();
  }
  if (state === "list" || state === "default" || state === "table") {
    await expect(page.getByRole("tab", { name: "List" })).toBeVisible();
  }
}

async function documentWidth(page: Page): Promise<{
  scrollWidth: number;
  innerWidth: number;
}> {
  return page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
}

test.describe("Explore - responsive document width (R06)", () => {
  for (const width of WIDTHS) {
    test(`document never scrolls sideways at ${width}px`, async ({ page }) => {
      await page.setViewportSize({
        width,
        height: width >= 768 ? 1024 : 844,
      });

      for (const state of RESPONSIVE_STATES) {
        if ("longError" in state && state.longError) {
          await serveLongErrorPath(page);
        }
        await page.goto(`/explore${state.query}`);
        await settleWorkspace(page, state.name);

        const measured = await documentWidth(page);
        expect(
          measured.scrollWidth,
          `${state.name} state at ${width}px: document ${measured.scrollWidth}px vs viewport ${measured.innerWidth}px`,
        ).toBeLessThanOrEqual(measured.innerWidth + VIEWPORT_TOLERANCE);

        if ("longError" in state && state.longError) {
          await page.unroute(V2_MANIFEST_GLOB);
        }
      }
    });
  }
});

test.describe("Explore - mobile settings disclosure (R06)", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("results start within two viewport heights with advanced controls closed", async ({
    page,
  }) => {
    await page.goto("/explore");
    await page.locator("#explorer-view-panel").waitFor({ timeout: 45_000 });

    // Safe default: a stacked (below `lg`) rail opens collapsed.
    const advanced = page.locator('[data-explorer-advanced="true"]');
    expect(
      await advanced.evaluate((el) => (el as HTMLDetailsElement).open),
    ).toBe(false);

    const resultsTop = await page.evaluate(() => {
      const panel = document.getElementById("explorer-results");
      if (panel === null) throw new Error("no results region");
      return Math.round(panel.getBoundingClientRect().top + window.scrollY);
    });

    // Two viewport heights at 844px = 1688px; the audit baseline was ~2176px.
    expect(resultsTop).toBeLessThanOrEqual(2 * 844);
  });

  test("the summary names the active property, period and sample rule", async ({
    page,
  }) => {
    await page.goto("/explore");
    await page.locator("#explorer-view-panel").waitFor({ timeout: 45_000 });

    const summary = page.locator('[data-explorer-scope-summary="true"]');
    await expect(summary).toHaveText(
      "HDB · 12 months to 2026-10 · at least 150 sales",
    );

    // Change the scope, not the disclosure: the summary follows the selection.
    await page.locator('[data-explorer-advanced="true"] > summary').click();
    await page.getByRole("radio", { name: "Condo" }).check();
    await page.getByRole("radio", { name: "2025 complete year" }).check();
    await page.getByRole("radio", { name: "Show thin samples" }).check();

    await expect(summary).toHaveText(
      "Condo · 2025 complete year · thin samples shown",
    );
  });

  test("the disclosure is keyboard operable and never resets a selection", async ({
    page,
  }) => {
    await page.goto("/explore");
    await page.locator("#explorer-view-panel").waitFor({ timeout: 45_000 });

    const advanced = page.locator('[data-explorer-advanced="true"]');
    const summaryToggle = advanced.locator("> summary");

    await summaryToggle.focus();
    await page.keyboard.press("Enter");
    await expect
      .poll(() => advanced.evaluate((el) => (el as HTMLDetailsElement).open))
      .toBe(true);

    await page.getByRole("radio", { name: "All history" }).check();
    const urlAfterChoice = page.url();
    expect(new URL(urlAfterChoice).searchParams.get("period")).toBe("whole");

    // Choosing a filter must not close the disclosure under the reader.
    expect(await advanced.evaluate((el) => (el as HTMLDetailsElement).open)).toBe(
      true,
    );

    // Collapsing and re-opening keeps the chosen period, in state and in the URL.
    await summaryToggle.focus();
    await page.keyboard.press("Enter");
    await expect
      .poll(() => advanced.evaluate((el) => (el as HTMLDetailsElement).open))
      .toBe(false);
    expect(page.url()).toBe(urlAfterChoice);
    await expect(page.locator('[data-explorer-scope-summary="true"]')).toHaveText(
      /All history/,
    );

    await summaryToggle.focus();
    await page.keyboard.press("Enter");
    await expect
      .poll(() => advanced.evaluate((el) => (el as HTMLDetailsElement).open))
      .toBe(true);
    await expect(page.getByRole("radio", { name: "All history" })).toBeChecked();
  });

  test("the jump link focuses the results region", async ({ page }) => {
    await page.goto("/explore");
    await page.locator("#explorer-view-panel").waitFor({ timeout: 45_000 });

    const jump = page.locator('[data-explorer-jump-to-results="true"]');
    await expect(jump).toBeVisible();
    await jump.click();

    expect(await page.evaluate(() => window.location.hash)).toBe(
      "#explorer-results",
    );
    // The fragment target is focusable, so the link works for a keyboard reader
    // and not only for a pointer.
    await expect(page.locator("#explorer-results")).toBeFocused();
  });
});

test.describe("Explore - bounded provenance (R06)", () => {
  test("the table scrolls locally and the region is keyboard reachable", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 320, height: 844 });
    await page.goto("/explore?view=table");
    await page.locator("#explorer-view-panel").waitFor({ timeout: 45_000 });

    const region = page.locator('[data-explorer-table-region="true"]');
    await expect(region).toBeVisible();
    await expect(page.getByRole("region", { name: "Observed values table" })).toBeVisible();

    // Local scroll: the table is wider than its box, the document is not.
    const box = await region.evaluate((el) => ({
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
      overflowX: getComputedStyle(el).overflowX,
    }));
    expect(box.overflowX).toBe("auto");
    expect(box.scrollWidth).toBeGreaterThan(box.clientWidth);
    expect((await documentWidth(page)).scrollWidth).toBeLessThanOrEqual(
      320 + VIEWPORT_TOLERANCE,
    );

    // Keyboard: focusing the region and pressing ArrowRight scrolls it.
    await region.focus();
    await expect(region).toBeFocused();
    await page.keyboard.press("ArrowRight");
    await expect
      .poll(() => region.evaluate((el) => el.scrollLeft))
      .toBeGreaterThan(0);
    expect((await documentWidth(page)).scrollWidth).toBeLessThanOrEqual(
      320 + VIEWPORT_TOLERANCE,
    );
  });

  test("the generation id is wrapped in full, never truncated or clipped", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 320, height: 844 });
    await page.goto("/explore");
    await page.locator("#explorer-view-panel").waitFor({ timeout: 45_000 });

    const generation = page
      .locator("code")
      .filter({ hasText: /^[0-9a-f]{64}$/ })
      .first();
    await expect(generation).toBeVisible();

    // The whole identifier is in the document, and it fits its column instead of
    // being clipped: the element wraps rather than scrolling or overflowing.
    expect(
      (await generation.textContent())?.trim(),
    ).toMatch(/^[0-9a-f]{64}$/);
    const fits = await generation.evaluate((el) => ({
      wrap: getComputedStyle(el).overflowWrap,
      clientWidth: el.clientWidth,
      scrollWidth: el.scrollWidth,
      overflow: getComputedStyle(el).textOverflow,
    }));
    expect(fits.wrap).toBe("anywhere");
    expect(fits.scrollWidth).toBeLessThanOrEqual(fits.clientWidth + 1);
    expect(fits.overflow).not.toBe("ellipsis");

    // Nothing is clipped out of the document tree either.
    expect(await generation.isVisible()).toBe(true);
  });

  test("a long error path wraps inside the message", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 844 });
    await serveLongErrorPath(page);
    await page.goto("/explore");
    await page.waitForFunction(
      () => document.querySelector('[role="alert"]') !== null,
      undefined,
      { timeout: 45_000 },
    );

    const message = page.locator('[role="alert"] p').last();
    await expect(message).toContainText(/observed-asset-x{20,}\.json\.gz/);
    const fits = await message.evaluate((el) => ({
      clientWidth: el.clientWidth,
      scrollWidth: el.scrollWidth,
    }));
    expect(fits.scrollWidth).toBeLessThanOrEqual(fits.clientWidth + 1);
    expect((await documentWidth(page)).scrollWidth).toBeLessThanOrEqual(
      320 + VIEWPORT_TOLERANCE,
    );
  });
});

test.describe("Explore - filters reachable at zoom (R06)", () => {
  // 200% zoom of a 1280px-wide window: the effective CSS viewport is 640px, so
  // this is the stacked layout every zoomed reader gets.
  test.use({ viewport: { width: 640, height: 900 } });

  test("every filter is present and correctly labelled", async ({ page }) => {
    await page.goto("/explore");
    await page.locator("#explorer-view-panel").waitFor({ timeout: 45_000 });

    expect((await documentWidth(page)).scrollWidth).toBeLessThanOrEqual(
      640 + VIEWPORT_TOLERANCE,
    );

    // The primary choice is reachable without opening the disclosure.
    await expect(page.getByRole("radio", { name: "HDB" })).toBeVisible();
    await expect(page.getByRole("radio", { name: "Condo" })).toBeVisible();

    // The advanced choices are one disclosure away, each with a real label and
    // a visible group legend.
    await page.locator('[data-explorer-advanced="true"] > summary').click();
    // The published window ids and the historical eras are two labelled
    // groups; when no pack is published they collapse to one "Period" group.
    await expect(
      page.getByRole("group", { name: /(windows|period)/i }).first(),
    ).toBeVisible();
    await expect(
      page.getByRole("group", { name: "Sample size" }),
    ).toBeVisible();
    await expect(
      page.getByRole("radio", { name: "At least 150 sales" }),
    ).toBeVisible();
    await expect(
      page.getByRole("radio", { name: "Show thin samples" }),
    ).toBeVisible();
    await expect(page.getByRole("radio", { name: "Condo" })).toBeVisible();

    const radios = page.getByRole("radio");
    const count = await radios.count();
    expect(count).toBeGreaterThan(10);
    const unnamed = await radios.evaluateAll((elements) =>
      elements
        .map((element) => element.closest("label")?.textContent?.trim() ?? "")
        .filter((label) => label.length === 0).length,
    );
    expect(unnamed).toBe(0);
  });
});

/**
 * R09/F16: the explorer → fieldnote → explorer round trip.
 *
 * The reproduced defect: every row link carried only `property` and `period`, so
 * returning from a fieldnote silently reset the metric, sort, direction, search,
 * sample threshold and view. The contract is owned by `src/utils/area-links.ts`
 * (unit-tested in `tests/unit/area-links-contract.test.ts`); these journeys prove
 * the real UI writes it, reads it back and survives browser history.
 */
test.describe("Explore - fieldnote round trip (R09)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  /** The explorer query the fieldnote's return link points at. */
  async function returnTarget(page: Page): Promise<URL> {
    const back = page.getByRole("link", { name: /back to explore/i });
    // The link is pointed at the resolved selection after hydration.
    await expect(back).toHaveAttribute("href", /[?&]from=explore/);
    const href = await back.getAttribute("href");
    expect(href).not.toBeNull();
    return new URL(href as string, page.url());
  }

  test("the whole selection survives the round trip", async ({ page }) => {
    await page.goto(
      "/explore?property=hdb&period=year_2025&metric=median_psf&sort=median_psf&direction=desc&minSales=all&search=Bedok&view=table",
    );

    const table = page.getByRole("region", { name: "Observed values table" });
    await expect(table).toBeVisible({ timeout: 30_000 });

    // The row link carries the whole selection, not just the section.
    const rowLink = table.getByRole("link").first();
    const rowHref = await rowLink.getAttribute("href");
    expect(rowHref).not.toBeNull();
    const areaUrl = new URL(rowHref as string, page.url());
    expect(areaUrl.pathname).toMatch(/\/areas\/[a-z-]+$/);
    expect(areaUrl.searchParams.get("from")).toBe("explore");
    expect(areaUrl.searchParams.get("property")).toBe("hdb");
    expect(areaUrl.searchParams.get("period")).toBe("year_2025");
    expect(areaUrl.searchParams.get("metric")).toBe("median_psf");
    expect(areaUrl.searchParams.get("sort")).toBe("median_psf");
    expect(areaUrl.searchParams.get("direction")).toBe("desc");
    expect(areaUrl.searchParams.get("minSales")).toBe("all");
    expect(areaUrl.searchParams.get("search")).toBe("Bedok");
    expect(areaUrl.searchParams.get("view")).toBe("table");

    await rowLink.click();
    await expect(page).toHaveURL(/\/areas\/[a-z-]+\?/);

    // The fieldnote hands the same validated query back.
    const target = await returnTarget(page);
    expect(target.searchParams.get("property")).toBe("hdb");
    expect(target.searchParams.get("period")).toBe("year_2025");
    expect(target.searchParams.get("metric")).toBe("median_psf");
    expect(target.searchParams.get("sort")).toBe("median_psf");
    expect(target.searchParams.get("direction")).toBe("desc");
    expect(target.searchParams.get("minSales")).toBe("all");
    expect(target.searchParams.get("search")).toBe("Bedok");
    expect(target.searchParams.get("view")).toBe("table");

    await page.getByRole("link", { name: /back to explore/i }).click();
    await expect(page).toHaveURL(/\/explore\?/);

    // Every control comes back on the value the reader left.
    await expect(page.getByRole("radio", { name: "HDB" })).toBeChecked();
    await expect(
      page.getByRole("radio", { name: "2025 complete year" }),
    ).toBeChecked();
    // The table representation has no search or sort control of its own (they
    // live in the list header), so the selection itself is asserted on the
    // restored address bar and then read back through the list controls.
    await expect(page.getByRole("tab", { name: "Table" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    const restored = new URL(page.url()).searchParams;
    expect(restored.get("metric")).toBe("median_psf");
    expect(restored.get("sort")).toBe("median_psf");
    expect(restored.get("direction")).toBe("desc");
    expect(restored.get("minSales")).toBe("all");
    expect(restored.get("search")).toBe("Bedok");
    expect(restored.get("view")).toBe("table");

    await page.getByRole("tab", { name: "List" }).click();
    await expect(page.locator("#explorer-search")).toHaveValue("Bedok");
    await expect(page.locator("#explorer-sort")).toHaveValue("median_psf");
    await expect(
      page.getByRole("button", { name: /descending/i }),
    ).toBeVisible();
  });

  test("browser Back and Forward keep the restored context", async ({
    page,
  }) => {
    await page.goto(
      "/explore?property=hdb&period=year_2025&metric=volume&sort=volume&minSales=all&view=table",
    );
    const table = page.getByRole("region", { name: "Observed values table" });
    await expect(table).toBeVisible({ timeout: 30_000 });

    await table.getByRole("link").first().click();
    await expect(page).toHaveURL(/\/areas\//);

    const target = await returnTarget(page);
    expect(target.searchParams.get("metric")).toBe("volume");
    await page.getByRole("link", { name: /back to explore/i }).click();
    await expect(page.getByRole("tab", { name: "Table" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    // Back to the fieldnote, then forward onto the restored explorer state.
    await page.goBack();
    await expect(page).toHaveURL(/\/areas\//);
    await page.goForward();
    await expect(page).toHaveURL(/\/explore\?/);
    await expect(page.getByRole("tab", { name: "Table" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const restored = new URL(page.url()).searchParams;
    expect(restored.get("metric")).toBe("volume");
    expect(restored.get("minSales")).toBe("all");
    expect(restored.get("view")).toBe("table");

    await page.getByRole("tab", { name: "List" }).click();
    await expect(page.locator("#explorer-sort")).toHaveValue("volume");
  });

  test("an invalid return state is sanitised, never forwarded", async ({
    page,
  }) => {
    await page.goto(
      "/areas/tampines?from=explore&property=landed&period=%3Cscript%3E&metric=yield&minSales=lots&view=bogus&income=137777&loan=765432",
    );

    const target = await returnTarget(page);
    expect(target.origin).toBe(new URL(page.url()).origin);
    expect(target.pathname).toMatch(/\/explore$/);
    expect(target.searchParams.get("from")).toBe("explore");
    // Unsupported values and values the contract never carries are dropped.
    for (const key of [
      "property",
      "period",
      "metric",
      "minSales",
      "view",
      "income",
      "loan",
    ]) {
      expect(target.searchParams.has(key)).toBe(false);
    }
    for (const value of ["landed", "yield", "lots", "bogus", "137777", "765432"]) {
      expect(target.href).not.toContain(value);
    }

    // And the explorer lands on its documented defaults, not on a coerced
    // version of the rejected request.
    await page.getByRole("link", { name: /back to explore/i }).click();
    await expect(page.getByRole("radio", { name: "HDB" })).toBeChecked();
    const explorerUrl = new URL(page.url());
    for (const key of ["income", "loan", "metric", "minSales", "view", "search"]) {
      expect(explorerUrl.searchParams.has(key)).toBe(false);
    }
  });
});

/**
 * R09/F18: the legacy release check and the v2 pack are independent sources.
 *
 * The reproduced defect: `ExplorerWorkspace` returned a page-level "checking
 * whether the published assets share one generation" gate whenever the legacy
 * verification had not finished, so a stalled or unavailable
 * `dashboard-release.json` withheld a published v2 window it had nothing to do
 * with. The two families now resolve their own gates, and a national comparison
 * still only ever uses the generation that verified it.
 */
test.describe("Explore - independent data sources (R09)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  const V2_WINDOW = "ttm_2026_10";

  test("a published window renders while the legacy check is stalled", async ({
    page,
  }) => {
    let releaseLegacy: () => void = () => {};
    const legacyGate = new Promise<void>((resolve) => {
      releaseLegacy = resolve;
    });
    await page.route("**/data/dashboard-release.json", async (route) => {
      await legacyGate;
      await route.continue().catch(() => undefined);
    });

    await page.goto(`/explore?period=${V2_WINDOW}`);

    // The v2 window waits only for its own verified pack.
    await expect(areaList(page).getByRole("listitem")).toHaveCount(12, {
      timeout: 30_000,
    });
    // Its national value is the pack's own SG scope, never a legacy generation.
    await expect(
      page.getByText(/observed pack · SG · 12 months to 2026-10/).first(),
    ).toBeVisible();
    await expect(page.getByText(/dashboard_overview\.stats\./)).toHaveCount(0);
    // Scoped to `main` for the dev-toolbar shadow-root reason above.
    await expect(page.locator("main").getByText(/map_metrics\./)).toHaveCount(0);
    await expect(
      page.getByText(/Assets do not share one publication generation/i),
    ).toHaveCount(0);

    // A legacy selection still needs its own verification: it shows its own
    // gate rather than borrowing the v2 rows.
    await page.getByRole("radio", { name: "2025 complete year" }).check();
    await expect(
      page.getByRole("status").filter({ hasText: /Reading the published/ }),
    ).toBeVisible();
    await expect(areaList(page)).toHaveCount(0);

    // Resolving the stalled legacy source completes that window only.
    releaseLegacy();
    await expect(
      page.getByText(/map_metrics\.year_2025_hdb/).first(),
    ).toBeVisible({ timeout: 30_000 });
  });

  test("an unavailable legacy source keeps v2 rows and its own error gate", async ({
    page,
  }) => {
    await page.route("**/data/dashboard-release.json", (route) =>
      route.fulfill({
        status: 503,
        contentType: "text/plain",
        body: "service unavailable",
      }),
    );

    await page.goto(`/explore?period=${V2_WINDOW}`);
    await expect(areaList(page).getByRole("listitem")).toHaveCount(12, {
      timeout: 30_000,
    });
    await expect(
      page.getByText(/observed pack · SG · 12 months to 2026-10/).first(),
    ).toBeVisible();
    await expect(
      page.getByText(/National comparison could not be verified/i),
    ).toHaveCount(0);

    // The legacy era is the one that cannot be verified here, and it says so
    // with its own retry — it never blocks or relabels the v2 window.
    await page.getByRole("radio", { name: "2025 complete year" }).check();
    const alert = page.getByRole("alert").filter({
      hasText: /could not be loaded/i,
    });
    await expect(alert).toBeVisible({ timeout: 30_000 });
    await expect(
      alert.getByRole("button", { name: "Try again" }),
    ).toBeVisible();
    await expect(page.getByText(/map_metrics\.year_2025_hdb/)).toHaveCount(0);
  });
});
