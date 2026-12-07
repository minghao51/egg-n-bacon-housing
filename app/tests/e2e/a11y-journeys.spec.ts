import { test, expect, type Locator, type Page } from "@playwright/test";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { gunzipSync, gzipSync } from "node:zlib";

import { waitForIslandsHydrated } from "./utils/hydration";

/**
 * R11/F19 — accessible regression journeys.
 *
 * This spec is the *journey* layer: it walks real keyboard paths through the
 * explorer, the research map, the fieldnote, the decision tools, Compare Areas,
 * the segment investigate tab, the catalog and the study evidence disclosures,
 * and it asserts what happens to focus on the way. Functional behaviour of the
 * same surfaces is already covered by the per-slice specs (`explore.spec.ts`,
 * `explorer-map.spec.ts`, `areas.spec.ts`, `research/*.spec.ts`,
 * `dashboard/leaderboard.spec.ts`, `catalog.spec.ts`,
 * `analytics/layout-budget.spec.ts`, `integration.spec.ts`); nothing here
 * restates those assertions — each case below covers a path those specs do not
 * walk, or a focus/contrast property they do not measure.
 *
 * Deliberate limits:
 * - This is regression evidence, not a WCAG certification. No automated
 *   accessibility engine was added (no new dependency is approved in this
 *   programme); the contrast check is a computed-style ratio over the text that
 *   is actually rendered, and the keyboard checks press real keys.
 * - The two shortfalls the first R11 pass documented — the catalog's
 *   dark-theme colour leftovers and the 320px overflow on `/` and
 *   `/research/map` — are fixed by the R11 follow-up
 *   (`docs/plans/2026-12-04-r11-followups-report.md`) and are therefore
 *   asserted, not excluded. No surface is skipped by name any more.
 * - Full page navigations reset focus to `<body>` in every browser. The
 *   journeys assert that this is the only focus reset and that the skip link is
 *   the first stop afterwards, instead of pretending focus can be preserved
 *   across a document load.
 */

const AREA_LIST = "Planning areas";

function areaList(page: Page): Locator {
  return page.getByRole("list", { name: AREA_LIST });
}

/** `tag#id "visible text"` for the focused element — stable in assertions. */
async function focused(page: Page): Promise<string> {
  return page.evaluate(() => {
    const element = document.activeElement;
    if (element === null) return "none";
    if (element === document.body) return "body";
    const label =
      element.getAttribute("aria-label") ??
      (element.textContent ?? "").trim().replace(/\s+/g, " ");
    return `${element.tagName.toLowerCase()} "${label.slice(0, 60)}"`;
  });
}

/** True when the browser reset focus to the document after a navigation. */
async function focusWasResetByNavigation(page: Page): Promise<boolean> {
  return page.evaluate(() => document.activeElement === document.body);
}

/**
 * Press Tab from the current focus until `predicate` matches, or fail after a
 * bounded number of stops. Walks the real tab order — never `focus()` — so a
 * control that is only reachable by script fails the journey.
 */
async function tabUntil(
  page: Page,
  predicate: string,
  description: string,
  maxTabs = 40,
): Promise<void> {
  for (let index = 0; index < maxTabs; index += 1) {
    const matched = await page.evaluate((selector) => {
      const active = document.activeElement;
      return active !== null && active.matches(selector);
    }, predicate);
    if (matched) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`tab order never reached ${description} within ${maxTabs} stops`);
}

async function documentOverflow(page: Page): Promise<number> {
  return page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );
}

/** Wait for an island to finish hydrating (Astro removes `ssr`). */
async function waitForHydration(page: Page, component: string): Promise<void> {
  const island = page.locator(`astro-island[component-url*="${component}"]`);
  await expect(island).toHaveCount(1);
  await expect
    .poll(() => island.evaluate((element) => !element.hasAttribute("ssr")), {
      timeout: 30_000,
    })
    .toBe(true);
}

