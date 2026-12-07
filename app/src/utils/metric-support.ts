/**
 * One support matrix for displayed observed metrics (R01).
 *
 * The published `map_metrics` asset carries a joint `era_property` section per
 * period and property type. Only price, PSF and volume are recomputed for that
 * joint scope. Growth, momentum, yield and affordability are whole-population
 * margins that the exporter copies unchanged into every section — their values
 * are identical for one area across `whole`, `whole_hdb`, `recent_condo`, etc.
 * Repeating an area-level margin under a property/period label is the F01
 * defect, so those metrics have no scoped value at all (including `whole`,
 * whose all-history definition cannot own a year-over-year change).
 *
 * This module is deliberately the **only** scoped-metric allowlist. It reuses
 * `OBSERVED_METRICS`, the existing evidence restriction in `observed-data.ts`,
 * so the research map and Compare Areas cannot drift apart. Pure: no React,
 * DOM, fetch or file access.
 */

import { OBSERVED_METRICS, type ObservedMetric } from "./observed-data";

/** Metrics the release publishes for a joint `era_property` scope. */
export const SCOPED_METRICS = OBSERVED_METRICS;

export type ScopedMetric = ObservedMetric;

/**
 * Why a metric has no scoped value. The keys cover both vocabularies: the map
 * calls growth `yoy_change_pct`, Compare Areas calls it `yoy_growth_pct`.
 */
export const UNSCOPED_METRIC_REASONS = {
  yoy_change_pct:
    "Year-over-year growth is published only as a whole-population margin; the release repeats it unchanged in every property-and-period section, so it cannot describe the selected scope.",
  yoy_growth_pct:
    "Year-over-year growth is published only as a whole-population margin; the release repeats it unchanged in every property-and-period section, so it cannot describe the selected scope.",
  mom_change_pct:
    "Month-over-month change is published only as a whole-population margin; the release repeats it unchanged in every property-and-period section, so it cannot describe the selected scope.",
  momentum:
    "Momentum is derived from unscoped growth margins, so it has no joint property-and-period value and no directional reading.",
  rental_yield_mean:
    "Mean rental yield repeats the same area-level value across property types and periods, and its gross-proxy method is under review.",
  rental_yield_median:
    "Median rental yield repeats the same area-level value across property types and periods, and its gross-proxy method is under review.",
  affordability_ratio:
    "Affordability repeats the same area-level income reference across property types and periods, so it is not a property-and-period observation.",
} as const;

export type UnscopedMetric = keyof typeof UNSCOPED_METRIC_REASONS;

export interface MetricSupport {
  metric: string;
  supported: boolean;
  /** Named reason when unsupported, `null` when the release proves the scope. */
  reason: string | null;
}

/** True only for metrics the joint `era_property` sections actually publish. */
export function isScopedMetric(metric: string): metric is ScopedMetric {
  return (SCOPED_METRICS as readonly string[]).includes(metric);
}

/**
 * Named reason a metric cannot describe the selected scope, or `null` when it
 * can. Unknown ids fall back to a generic reason rather than being displayed.
 */
export function unsupportedMetricReason(metric: string): string | null {
  if (isScopedMetric(metric)) return null;
  return (
    UNSCOPED_METRIC_REASONS[metric as UnscopedMetric] ??
    "The release publishes no joint property-and-period value for this metric."
  );
}

/** The support matrix row for one metric id. */
export function metricSupport(metric: string): MetricSupport {
  const reason = unsupportedMetricReason(metric);
  return { metric, supported: reason === null, reason };
}
