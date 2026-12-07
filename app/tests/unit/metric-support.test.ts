/**
 * R01 unit tests: the shared observed-metric support matrix.
 *
 * The reproduced F01 defect: `map_metrics` repeats one area-level growth,
 * momentum, yield and affordability value in every joint `era_property`
 * section, so those quantities cannot describe the selected period/property.
 * These tests pin both halves of the fix:
 *
 * 1. the support matrix withholds exactly those quantities, for every scope
 *    (including `whole`), and Compare Areas uses the same allowlist;
 * 2. the published asset really does repeat them — so "support" cannot be
 *    widened without a data change.
 */

import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";

import {
  SCOPED_METRICS,
  UNSCOPED_METRIC_REASONS,
  isScopedMetric,
  metricSupport,
  unsupportedMetricReason,
} from "../../src/utils/metric-support";
import {
  SCOPED_RANK_METRICS,
  UNSUPPORTED_METRIC_REASONS,
} from "../../src/utils/leaderboard-observed";
import {
  MAP_METRICS,
  MAP_PROPERTY_TYPES,
  MAP_TIME_BASES,
  parseMapSelection,
} from "../../src/utils/map-url-state";
import { sectionKey } from "../../src/utils/observed-data";

const MAP_METRICS_ASSET = JSON.parse(
  gunzipSync(
    readFileSync(
      new URL("../../public/data/map_metrics.json.gz", import.meta.url),
    ),
  ).toString("utf-8"),
) as Record<string, Record<string, Record<string, unknown>>>;

const DERIVED_FIELDS = [
  "yoy_change_pct",
  "rental_yield_median",
  "affordability_ratio",
] as const;

describe("support matrix", () => {
  test("only price, PSF and volume are scoped", () => {
    expect(SCOPED_METRICS).toEqual(["median_price", "median_psf", "volume"]);
    for (const metric of SCOPED_METRICS) {
      expect(isScopedMetric(metric)).toBe(true);
      expect(unsupportedMetricReason(metric)).toBeNull();
      expect(metricSupport(metric)).toEqual({
        metric,
        supported: true,
        reason: null,
      });
    }
  });

  test("Compare Areas uses the same allowlist, not a second copy", () => {
    expect([...SCOPED_RANK_METRICS]).toEqual([...SCOPED_METRICS]);
    expect(UNSUPPORTED_METRIC_REASONS.yoy_growth_pct).toBe(
      UNSCOPED_METRIC_REASONS.yoy_growth_pct,
    );
    expect(UNSUPPORTED_METRIC_REASONS.affordability_ratio).toBe(
      UNSCOPED_METRIC_REASONS.affordability_ratio,
    );
  });

  test("every map metric has an explicit outcome and a named reason", () => {
    for (const metric of MAP_METRICS) {
      const support = metricSupport(metric);
      expect(support.metric).toBe(metric);
      if (support.supported) {
        expect(SCOPED_METRICS).toContain(metric as never);
        expect(support.reason).toBeNull();
      } else {
        expect(support.reason).not.toBeNull();
        expect((support.reason ?? "").length).toBeGreaterThan(40);
      }
    }

    // The map's three analytical metrics are exactly the withheld ones.
    expect(MAP_METRICS.filter((metric) => !isScopedMetric(metric))).toEqual([
      "rental_yield_median",
      "yoy_change_pct",
      "affordability_ratio",
    ]);
  });

  test("withholding covers every period/property pair, including whole HDB, recent condo and pre-COVID EC", () => {
    const baseline = MAP_METRICS_ASSET.whole.TAMPINES;
    const sections: string[] = [];

    for (const timeBasis of MAP_TIME_BASES) {
      for (const propertyType of MAP_PROPERTY_TYPES) {
        const section = sectionKey(timeBasis, propertyType);
        sections.push(section);

        const area = MAP_METRICS_ASSET[section]?.TAMPINES;
        expect(area).toBeDefined();

        for (const metric of MAP_METRICS) {
          expect(metricSupport(metric).supported).toBe(isScopedMetric(metric));
        }

        for (const metric of DERIVED_FIELDS) {
          const value = area?.[metric];
          if (typeof value === "number") {
            // A number here is the repeated population margin: the exporter
            // copies it into every joint section. Its presence in this scope
            // is never evidence that the metric is scoped, so `whole` and
            // every property type are withheld identically.
            expect(value).toBe(baseline[metric]);
            expect(isScopedMetric(metric)).toBe(false);
          }
        }
      }
    }

    // The reported scopes are covered explicitly, and `whole` gets no
    // exemption from the withholding rule.
    for (const section of [
      sectionKey("whole", "all"),
      sectionKey("whole", "hdb"),
      sectionKey("recent", "condo"),
      sectionKey("pre_covid", "ec"),
    ]) {
      expect(sections).toContain(section);
    }
  });

  test("an unknown metric falls back to a named reason, never support", () => {
    expect(unsupportedMetricReason("made_up_metric")).toContain(
      "no joint property-and-period value",
    );
    expect(metricSupport("made_up_metric").supported).toBe(false);
  });
});

describe("direct URL links cannot bypass the guard", () => {
  test("the parser keeps the requested unsupported metric, so the UI can explain it", () => {
    const selection = parseMapSelection(
      "?metric=yoy_change_pct&timeBasis=whole&propertyType=hdb&area=TAMPINES",
    );
    // A parser-level swap would be the silent relabel R01 forbids: the render
    // path must see the requested metric and withhold it with the reason.
    expect(selection.metric).toBe("yoy_change_pct");
    expect(selection.timeBasis).toBe("whole");
    expect(selection.propertyType).toBe("hdb");
    expect(metricSupport(selection.metric ?? "").supported).toBe(false);
  });
});

describe("published asset evidence", () => {
  test("Tampines repeats growth, yield and affordability across four scopes", () => {
    const scopes = ["whole", "whole_hdb", "recent_condo", "pre_covid_ec"];
    const rows = scopes.map((section) => MAP_METRICS_ASSET[section].TAMPINES);

    for (const field of DERIVED_FIELDS) {
      const values = rows.map((row) => row[field]);
      expect(new Set(values).size).toBe(1);
      expect(values[0]).not.toBeUndefined();
    }

    // The scope-qualified quantities do move, which is why they stay supported.
    expect(new Set(rows.map((row) => row.median_price)).size).toBe(4);
    expect(new Set(rows.map((row) => row.median_psf)).size).toBe(4);
    expect(new Set(rows.map((row) => row.volume)).size).toBe(4);
  });

  test("every joint section repeats the same derived values for one area", () => {
    const area = "TAMPINES";
    const jointSections = Object.keys(MAP_METRICS_ASSET).filter(
      (section) => MAP_METRICS_ASSET[section][area] !== undefined,
    );
    expect(jointSections.length).toBeGreaterThanOrEqual(16);

    for (const field of DERIVED_FIELDS) {
      // Some sections (for example the 2025 era) omit the field entirely; a
      // missing margin is a separate reason to withhold, never support.
      const values = new Set(
        jointSections
          .map((section) => MAP_METRICS_ASSET[section][area][field])
          .filter((value): value is number => typeof value === "number"),
      );
      expect(values.size).toBe(1);
    }
  });
});