test.describe("Explorer keyboard journeys (R11)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("the view tabs follow the tab pattern and never drop focus", async ({
    page,
  }) => {
    await page.goto("/explore");
    const list = page.getByRole("tab", { name: "List" });
    await expect(list).toBeVisible({ timeout: 45_000 });

    // Roving tabindex: only the selected view is a tab stop.
    await expect(page.getByRole("tab")).toHaveCount(3);
    await expect(list).toHaveAttribute("tabindex", "0");
    await expect(page.getByRole("tab", { name: "Map" })).toHaveAttribute(
      "tabindex",
      "-1",
    );

    // Reach the tablist through the tab order (the settings rail sits before
    // it), then switch views with the arrow keys only.
    await page.getByRole("button", { name: "Reset settings" }).focus();
    await tabUntil(page, '[role="tab"][id="explorer-tab-list"]', "the List tab");
    await expect(list).toBeFocused();

    await page.keyboard.press("ArrowRight");
    const map = page.getByRole("tab", { name: "Map" });
    await expect(map).toBeFocused();
    await expect(map).toHaveAttribute("aria-selected", "true");
    await expect(map).toHaveAttribute("tabindex", "0");
    await expect(list).toHaveAttribute("aria-selected", "false");
    // The panel is the one the selected tab names, and the map it reveals
    // arrives without focus moving out of the tablist.
    await expect(page.getByRole("tabpanel")).toHaveAttribute(
      "aria-labelledby",
      "explorer-tab-map",
    );
    await expect(map).toBeFocused();

    await page.keyboard.press("End");
    const table = page.getByRole("tab", { name: "Table" });
    await expect(table).toBeFocused();
    await expect(table).toHaveAttribute("aria-selected", "true");
    await expect(
      page.getByRole("region", { name: "Observed values table" }),
    ).toBeVisible({ timeout: 30_000 });

    await page.keyboard.press("Home");
    await expect(list).toBeFocused();
    await expect(list).toHaveAttribute("aria-selected", "true");
    await expect(areaList(page).getByRole("listitem").first()).toBeVisible({
      timeout: 30_000,
    });

    // Nothing in a background layer took focus along the way.
    expect(await focused(page)).toContain("List");
  });

  test("a row opens its fieldnote and the return link comes back by keyboard", async ({
    page,
  }) => {
    await page.goto("/explore?property=hdb&period=year_2025");
    await expect(areaList(page).getByRole("listitem").first()).toBeVisible({
      timeout: 45_000,
    });

    // Keyboard-only: search field → sample rule → results group → first row.
    await page.getByLabel("Search planning areas").focus();
    await tabUntil(
      page,
      '#explorer-view-panel a[href*="/areas/"]',
      "the first area link",
    );
    const rowLink = page.locator('#explorer-view-panel a[href*="/areas/"]').first();
    await expect(rowLink).toBeFocused();
    // The focused row link shows a focus ring (the global focus-visible rule).
    await expect(rowLink).toHaveCSS("outline-style", "solid");

    const href = await rowLink.getAttribute("href");
    expect(href).not.toBeNull();
    await page.keyboard.press("Enter");

    await expect(page).toHaveURL(/\/areas\/[a-z-]+\?/);
    expect(new URL(page.url()).searchParams.get("from")).toBe("explore");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    // A document load resets focus to the body; the skip link is the first
    // stop afterwards, so a keyboard reader can leave the header immediately.
    expect(await focusWasResetByNavigation(page)).toBe(true);
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();

    // The return link is a real link and it hands the whole selection back.
    const back = page.getByRole("link", { name: /back to explore/i });
    await expect(back).toHaveAttribute("href", /[?&]from=explore/);
    await back.focus();
    await page.keyboard.press("Enter");

    await expect(page).toHaveURL(/\/explore\?/);
    await expect(page.getByRole("radio", { name: "HDB" })).toBeChecked();
    await expect(
      page.getByRole("radio", { name: "2025 complete year" }),
    ).toBeChecked();
    await expect(areaList(page).getByRole("listitem").first()).toBeVisible({
      timeout: 45_000,
    });
  });

  test("the map view is selectable and its area links are keyboard operable", async ({
    page,
  }) => {
    await page.goto("/explore?view=map&period=year_2025");
    const figure = page.getByRole("figure");
    const shapes = figure.locator('a[href*="/areas/"]');
    await expect(shapes.first()).toBeVisible({ timeout: 45_000 });

    // The map is the alternative representation of the same rows: every area
    // in the current section is a focusable link with an accessible name.
    await expect(shapes).toHaveCount(31);
    const angMoKio = figure.getByRole("link", { name: /Ang Mo Kio/ });
    await expect(angMoKio).toHaveCount(1);
    await angMoKio.focus();
    await expect(angMoKio).toBeFocused();
    // Focus is visible: the outline thickens on the focused shape.
    await expect(angMoKio.locator("path")).toHaveAttribute("stroke-width", "3");

    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/areas\/ang-mo-kio\?/);
    expect(new URL(page.url()).searchParams.get("view")).toBe("map");
    expect(new URL(page.url()).searchParams.get("from")).toBe("explore");

    // Returning by keyboard restores the map representation, not the list.
    const back = page.getByRole("link", { name: /back to explore/i });
    await expect(back).toHaveAttribute("href", /[?&]view=map/);
    await back.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("tab", { name: "Map" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(shapes.first()).toBeVisible({ timeout: 45_000 });
    expect(await focusWasResetByNavigation(page)).toBe(true);
  });
});

