/**
 * RF02 unit tests: chart data preparation honesty.
 *
 * Covers the two defects fixed in this slice: an all-missing series (for
 * example a "±18.58%" uncertainty column) was silently plotted as an empty
 * legend entry, and mixed-unit columns shared one numeric axis.
 *
 * R07 adds the column-intent cases: a column named by a chart marker but absent
 * from the table must be reported as missing, not dropped from a chart that
 * still carries the marker's title.
 */

import { describe, expect, it } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  CHART_COLUMN_ALIASES,
  describeChartSelectionGaps,
  dropEmptyDatasets,
  inferChartUnit,
  parseNumericValue,
  splitDatasetsByUnit,
  tableToChartData,
  tableToChartSelection,
  type ChartData,
} from "@/utils/data-parser";

describe("inferChartUnit", () => {
  it("recognises percentages, currency, counts and scores", () => {
    expect(inferChartUnit("Median Yield")).toBe("percent");
    expect(inferChartUnit("Directional Acc")).toBe("percent");
    expect(inferChartUnit("R² (magnitude fit)")).toBe("percent");
    expect(inferChartUnit("MRT Premium per 100m")).toBe("currency");
    expect(inferChartUnit("Mean Price PSF")).toBe("currency");
    expect(inferChartUnit("Transactions")).toBe("count");
    expect(inferChartUnit("Records")).toBe("count");
    expect(inferChartUnit("School Quality Score")).toBe("number");
  });
});

describe("splitDatasetsByUnit", () => {
  it("keeps a single-unit table as one group", () => {
    const data: ChartData = {
      labels: ["A", "B"],
      datasets: [{ label: "Directional Acc", data: [99.4, 97.1] }],
    };

    const groups = splitDatasetsByUnit(data);

    expect(groups).toHaveLength(1);
    expect(groups[0].unit).toBe("percent");
    expect(groups[0].data.datasets).toHaveLength(1);
  });

  it("separates a currency premium from a transaction count", () => {
    const data: ChartData = {
      labels: ["Central Area", "Sengkang"],
      datasets: [
        { label: "MRT Premium per 100m", data: [59.19, -16.88] },
        { label: "Mean Price PSF", data: [903, 558] },
        { label: "Transactions", data: [599, 7585] },
      ],
    };

    const groups = splitDatasetsByUnit(data);

    expect(groups.map((group) => group.unit)).toEqual(["currency", "count"]);
    expect(groups[0].data.datasets.map((dataset) => dataset.label)).toEqual([
      "MRT Premium per 100m",
      "Mean Price PSF",
    ]);
    expect(groups[1].data.datasets.map((dataset) => dataset.label)).toEqual([
      "Transactions",
    ]);
  });
});

describe("dropEmptyDatasets", () => {
  it("drops an all-missing series and reports its label", () => {
    const data: ChartData = {
      labels: ["HDB", "EC"],
      datasets: [
        { label: "R² (magnitude fit)", data: [79.8, 98.5] },
        { label: "95% CI Width", data: [null, null] },
      ],
    };

    const result = dropEmptyDatasets(data);

    expect(result.data.datasets.map((dataset) => dataset.label)).toEqual([
      "R² (magnitude fit)",
    ]);
    expect(result.dropped).toEqual(["95% CI Width"]);
  });

  it("keeps a partially missing series", () => {
    const data: ChartData = {
      labels: ["A", "B"],
      datasets: [{ label: "Median Price", data: [null, 520000] }],
    };

    const result = dropEmptyDatasets(data);

    expect(result.dropped).toEqual([]);
    expect(result.data.datasets[0].data).toEqual([null, 520000]);
  });
});

describe("parseNumericValue", () => {
  it("parses currency and counts", () => {
    expect(parseNumericValue("+$59.19")).toBe(59.19);
    expect(parseNumericValue("$1,538")).toBe(1538);
    expect(parseNumericValue("1,853")).toBe(1853);
  });

  it("parses plain percentages", () => {
    expect(parseNumericValue("79.8%")).toBe(79.8);
    expect(parseNumericValue("-38.54%")).toBe(-38.54);
  });

  it("refuses uncertainty notation instead of turning it into a point estimate", () => {
    expect(parseNumericValue("±18.58%")).toBeNull();
    expect(parseNumericValue("±1877.88%")).toBeNull();
  });

  it("refuses ranges and descriptive cells", () => {
    expect(parseNumericValue("~5-7%")).toBeNull();
    expect(parseNumericValue("$1,200-1,600")).toBeNull();
    expect(parseNumericValue("Rising")).toBeNull();
    expect(parseNumericValue("")).toBeNull();
  });
});