test.describe("Fieldnote history keyboard retry (R11)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("load, failure, retry and re-verify keep the reader in place", async ({
    page,
  }) => {
    await page.goto("/areas/punggol");
    await waitForHydration(page, "AreaHistoryPanel");
    const load = page.locator("[data-history-load]");
    await expect(load).toBeVisible({ timeout: 30_000 });

    // Loading state: the initial load is announced in a status region while it
    // verifies. The gate makes the in-flight window deterministic instead of
    // racing a fixed delay; releasing it resumes the real request.
    let releasePayload: () => void = () => {};
    const payloadGate = new Promise<void>((resolve) => {
      releasePayload = resolve;
    });
    await page.route("**/area-monthly-hdb.json.gz", async (route) => {
      await payloadGate;
      await route.continue().catch(() => undefined);
    });
    await load.focus();
    await page.keyboard.press("Enter");
    const status = page.locator('[data-history-loading][role="status"]');
    await expect(status).toBeVisible();
    await expect(status).toContainText(/Verifying the monthly payload/i);

    // Success hand-off: the load button is gone, so focus moves to the named,
    // scrollable table region rather than falling to the body.
    releasePayload();
    await page.unroute("**/area-monthly-hdb.json.gz");
    const region = page.getByRole("region", {
      name: "Monthly history table for Punggol",
    });
    await expect(region).toBeVisible({ timeout: 30_000 });
    await expect(region).toBeFocused();
    // The region is scrollable from the keyboard (the table is wider than the
    // column on a narrow screen).
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(region).toBeVisible();
    await region.evaluate((element) => {
      element.scrollLeft = 0;
    });
    await page.keyboard.press("ArrowRight");
    await expect
      .poll(() => region.evaluate((element) => element.scrollLeft))
      .toBeGreaterThan(0);
    await page.setViewportSize({ width: 1440, height: 1000 });

    // Initial failure: the notice is a live alert and the Retry control takes
    // focus, so the keyboard path continues exactly where the reader is.
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await page.route("**/area-monthly-hdb.json.gz", (route) => route.abort());
    await page.goto("/areas/punggol");
    await waitForHydration(page, "AreaHistoryPanel");
    const secondLoad = page.locator("[data-history-load]");
    await expect(secondLoad).toBeVisible({ timeout: 30_000 });
    await secondLoad.focus();
    await page.keyboard.press("Enter");
    const alert = page.locator('[role="alert"]').filter({
      hasText: /Monthly history unavailable/i,
    });
    await expect(alert).toBeVisible({ timeout: 30_000 });
    await expect(page.locator("[data-history-error]")).toContainText(
      /Failed to fetch|verified monthly history/i,
    );
    const retry = page.locator("[data-history-retry]");
    await expect(retry).toBeFocused();

    // Retry by keyboard alone completes the panel and hands focus on again.
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await page.keyboard.press("Enter");
    await expect(page.locator("[data-history-table]")).toBeVisible({
      timeout: 30_000,
    });
    await expect(
      page.getByRole("region", { name: "Monthly history table for Punggol" }),
    ).toBeFocused();

    // A rejected re-verification keeps the verified rows, is announced, and
    // never steals focus from the control the reader used.
    await page.route("**/data/dashboard-release-v2.json", (route) =>
      route.fulfill({
        status: 503,
        contentType: "text/plain",
        body: "service unavailable",
      }),
    );
    const refresh = page.locator("[data-history-refresh]");
    await refresh.focus();
    await page.keyboard.press("Enter");
    const refreshAlert = page.locator('[role="alert"]').filter({
      hasText: /last verified values/i,
    });
    await expect(refreshAlert).toBeVisible({ timeout: 30_000 });
    await expect(refresh).toBeFocused();
    await expect(page.locator("[data-history-table]")).toBeVisible();
    // The announced notice is not itself a focusable overlay: nothing inside
    // the closed failure notice holds focus.
    expect(await focused(page)).not.toContain("Retry verification");
  });

  test("a verified empty history response lands focus on its own named region", async ({
    page,
  }) => {
    // A verified response that carries no series for this area is a revealed
    // surface too, and the load control is gone by then. The fixture is honest:
    // the payload is the published payload with Punggol's series removed,
    // gzipped and re-pinned in *both* places the client verifies — the asset
    // entry (bytes + sha256) and the generation identity's role hash, whose
    // hash covers those asset entries — so it is a genuinely verifiable
    // manifest that publishes an empty series, not a tampered one. Every other
    // asset and input is untouched.
    type ManifestAsset = {
      role: string;
      path: string;
      bytes: number;
      sha256: string;
    };
    type ManifestIdentity = {
      schemaVersion: string;
      methodVersion: string;
      cutoffMonth: string;
      inputs: Record<string, unknown>;
      roles: Record<string, string>;
    };
    type Manifest = {
      assets: ManifestAsset[];
      identity: ManifestIdentity;
      generation: string;
    };

    /** Same canonical form as `canonicalJson` in observed-pack-loader.ts. */
    const canonical = (value: unknown): string => {
      if (value === null || typeof value !== "object") {
        return JSON.stringify(value);
      }
      if (Array.isArray(value)) {
        return `[${value.map((item) => canonical(item)).join(",")}]`;
      }
      const entries = Object.keys(value as Record<string, unknown>)
        .sort((left, right) => left.localeCompare(right))
        .map(
          (key) =>
            `${JSON.stringify(key)}:${canonical(
              (value as Record<string, unknown>)[key],
            )}`,
        );
      return `{${entries.join(",")}}`;
    };

    const release = JSON.parse(
      readFileSync(join("public", "data", "dashboard-release-v2.json"), "utf8"),
    ) as Manifest;
    const asset = release.assets.find(
      (entry) => entry.role === "area-monthly-hdb",
    );
    expect(asset).toBeTruthy();
    const published = JSON.parse(
      gunzipSync(readFileSync(join("public", "data", asset!.path))).toString(
        "utf8",
      ),
    ) as {
      series: { geographyId: string }[];
      geographies: { areaCount: number };
    };
    const before = published.series.length;
    published.series = published.series.filter(
      (entry) => entry.geographyId !== "PUNGGOL",
    );
    expect(published.series.length).toBe(before - 1);
    // The payload's declared area count must agree with the series it ships;
    // the loader rejects an internally inconsistent payload, so the fixture
    // keeps it consistent rather than weakening that check.
    published.geographies.areaCount -= 1;
    const synthetic = gzipSync(Buffer.from(JSON.stringify(published)));
    const sha256 = createHash("sha256").update(synthetic).digest("hex");
    const byteLength = synthetic.byteLength;

    await page.route("**/data/dashboard-release-v2.json", async (route) => {
      // Read the published manifest from disk rather than re-fetching it: the
      // fixture must describe the same release the assertions below assume.
      const manifest = JSON.parse(
        readFileSync(join("public", "data", "dashboard-release-v2.json"), "utf8"),
      ) as Manifest;
      manifest.assets = manifest.assets.map((entry) =>
        entry.role === "area-monthly-hdb"
          ? { ...entry, bytes: byteLength, sha256 }
          : entry,
      );
      const identity: ManifestIdentity = {
        ...manifest.identity,
        inputs: Object.fromEntries(
          Object.entries(manifest.identity.inputs).sort(([a], [b]) =>
            a.localeCompare(b),
          ),
        ),
        roles: Object.fromEntries(
          [
            ...Object.entries(manifest.identity.roles).filter(
              ([role]) => role !== "area-monthly-hdb",
            ),
            ["area-monthly-hdb", sha256],
          ].sort(([a], [b]) => a.localeCompare(b)),
        ),
      };
      manifest.identity = identity;
      manifest.generation = createHash("sha256")
        .update(
          new TextEncoder().encode(
            canonical({
              schemaVersion: identity.schemaVersion,
              methodVersion: identity.methodVersion,
              cutoffMonth: identity.cutoffMonth,
              inputs: identity.inputs,
              roles: identity.roles,
            }),
          ),
        )
        .digest("hex");
      await route.fulfill({ json: manifest });
    });
    await page.route("**/area-monthly-hdb.json.gz", (route) =>
      route.fulfill({ body: synthetic, contentType: "application/gzip" }),
    );

    await page.goto("/areas/punggol");
    await waitForHydration(page, "AreaHistoryPanel");
    const load = page.locator("[data-history-load]");
    await expect(load).toBeVisible({ timeout: 30_000 });
    await load.focus();
    await page.keyboard.press("Enter");

    const empty = page.getByRole("region", {
      name: "Monthly history for Punggol: no monthly series published",
    });
    await expect(empty).toBeVisible({ timeout: 30_000 });
    await expect(page.locator("[data-history-empty]")).toBeVisible();
    await expect(page.locator("[data-history-table]")).toHaveCount(0);
    await expect(page.locator("[data-history-error]")).toHaveCount(0);
    // The verified-empty region is the success hand-off target, so the reader is
    // not dropped on the document body when there is nothing to tabulate.
    await expect(empty).toBeFocused();
    // And it stays in the tab order: the next Tab leaves it for the next control.
    await page.keyboard.press("Tab");
    expect(
      await page.evaluate(
        () =>
          document.activeElement?.getAttribute("data-history-region") === null,
      ),
    ).toBe(true);
    await page.unrouteAll({ behavior: "ignoreErrors" });
  });
});

test.describe("Tools switching keyboard (R11)", () => {
  test("the narrow tool select switches tools without losing focus", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/research/tools");
    const select = page.locator("#tool-select");
    await expect(select).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("tab", { name: /Financing scenario/ })).toBeHidden();

    await select.focus();
    await expect(select).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect.poll(() => select.inputValue()).toBe("lease");
    await expect(page.getByText("74–79 years")).toBeVisible();
    expect(new URL(page.url()).searchParams.get("tool")).toBe("lease");
    // Switching tools is an in-page disclosure: focus stays on the control.
    await expect(select).toBeFocused();
    expect(await documentOverflow(page)).toBeLessThanOrEqual(1);
  });
});

test.describe("Non-first-row selection (R11)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("a later leaderboard row selects its own area from the keyboard", async ({
    page,
  }) => {
    await page.goto("/dashboard/leaderboard");
    const rows = page.locator("tbody tr");
    await expect(rows.first()).toBeVisible({ timeout: 45_000 });

    // A row that is neither first nor second: selecting it must not fall back
    // to the first area (A11Y-1's historical dead end).
    const third = rows.nth(2);
    const areaKey = await third.getAttribute("data-area");
    expect(areaKey).not.toBe("");
    const firstKey = await rows.first().getAttribute("data-area");
    expect(areaKey).not.toBe(firstKey);

    const selectButton = third.getByRole("button", { name: /^Select / });
    await selectButton.focus();
    await page.keyboard.press("Enter");

    await expect(
      page.getByRole("heading", { name: "Selected Area" }),
    ).toBeVisible();
    await expect
      .poll(() => new URL(page.url()).searchParams.get("area"))
      .toBe(areaKey);
    // The control that selected the row keeps focus, so a reader can move on to
    // the next row without hunting through the page again.
    await expect(selectButton).toBeFocused();
  });

  test("a later segment area selects its own area from the keyboard", async ({
    page,
  }) => {
    await page.goto("/research/segments?tab=investigate&segment=large_size_stable");
    const buttons = page.getByRole("button", { name: /^Select / });
    await expect(buttons.first()).toBeVisible({ timeout: 45_000 });

    // The third declared area, so the panel cannot be showing it already.
    const target = buttons.nth(2);
    const areaName = ((await target.textContent()) ?? "")
      .replace(/^Select\s*/, "")
      .trim();
    expect(areaName).not.toBe("");

    await target.focus();
    await page.keyboard.press("Enter");
    await expect
      .poll(() => new URL(page.url()).searchParams.get("area"))
      .toBe(areaName.toUpperCase());
    await expect(
      page.getByRole("heading", { name: `${areaName} / selected research area` }),
    ).toBeVisible();
    await expect(target).toBeFocused();
  });
});

test.describe("Catalog keyboard journeys (R11)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("search, sorting and dataset links are keyboard operable", async ({
    page,
  }) => {
    await page.goto("/catalog/platinum/unified_dataset");
    const search = page.getByLabel("Search schema fields");
    await search.scrollIntoViewIfNeeded();
    await waitForHydration(page, "SchemaTable");
    await expect(search).toBeVisible();

    // Typing narrows the table and keeps focus in the search field.
    await search.focus();
    await page.keyboard.type("median");
    await expect.poll(() => search.inputValue()).toBe("median");
    await expect(search).toBeFocused();

    // The sort control is reached by walking the tab order from the search
    // field — `focus()` alone would prove nothing about reachability.
    const sort = page.getByRole("button", { name: /^Field|^Name/ }).first();
    await expect(sort).toBeVisible();
    await tabUntil(page, "th button", "a sortable schema header");
    await expect(sort).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(
      sort.locator("xpath=ancestor::th[1]"),
    ).toHaveAttribute("aria-sort", /ascending|descending/);
    await expect(sort).toBeFocused();

    // The catalog has no dialog layer today (0 `role="dialog"`, 0 `details` on
    // every catalog route — see the R11 report); what it does expose is a search
    // field, sortable headers, links and the lineage graph. The dataset links
    // stay reachable from the keyboard; the layer table hydrates on view.
    await page.goto("/catalog/platinum");
    const datasetLink = page
      .locator('a[href$="/catalog/platinum/unified_dataset"]')
      .first();
    await datasetLink.scrollIntoViewIfNeeded();
    await waitForHydration(page, "DatasetTable");
    await expect(datasetLink).toBeVisible({ timeout: 30_000 });
    // Walked to by Tab from the dataset search field, not focused by script.
    await page.getByLabel("Search datasets").focus();
    await tabUntil(
      page,
      'a[href$="/catalog/platinum/unified_dataset"]',
      "the unified_dataset link",
    );
    await expect(datasetLink).toBeFocused();
    expect(await documentOverflow(page)).toBeLessThanOrEqual(1);
  });

  test("a dialog closes on Escape, restores focus and leaves no focus behind", async ({
    page,
  }) => {
    // The leaderboard metric guide is the dialog stack's deepest single-dialog
    // path; the segment guide and the mobile filters sheet are covered by
    // `integration.spec.ts` for open/trap/restore, so this case adds only what
    // that spec does not: Shift+Tab wrapping backwards and the closed state.
    await page.goto("/dashboard/leaderboard");
    // Activating the trigger before the island attaches does nothing, which dev
    // mode reaches routinely because it serves an unbundled module graph.
    await waitForIslandsHydrated(page);
    const trigger = page.getByRole("button", {
      name: "View metric definitions",
    });
    await expect(trigger).toBeVisible({ timeout: 45_000 });
    await trigger.focus();
    await page.keyboard.press("Enter");

    const dialog = page.getByRole("dialog", { name: /Metric Definitions/ });
    await expect(dialog).toBeVisible();
    const inside = (): Promise<boolean> =>
      page.evaluate(() => {
        const panel = document.querySelector('[role="dialog"]');
        return panel !== null && panel.contains(document.activeElement);
      });
    expect(await inside()).toBe(true);

    // Backwards wrap from the first stop lands on the last one, still inside.
    await page.evaluate(() => {
      const panel = document.querySelector('[role="dialog"]');
      const first = panel?.querySelector<HTMLElement>(
        'a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])',
      );
      first?.focus();
    });
    await page.keyboard.press("Shift+Tab");
    expect(await inside()).toBe(true);
    expect(await focused(page)).toContain("Got it, thanks!");

    // While open, the covered page is not focusable through the tab order.
    for (let index = 0; index < 4; index += 1) {
      await page.keyboard.press("Tab");
      expect(await inside()).toBe(true);
    }

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
    // No background focus is left inside the closed overlay: the dialog is out
    // of the document, and the page behind it is reachable again.
    expect(
      await page.evaluate(() => document.querySelector('[role="dialog"]') === null),
    ).toBe(true);
    await page.keyboard.press("Tab");
    expect(await inside()).toBe(false);
  });
});