describe("tableToChartData", () => {
  it("returns null when the requested columns are absent", () => {
    const table = {
      headers: ["Period", "SORA Rate", "HDB Price Trend"],
      rows: [["2023", "3.5-4.0%", "Flat"]],
    };

    expect(
      tableToChartData(table, ["SORA Rate (%)", "HDB Median Price Index"]),
    ).toBeNull();
  });

  it("yields an all-missing dataset for range-only columns, which the caller drops", () => {
    const table = {
      headers: ["Planning Area", "CAGR"],
      rows: [["Bukit Timah", "~5-7%"]],
    };

    const data = tableToChartData(table, ["CAGR"]);

    expect(data?.datasets[0].data).toEqual([null]);
    expect(dropEmptyDatasets(data as ChartData).dropped).toEqual(["CAGR"]);
  });

  it("keeps null cells for partially published columns", () => {
    const table = {
      headers: ["Town", "MRT Premium per 100m"],
      rows: [
        ["Central Area", "+$59.19"],
        ["Sengkang", "n/a"],
      ],
    };

    const data = tableToChartData(table, ["MRT Premium per 100m"]);

    expect(data?.datasets[0].data).toEqual([59.19, null]);
  });
});

// The exact table rendered by the frozen 2026-11-12 MRT edition and by the
// current mrt-impact article (markdown escapes already resolved, as the DOM
// parser sees them).
const MRT_TABLE = {
  headers: ["Town", "MRT Premium per 100m", "Mean Price PSF", "Transactions"],
  rows: [
    ["Central Area", "+$59.19", "$903", "599"],
    ["Serangoon", "+$12.91", "$566", "1,853"],
    ["Sengkang", "-$16.88", "$558", "7,585"],
  ],
};