test.describe("Article evidence disclosures (R11)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  test("a disclosure opens and closes from the keyboard and keeps focus", async ({
    page,
  }) => {
    await page.goto("/analytics/findings");
    const disclosure = page
      .locator("article details[data-evidence-disclosure]")
      .first();
    await expect(disclosure).toHaveCount(1, { timeout: 30_000 });
    const summary = disclosure.locator("summary");
    await summary.scrollIntoViewIfNeeded();
    await summary.focus();
    await expect(summary).toBeFocused();

    // Enter opens it (native `<details>`), the evidence table becomes visible,
    // and focus stays on the summary.
    await page.keyboard.press("Enter");
    await expect(disclosure).toHaveJSProperty("open", true);
    await expect(disclosure.locator("table").first()).toBeVisible();
    await expect(summary).toBeFocused();

    // Enter closes it again: the body is hidden and focus is unchanged.
    await page.keyboard.press("Enter");
    await expect(disclosure).toHaveJSProperty("open", false);
    await expect(disclosure.locator("table").first()).toBeHidden();
    await expect(summary).toBeFocused();

    // Space is the second native toggle, and it behaves the same way.
    await page.keyboard.press(" ");
    await expect(disclosure).toHaveJSProperty("open", true);
    await expect(summary).toBeFocused();
  });
});

test.describe("Responsive widths and zoom (R11)", () => {
  // 320px is the WCAG 1.4.10 reflow width and 390/768 are the phone and tablet
  // breakpoints the layout uses. 640px is a *viewport proxy* for a 200% browser
  // zoom of a 1280px window: it reproduces the stacked layout a zoomed reader
  // gets, but it is not an actual zoom change, so it does not exercise zoom
  // rounding, per-tab zoom or OS-level magnification.
  const WIDTHS = [320, 390, 640, 768] as const;
  // No route is excluded any more: the two surfaces that used to overflow at
  // 320px (the Overview composition controls and the research map's
  // metric/period/type controls) are fixed by the R11 follow-up and asserted
  // here beside every other journey surface.

  const ROUTES = [
    "/explore",
    "/explore?view=map&period=year_2025",
    "/explore?view=table",
    "/areas/punggol",
    "/research/tools",
    "/research/map",
    "/dashboard/leaderboard",
    "/analytics/findings",
    "/catalog/platinum/unified_dataset",
    "/",
  ] as const;

  for (const width of WIDTHS) {
    test(`every R11 journey surface reflows at ${width}px`, async ({ page }) => {
      await page.setViewportSize({
        width,
        height: width >= 768 ? 1024 : 844,
      });
      for (const route of ROUTES) {
        await page.goto(route);
        // Give the largest island the chance to render before measuring; the
        // map geometry is 2 MB on a cold cache.
        await page.waitForTimeout(route.includes("view=map") ? 2_500 : 700);
        expect(
          await documentOverflow(page),
          `${route} at ${width}px must not scroll sideways`,
        ).toBeLessThanOrEqual(1);
      }
    });
  }

  /**
   * The two routes the first R11 pass had to exclude. They are now measured on
   * their own controls, not just on the document: before the fix `/` overflowed
   * 320px by 31px (composition segmented groups 262/245px wide) and
   * `/research/map` by 49px (area row 290px, period group 284px, Spatial
   * details 324px). Every one of those controls must now fit the column.
   */
  test("the two formerly overflowing surfaces fit 320px control by control", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 320, height: 844 });

    const fitsViewport = async (selector: string): Promise<number> =>
      page.evaluate((css) => {
        const element = document.querySelector(css);
        if (element === null) return Number.POSITIVE_INFINITY;
        return Math.round(element.getBoundingClientRect().right);
      }, selector);

    // `/` — the Market Snapshot composition controls.
    await page.goto("/");
    await page.waitForTimeout(1_200);
    expect(await documentOverflow(page)).toBeLessThanOrEqual(1);
    for (const selector of [
      '[aria-label="Period"]',
      '[aria-label="Type"]',
    ]) {
      expect(await fitsViewport(selector), `${selector} fits 320px`).toBeLessThanOrEqual(
        320,
      );
    }
    // The donut no longer clips its labels: below a ~420px column the outside
    // labels are omitted, the ring stays inside the column, and the counts stay
    // available in the "View as a table" disclosure beside it. Both halves are
    // asserted — an omitted label is only acceptable because the numbers remain.
    const chart = page.locator("svg.recharts-surface").first();
    await expect(chart).toBeVisible({ timeout: 30_000 });
    expect(
      Math.round((await chart.boundingBox())?.width ?? 0),
    ).toBeLessThanOrEqual(320);
    await expect(page.locator(".recharts-pie-label-text")).toHaveCount(0);

    const pieCounts = page
      .locator("details")
      .filter({ has: page.getByText("View as a table") })
      .filter({ hasText: "Condominium" })
      .first();
    await expect(pieCounts).toHaveCount(1);
    await pieCounts.locator("summary").click();
    await expect(pieCounts).toHaveJSProperty("open", true);
    const rows = pieCounts.locator("tbody tr");
    await expect(rows).toHaveCount(3);
    for (const name of ["HDB", "Condominium", "EC"]) {
      const row = rows.filter({ hasText: name }).first();
      await expect(row).toBeVisible();
      const count = ((await row.locator("td").textContent()) ?? "").replace(
        /,/g,
        "",
      );
      expect(Number(count), `${name} count is published in the table`).toBeGreaterThan(
        0,
      );
    }

    // The omission is width-scoped, not permanent: at a wide column the same
    // chart renders its outside labels again.
    await page.setViewportSize({ width: 768, height: 900 });
    await page.goto("/");
    await page.waitForTimeout(1_200);
    await expect(page.locator(".recharts-pie-label-text").first()).toBeVisible({
      timeout: 30_000,
    });
    await page.setViewportSize({ width: 320, height: 844 });

    // `/research/map` — the metric/period/type bar and the Spatial disclosure.
    await page.goto("/research/map");
    await page.waitForTimeout(2_500);
    expect(await documentOverflow(page)).toBeLessThanOrEqual(1);
    for (const selector of [
      "#map-metric-select",
      "#map-area-select",
      '[aria-label="Period"]',
      '[aria-label="Type"]',
    ]) {
      expect(await fitsViewport(selector), `${selector} fits 320px`).toBeLessThanOrEqual(
        320,
      );
    }
    const spatial = page
      .locator("details", { has: page.getByText("Spatial", { exact: true }) })
      .first();
    await expect(spatial).toBeVisible();
    expect(
      Math.round((await spatial.boundingBox())?.width ?? 0),
    ).toBeLessThanOrEqual(320);
  });

  test("a long unbroken search token wraps instead of widening the page", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 320, height: 844 });
    const token = "x".repeat(80);
    await page.goto(`/explore?search=${token}`);
    await page.locator("#explorer-view-panel").waitFor({ timeout: 45_000 });
    expect(await documentOverflow(page)).toBeLessThanOrEqual(1);
  });
});

/**
 * Required contrast (R11).
 *
 * There is no approved automated-accessibility dependency, so this measures the
 * rendered colours itself with the WCAG relative-luminance formula: every
 * visible text node (size-aware: 4.5:1 for normal text, 3:1 for large) and the
 * focus ring of a keyboard-focused control (3:1, non-text UI).
 *
 * The catalog routes are included since the R11 follow-up replaced their
 * dark-theme colour leftovers with a light-theme palette; the layer headings,
 * status badges and DAG node labels also get their own explicit assertions
 * below, because a generic scan cannot state what a fixed surface must measure.
 */