describe("tableToChartSelection", () => {
  it("renders every column when the marker matches the headers exactly", () => {
    const selection = tableToChartSelection(MRT_TABLE, [
      "MRT Premium per 100m",
      "Mean Price PSF",
      "Transactions",
    ]);

    expect(selection.complete).toBe(true);
    expect(selection.unmatched).toEqual([]);
    expect(selection.ambiguous).toEqual([]);
    expect(selection.unparseable).toEqual([]);
    // Request order, not table order, is what the marker asked for.
    expect(selection.data?.datasets.map((dataset) => dataset.label)).toEqual([
      "MRT Premium per 100m",
      "Mean Price PSF",
      "Transactions",
    ]);
    expect(describeChartSelectionGaps(selection)).toEqual([]);
  });

  it("separates a requested-but-unmatched column from an unparseable one", () => {
    // Legacy price-forecasts asks for PSF-style reliability columns; "95% CI
    // Width" exists but only holds "±18.58%" style cells.
    const table = {
      headers: [
        "Segment",
        "Accuracy (R²)",
        "95% CI Width",
        "Directional Acc",
      ],
      rows: [
        ["HDB flats", "79.8%", "±18.58%", "99.4%"],
        ["Luxury Condos", "30.1%", "±1076.24%", "92.3%"],
      ],
    };

    const selection = tableToChartSelection(table, [
      "Accuracy (R²)",
      "MRT Premium",
      "95% CI Width",
    ]);

    expect(selection.complete).toBe(false);
    expect(selection.unmatched).toEqual(["MRT Premium"]);
    expect(selection.unparseable).toEqual(["95% CI Width"]);
    expect(selection.ambiguous).toEqual([]);
    // The matched columns still come back; the caller decides to withhold.
    expect(selection.data?.datasets.map((dataset) => dataset.label)).toEqual([
      "Accuracy (R²)",
      "95% CI Width",
    ]);

    const gaps = describeChartSelectionGaps(selection);
    expect(gaps).toHaveLength(2);
    expect(gaps[0]).toContain("“MRT Premium” is not a column header");
    expect(gaps[1]).toContain("“95% CI Width”");
  });

  it("reports every requested column when none of them exist", () => {
    const table = {
      headers: ["Period", "SORA Rate", "HDB Price Trend"],
      rows: [["2023", "3.5%", "Flat"]],
    };

    const selection = tableToChartSelection(table, [
      "SORA Rate (%)",
      "HDB Median Price Index",
    ]);

    expect(selection.data).toBeNull();
    expect(selection.complete).toBe(false);
    expect(selection.unmatched).toEqual([
      "SORA Rate (%)",
      "HDB Median Price Index",
    ]);
    expect(describeChartSelectionGaps(selection)).toHaveLength(2);
  });

  it("resolves the registered MRT presentation alias to the frozen header", () => {
    const selection = tableToChartSelection(MRT_TABLE, [
      "MRT Premium",
      "Mean Price PSF",
      "Transactions",
    ]);

    expect(selection.complete).toBe(true);
    expect(selection.unmatched).toEqual([]);
    expect(selection.matches[0]).toMatchObject({
      requested: "MRT Premium",
      header: "MRT Premium per 100m",
      status: "alias",
    });
    // Without this resolution the marker would chart PSF and counts under the
    // title "Town-level MRT premium variation".
    expect(selection.data?.datasets[0].label).toBe("MRT Premium per 100m");
    expect(selection.data?.datasets[0].data).toEqual([59.19, 12.91, -16.88]);
  });

  it("prefers an exact header over the alias", () => {
    const table = {
      headers: ["Town", "MRT Premium", "MRT Premium per 100m"],
      rows: [
        ["Central Area", "+$59.19", "+$0.59"],
        ["Sengkang", "-$16.88", "-$0.17"],
      ],
    };

    const selection = tableToChartSelection(table, ["MRT Premium"]);

    expect(selection.matches[0]).toMatchObject({
      status: "exact",
      index: 1,
    });
    expect(selection.data?.datasets[0].label).toBe("MRT Premium");
  });

  it("never fuzzy-matches a lookalike header", () => {
    for (const requested of [
      "MRT Premium per",
      "MRT Premium per 100m median",
      "mrt premium per 500m",
    ]) {
      const selection = tableToChartSelection(MRT_TABLE, [requested]);

      expect(selection.unmatched).toEqual([requested]);
      expect(selection.data).toBeNull();
    }
  });

  it("rejects a duplicated header as ambiguous", () => {
    const table = {
      headers: ["Town", "Premium", "Premium"],
      rows: [["Central Area", "10", "20"]],
    };

    const selection = tableToChartSelection(table, ["Premium"]);

    expect(selection.ambiguous).toEqual(["Premium"]);
    expect(selection.matches[0]).toMatchObject({
      status: "ambiguous",
      reason: "duplicate-header",
    });
    expect(selection.data).toBeNull();
  });

  it("rejects two requests that resolve to the same column", () => {
    const selection = tableToChartSelection(MRT_TABLE, [
      "MRT Premium per 100m",
      "MRT Premium",
    ]);

    expect(selection.ambiguous).toEqual([
      "MRT Premium per 100m",
      "MRT Premium",
    ]);
    expect(selection.matches.map((match) => match.reason)).toEqual([
      "duplicate-selection",
      "duplicate-selection",
    ]);
    expect(selection.data).toBeNull();
  });

  it("rejects a label requested twice", () => {
    const selection = tableToChartSelection(MRT_TABLE, [
      "Transactions",
      "Transactions",
    ]);

    expect(selection.ambiguous).toEqual(["Transactions", "Transactions"]);
    expect(selection.data).toBeNull();
  });

  it("keeps partially published cells as null rather than dropping the row", () => {
    const selection = tableToChartSelection(MRT_TABLE, ["Mean Price PSF"]);
    expect(selection.complete).toBe(true);
    expect(selection.data?.datasets[0].data).toEqual([903, 566, 558]);

    const sparse = tableToChartSelection(
      {
        headers: ["Town", "MRT Premium per 100m"],
        rows: [
          ["Central Area", "+$59.19"],
          ["Sengkang", "n/a"],
        ],
      },
      ["MRT Premium per 100m"],
    );
    expect(sparse.complete).toBe(true);
    expect(sparse.data?.datasets[0].data).toEqual([59.19, null]);
  });

  it("keeps auto-detected tables charting every numeric column", () => {
    const selection = tableToChartSelection(MRT_TABLE);

    expect(selection.complete).toBe(true);
    expect(selection.matches.every((match) => match.status === "exact")).toBe(
      true,
    );
    expect(selection.data?.datasets.map((dataset) => dataset.label)).toEqual([
      "MRT Premium per 100m",
      "Mean Price PSF",
      "Transactions",
    ]);
  });
});

describe("CHART_COLUMN_ALIASES", () => {
  it("documents the source and owner of every alias", () => {
    const entries = Object.entries(CHART_COLUMN_ALIASES);

    expect(entries.length).toBeGreaterThan(0);
    for (const [key, alias] of entries) {
      expect(key).toBe(key.toLowerCase());
      expect(alias.header.trim()).toBe(alias.header);
      expect(alias.header.length).toBeGreaterThan(0);
      expect(alias.source).toContain("docs/analytics/");
      expect(alias.owner).toContain("app/src/utils/data-parser.ts");
    }
  });

  it("targets a header that the named frozen edition still contains", () => {
    const frozen = readFileSync(
      join(
        process.cwd(),
        "..",
        "docs/analytics/editions/legacy/2026-11-12/mrt-impact.md",
      ),
      "utf8",
    );

    const alias = CHART_COLUMN_ALIASES["mrt premium"];
    expect(frozen).toContain(alias.header);
    // The alias exists because the frozen marker itself asks for the short
    // label; frozen markdown is never edited to accommodate the renderer.
    expect(frozen).toContain(
      'data-chart-columns="MRT Premium,Mean Price PSF,Transactions"',
    );
  });
});