test.describe("Required contrast (R11)", () => {
  test.use({ viewport: { width: 1440, height: 1000 } });

  const PAGES = [
    "/",
    "/explore",
    "/explore?view=table",
    "/areas/punggol",
    "/research/tools",
    "/research/map",
    "/dashboard/leaderboard",
    "/analytics/findings",
    "/catalog",
    "/catalog/silver",
    "/catalog/platinum/unified_dataset",
  ] as const;

  test("text on every journey surface meets the AA ratio", async ({ page }) => {
    for (const route of PAGES) {
      await page.goto(route);
      await page.waitForTimeout(
        route === "/research/map" ? 2_500 : route === "/catalog" ? 2_200 : 900,
      );
      const violations = await page.evaluate(() => {
        const parse = (value: string): [number, number, number, number] | null => {
          const match = value.match(
            /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)/,
          );
          if (match === null) return null;
          return [
            Number(match[1]),
            Number(match[2]),
            Number(match[3]),
            match[4] === undefined ? 1 : Number(match[4]),
          ];
        };
        const luminance = (rgb: number[]): number => {
          const [r, g, b] = rgb.slice(0, 3).map((channel) => {
            const scaled = channel / 255;
            return scaled <= 0.03928
              ? scaled / 12.92
              : Math.pow((scaled + 0.055) / 1.055, 2.4);
          });
          return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        };
        const ratio = (a: number[], b: number[]): number => {
          const [high, low] = [luminance(a), luminance(b)].sort(
            (x, y) => y - x,
          );
          return (high + 0.05) / (low + 0.05);
        };
        /** The first painted background behind an element (composited on white). */
        const backgroundOf = (element: Element): number[] => {
          let node: Element | null = element;
          while (node !== null && node !== document.documentElement) {
            const style = getComputedStyle(node);
            const background = parse(style.backgroundColor);
            if (background !== null && background[3] > 0.5) {
              return background;
            }
            if (background !== null && background[3] > 0.05) {
              const alpha = background[3];
              return [
                background[0] * alpha + 255 * (1 - alpha),
                background[1] * alpha + 255 * (1 - alpha),
                background[2] * alpha + 255 * (1 - alpha),
                1,
              ];
            }
            node = node.parentElement;
          }
          return [255, 255, 255, 1];
        };
        const failures: string[] = [];
        const seen = new Set<string>();
        const candidates = document.querySelectorAll(
          "p, li, h1, h2, h3, h4, a, button, label, summary, code, dt, dd, td, th, caption, legend, span",
        );
        for (const element of Array.from(candidates)) {
          if (
            element.children.length > 0 &&
            Array.from(element.children).some(
              (child) => (child.textContent ?? "").trim().length > 0,
            )
          ) {
            continue;
          }
          const text = (element.textContent ?? "").trim();
          if (text.length === 0) continue;
          if (element.closest('[aria-hidden="true"]') !== null) continue;
          const style = getComputedStyle(element);
          if (
            style.visibility === "hidden" ||
            style.display === "none" ||
            Number(style.opacity) < 0.6
          ) {
            continue;
          }
          const rect = element.getBoundingClientRect();
          if (rect.width === 0 || rect.height === 0) continue;
          const foreground = parse(style.color);
          if (foreground === null) continue;
          const background = backgroundOf(element);
          const size = parseFloat(style.fontSize);
          const bold = Number(style.fontWeight) >= 700;
          const large = size >= 24 || (size >= 18.66 && bold);
          const measured = ratio(foreground, background);
          if (measured < (large ? 3 : 4.5)) {
            const key = `${style.color}|${background.join(",")}|${Math.round(
              measured * 100,
            )}`;
            if (seen.has(key)) continue;
            seen.add(key);
            failures.push(
              `${element.tagName.toLowerCase()} "${text.slice(0, 40)}" ${measured.toFixed(
                2,
              )}:1 (${style.color} on rgb(${background
                .slice(0, 3)
                .map(Math.round)
                .join(",")}), ${size}px)`,
            );
          }
        }
        return failures;
      });
      expect(violations, `contrast on ${route}`).toEqual([]);
    }
  });

  /**
   * The catalog surfaces the first R11 pass had to exclude. They are asserted
   * individually because each failure had a different cause: layer-card headings
   * carried dark-theme `*-300` text on a translucent dark tint (1.10:1–1.41:1),
   * status badges carried `*-400` text (1.18:1–1.57:1), and DAG node labels used
   * a hard-coded `#e2e8f0` on a 15% tint (1.01:1) that also let edges show
   * through the label.
   */
  test("the catalog palette meets AA on every fixed surface", async ({ page }) => {
    /** Foreground/background ratio of one element, and its composited bg. */
    const measure = async (selector: string) =>
      page.evaluate((css) => {
        const element = document.querySelector(css);
        if (element === null) return null;
        const parse = (value: string) => {
          const match = value.match(
            /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)/,
          );
          if (match === null) return null;
          return [
            Number(match[1]),
            Number(match[2]),
            Number(match[3]),
            match[4] === undefined ? 1 : Number(match[4]),
          ];
        };
        const luminance = (rgb: number[]) => {
          const [r, g, b] = rgb.slice(0, 3).map((channel) => {
            const scaled = channel / 255;
            return scaled <= 0.03928
              ? scaled / 12.92
              : Math.pow((scaled + 0.055) / 1.055, 2.4);
          });
          return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        };
        const style = getComputedStyle(element);
        const foreground = parse(style.color) ?? [0, 0, 0, 1];
        let node: Element | null = element;
        let background = [255, 255, 255, 1] as number[];
        while (node !== null && node !== document.documentElement) {
          const candidate = parse(getComputedStyle(node).backgroundColor);
          if (candidate !== null && candidate[3] >= 0.99) {
            background = candidate;
            break;
          }
          if (candidate !== null && candidate[3] > 0.05) {
            const alpha = candidate[3];
            background = [
              candidate[0] * alpha + 255 * (1 - alpha),
              candidate[1] * alpha + 255 * (1 - alpha),
              candidate[2] * alpha + 255 * (1 - alpha),
              1,
            ];
            break;
          }
          node = node.parentElement;
        }
        const [high, low] = [luminance(foreground), luminance(background)].sort(
          (x, y) => y - x,
        );
        return {
          ratio: (high + 0.05) / (low + 0.05),
          backgroundAlpha: parse(getComputedStyle(element).backgroundColor)?.[3],
          fontSize: parseFloat(style.fontSize),
          fontWeight: Number(style.fontWeight),
          text: (element.textContent ?? "").trim().slice(0, 30),
        };
      }, selector);

    // Layer cards: heading and description on every hue.
    await page.goto("/catalog");
    await expect(
      page.getByRole("heading", { level: 2, name: /Bronze \(Raw\)/ }),
    ).toBeVisible({ timeout: 30_000 });
    for (const layer of ["bronze", "silver", "gold", "platinum"]) {
      const card = `a[href$="/catalog/${layer}"]`;
      const heading = await measure(`${card} h2`);
      expect(heading, `${layer} heading exists`).not.toBeNull();
      expect(heading?.ratio ?? 0, `${layer} heading ${heading?.text}`).toBeGreaterThanOrEqual(4.5);
      const description = await measure(`${card} p`);
      expect(description?.ratio ?? 0, `${layer} description`).toBeGreaterThanOrEqual(4.5);
    }

    /**
     * The layer dot is a non-text indicator that sits beside the heading, so it
     * is held to the 3:1 non-text ratio against the same card tint. It is a
     * different measurement from the text above: the dot's own background is
     * the foreground being compared, and it must be a 12px shape, not a hairline.
     */
    const measureShape = async (selector: string) =>
      page.evaluate((css) => {
        const element = document.querySelector(css);
        if (element === null) return null;
        const parse = (value: string) => {
          const match = value.match(
            /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)/,
          );
          if (match === null) return null;
          return [
            Number(match[1]),
            Number(match[2]),
            Number(match[3]),
            match[4] === undefined ? 1 : Number(match[4]),
          ];
        };
        const luminance = (rgb: number[]) => {
          const [r, g, b] = rgb.slice(0, 3).map((channel) => {
            const scaled = channel / 255;
            return scaled <= 0.03928
              ? scaled / 12.92
              : Math.pow((scaled + 0.055) / 1.055, 2.4);
          });
          return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        };
        const shape = parse(getComputedStyle(element).backgroundColor);
        if (shape === null || shape[3] < 0.99) return null;
        let node: Element | null = element.parentElement;
        let background = [255, 255, 255, 1] as number[];
        while (node !== null && node !== document.documentElement) {
          const candidate = parse(getComputedStyle(node).backgroundColor);
          if (candidate !== null && candidate[3] >= 0.99) {
            background = candidate;
            break;
          }
          if (candidate !== null && candidate[3] > 0.05) {
            const alpha = candidate[3];
            background = [
              candidate[0] * alpha + 255 * (1 - alpha),
              candidate[1] * alpha + 255 * (1 - alpha),
              candidate[2] * alpha + 255 * (1 - alpha),
              1,
            ];
            break;
          }
          node = node.parentElement;
        }
        const [high, low] = [luminance(shape), luminance(background)].sort(
          (x, y) => y - x,
        );
        const box = element.getBoundingClientRect();
        return {
          ratio: (high + 0.05) / (low + 0.05),
          width: box.width,
          height: box.height,
        };
      }, selector);

    for (const layer of ["bronze", "silver", "gold", "platinum"]) {
      const dot = await measureShape(`a[href$="/catalog/${layer}"] .rounded-full`);
      expect(dot, `${layer} layer dot exists`).not.toBeNull();
      expect(dot?.ratio ?? 0, `${layer} layer dot non-text ratio`).toBeGreaterThanOrEqual(3);
      // A 3-unit Tailwind square (12px) — a 1px hairline would not be a shape.
      expect(Math.min(dot?.width ?? 0, dot?.height ?? 0)).toBeGreaterThanOrEqual(12);
    }

    // Lineage-graph node labels: dark ink, opaque tint, larger and semibold so a
    // label stays legible where edges cross it.
    await page.locator(".react-flow").scrollIntoViewIfNeeded();
    const node = await measure("a.catalog-node");
    expect(node, "the lineage graph renders node links").not.toBeNull();
    expect(node?.ratio ?? 0, "DAG node label").toBeGreaterThanOrEqual(4.5);
    expect(node?.backgroundAlpha ?? 0, "DAG node background is opaque").toBe(1);
    expect(node?.fontSize ?? 0, "DAG node label size").toBeGreaterThanOrEqual(12);
    expect(node?.fontWeight ?? 0, "DAG node label weight").toBeGreaterThanOrEqual(600);

    // Status badges on a layer page (Pydantic + artifact presence).
    await page.goto("/catalog/platinum");
    const badge = page
      .locator("table span")
      .filter({ hasText: /^(available|missing|error|Pydantic)$/ })
      .first();
    await expect(badge).toBeVisible({ timeout: 30_000 });
    const badgeText = (await badge.textContent())?.trim() ?? "";
    const badgeRatio = await page.evaluate((label) => {
      const spans = [...document.querySelectorAll("table span")].filter(
        (span) => (span.textContent ?? "").trim() === label,
      );
      const span = spans[0];
      if (span === undefined) return null;
      const parse = (value: string) => {
        const match = value.match(
          /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)/,
        );
        if (match === null) return null;
        return [
          Number(match[1]),
          Number(match[2]),
          Number(match[3]),
          match[4] === undefined ? 1 : Number(match[4]),
        ];
      };
      const luminance = (rgb: number[]) => {
        const [r, g, b] = rgb.slice(0, 3).map((channel) => {
          const scaled = channel / 255;
          return scaled <= 0.03928
            ? scaled / 12.92
            : Math.pow((scaled + 0.055) / 1.055, 2.4);
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const style = getComputedStyle(span);
      const foreground = parse(style.color) ?? [0, 0, 0, 1];
      const background = parse(style.backgroundColor) ?? [255, 255, 255, 1];
      const [high, low] = [
        luminance(foreground),
        luminance(background),
      ].sort((x, y) => y - x);
      return (high + 0.05) / (low + 0.05);
    }, badgeText);
    expect(badgeRatio ?? 0, `status badge "${badgeText}"`).toBeGreaterThanOrEqual(4.5);
  });

  test("the keyboard focus ring meets the non-text contrast ratio", async ({
    page,
  }) => {
    await page.goto("/explore");
    await expect(areaList(page).getByRole("listitem").first()).toBeVisible({
      timeout: 45_000,
    });
    // Focus the first row through the tab order so `:focus-visible` applies.
    await page.getByLabel("Search planning areas").focus();
    await tabUntil(
      page,
      '#explorer-view-panel a[href*="/areas/"]',
      "the first area link",
    );

    const ring = await page.evaluate(() => {
      const element = document.activeElement;
      if (element === null) return null;
      const style = getComputedStyle(element);
      const parse = (value: string): number[] | null => {
        const match = value.match(
          /rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)/,
        );
        return match === null
          ? null
          : [Number(match[1]), Number(match[2]), Number(match[3])];
      };
      const luminance = (rgb: number[]): number => {
        const [r, g, b] = rgb.map((channel) => {
          const scaled = channel / 255;
          return scaled <= 0.03928
            ? scaled / 12.92
            : Math.pow((scaled + 0.055) / 1.055, 2.4);
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const background = parse(
        getComputedStyle(document.querySelector("main") ?? document.body)
          .backgroundColor,
      ) ?? [255, 255, 255];
      const outline = parse(style.outlineColor);
      if (outline === null || style.outlineStyle === "none") return null;
      const [high, low] = [luminance(outline), luminance(background)].sort(
        (x, y) => y - x,
      );
      return {
        ratio: (high + 0.05) / (low + 0.05),
        width: parseFloat(style.outlineWidth),
        style: style.outlineStyle,
      };
    });

    expect(ring).not.toBeNull();
    expect(ring?.style).not.toBe("none");
    expect(ring?.width ?? 0).toBeGreaterThanOrEqual(2);
    expect(ring?.ratio ?? 0).toBeGreaterThanOrEqual(3);
  });
});
