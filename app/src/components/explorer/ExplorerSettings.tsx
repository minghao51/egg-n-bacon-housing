/**
 * Settings rail for the `/explore` observed-comparison workspace.
 *
 * Property type, period and sample size only. Every control is a real radio
 * group with a visible fieldset legend, so the labels, grouping and keyboard
 * behaviour (arrow keys within a group) are native. The value shown in the list
 * is chosen by the sort control in the list header, not here.
 *
 * Layout (R06/F15): below `lg` the rail sits *above* the results in one column,
 * so the period list and the sample rule — the long tail of the settings — move
 * into one native `<details>` disclosure. The active scope (property, period,
 * sample threshold) stays visible as a summary line beside a jump-to-results
 * link, so collapsing never hides what is being compared. `lg` and up keeps the
 * rail open beside the results, matching the two-column layout it already had.
 * The disclosure is open by *default* there and from then on it is the reader's
 * own state: changing a filter never re-opens or re-closes it.
 */

import { useState, type ReactNode } from "react";
import {
  EXPLORER_LEGACY_PERIODS,
  THIN_SAMPLE_THRESHOLD,
  type ExplorerLegacyPeriod,
  type ExplorerMetric,
  type ExplorerPeriod,
  type ExplorerProperty,
  type ExplorerSelection,
} from "@/utils/explorer-selection";
import { ERA_DEFINITIONS } from "@/utils/observed-data";

export interface ExplorerOption<T extends string> {
  value: T;
  label: string;
}

export const PROPERTY_OPTIONS: readonly ExplorerOption<ExplorerProperty>[] = [
  { value: "all", label: "All" },
  { value: "hdb", label: "HDB" },
  { value: "ec", label: "EC" },
  { value: "condo", label: "Condo" },
];

/**
 * Period options reuse the literal era labels and boundaries the exporter
 * writes (`ERA_DEFINITIONS`), so the legend cannot drift from the published
 * `map_metrics[period_property]` sections.
 */
export const PERIOD_OPTIONS: readonly ExplorerOption<ExplorerLegacyPeriod>[] =
  ERA_DEFINITIONS.map((definition) => ({
    value: definition.id,
    label: definition.label,
  }));

/** One labelled group of period choices: the published windows, or the eras. */
export interface ExplorerPeriodGroup {
  legend: string;
  options: readonly ExplorerOption<ExplorerPeriod>[];
}

export interface MetricOption extends ExplorerOption<ExplorerMetric> {
  /** Sentence noun, e.g. "median transaction price". */
  noun: string;
}

export const METRIC_OPTIONS: readonly MetricOption[] = [
  {
    value: "median_price",
    label: "Median transaction price",
    noun: "median transaction price",
  },
  {
    value: "median_psf",
    label: "Median price per square foot",
    noun: "median price per square foot",
  },
  {
    value: "volume",
    label: "Transaction volume",
    noun: "transaction volume",
  },
];

/** Display label for a property type inside prose, e.g. "HDB" or "all types". */
export function propertyNoun(property: ExplorerProperty): string {
  if (property === "all") return "all property types";
  const option = PROPERTY_OPTIONS.find((entry) => entry.value === property);
  return option === undefined ? property : option.label;
}

export function periodLabel(period: ExplorerPeriod): string {
  const option = PERIOD_OPTIONS.find((entry) => entry.value === period);
  return option === undefined ? period : option.label;
}

/**
 * The groups the settings rail offers. Published windows come first because
 * they are the verified current periods; the legacy eras stay listed and
 * labelled as the historical view rather than disappearing when a pack is
 * published.
 */
export function explorerPeriodGroups(
  published: readonly ExplorerOption<ExplorerPeriod>[],
): readonly ExplorerPeriodGroup[] {
  const groups: ExplorerPeriodGroup[] = [];
  if (published.length > 0) {
    groups.push({ legend: "Published windows", options: published });
  }
  groups.push({
    legend: published.length > 0 ? "Historical windows" : "Period",
    options: EXPLORER_LEGACY_PERIODS.map((period) => ({
      value: period,
      label: periodLabel(period),
    })),
  });
  return groups;
}

export function metricNoun(metric: ExplorerMetric): string {
  const option = METRIC_OPTIONS.find((entry) => entry.value === metric);
  return option === undefined ? metric : option.noun;
}

interface ChoiceProps {
  /** Radio group name — every option of one fieldset shares it. */
  name: string;
  value: string;
  checked: boolean;
  onSelect: () => void;
  className?: string;
  children: ReactNode;
}

/**
 * One radio rendered as a selectable chip.
 *
 * The input itself is stretched over the chip instead of being visually hidden,
 * so the page-wide teal `:focus-visible` ring has a real boundary to draw and
 * the click target is the whole chip.
 */
function Choice({
  name,
  value,
  checked,
  onSelect,
  className = "",
  children,
}: ChoiceProps) {
  return (
    <label
      className={`relative flex cursor-pointer items-stretch ${className}`}
    >
      <input
        type="radio"
        name={name}
        value={value}
        checked={checked}
        onChange={onSelect}
        className="peer absolute inset-0 m-0 h-full w-full cursor-pointer appearance-none rounded border border-input bg-card checked:border-[hsl(var(--teal))] checked:bg-accent"
      />
      <span className="pointer-events-none relative flex w-full items-center justify-center px-3 py-2 text-sm font-medium text-foreground peer-checked:font-bold peer-checked:text-[hsl(var(--teal))]">
        {children}
      </span>
    </label>
  );
}

/**
 * The label the reader sees for the selected period.
 *
 * A published window id (`ttm_2026_10`) is not a label, so the summary reads
 * the same option text the radio shows. Only an option list that does not
 * contain the selection at all (a stale deep link) falls back to the raw id —
 * the period is still named, never blank.
 */
export function selectedPeriodLabel(
  selection: ExplorerSelection,
  periodGroups: readonly ExplorerPeriodGroup[],
): string {
  for (const group of periodGroups) {
    for (const option of group.options) {
      if (option.value === selection.period) return option.label;
    }
  }
  return selection.period;
}

/** The sample rule in words, e.g. "at least 150 sales" or "thin samples shown". */
export function sampleRuleLabel(selection: ExplorerSelection): string {
  return selection.minSales === null
    ? "thin samples shown"
    : `at least ${selection.minSales} sales`;
}

/**
 * One line that says exactly what is being compared, shown beside the collapsed
 * disclosure so the settings can be folded away without losing the scope.
 */
export function scopeSummaryText(
  selection: ExplorerSelection,
  periodGroups: readonly ExplorerPeriodGroup[],
): string {
  return [
    propertyNoun(selection.property),
    selectedPeriodLabel(selection, periodGroups),
    sampleRuleLabel(selection),
  ].join(" · ");
}

/**
 * `lg` is where the workspace becomes two columns and the rail moves beside the
 * results; below it the rail is stacked above them and starts collapsed.
 *
 * The island is `client:only`, so there is no server render to disagree with,
 * and a read before the first commit cannot cause a layout flash.
 */
const WIDE_RAIL_QUERY = "(min-width: 1024px)";

function initialAdvancedOpen(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) return true;
  return window.matchMedia(WIDE_RAIL_QUERY).matches;
}

export interface ExplorerSettingsProps {
  selection: ExplorerSelection;
  /** Period choices by group; the last group is the legacy historical view. */
  periodGroups: readonly ExplorerPeriodGroup[];
  /** `null` while the selected window cannot be resolved yet. */
  summary: { shown: number; total: number; thin: number } | null;
  /** Id of the results region to jump to; `null` when nothing was resolved. */
  resultsId: string | null;
  onChange: (patch: Partial<ExplorerSelection>) => void;
  onReset: () => void;
}

export default function ExplorerSettings({
  selection,
  periodGroups,
  summary,
  resultsId,
  onChange,
  onReset,
}: ExplorerSettingsProps) {
  const atLeast = selection.minSales ?? THIN_SAMPLE_THRESHOLD;
  // Read once, then it belongs to the reader: a filter change must not snap the
  // disclosure back open (or shut) under a keyboard user.
  const [advancedOpen, setAdvancedOpen] = useState(initialAdvancedOpen);

  return (
    <section
      aria-labelledby="explorer-settings-heading"
      className="rounded-lg border border-border bg-card p-5"
    >
      <h2
        id="explorer-settings-heading"
        className="text-lg font-bold text-foreground"
      >
        Comparison settings
      </h2>

      {/* The active scope, always visible: property, period and sample rule. */}
      <p
        className="mt-2 text-sm text-muted-foreground"
        data-explorer-scope-summary="true"
      >
        {scopeSummaryText(selection, periodGroups)}
      </p>

      {resultsId !== null ? (
        <p className="mt-3 lg:hidden">
          <a
            href={`#${resultsId}`}
            className="text-sm font-bold text-[hsl(var(--teal))] underline underline-offset-4 hover:no-underline"
            data-explorer-jump-to-results="true"
          >
            Jump to results
          </a>
        </p>
      ) : null}

      <fieldset className="mt-5">
        <legend className="text-sm font-bold text-foreground">
          Property type
        </legend>
        <div className="mt-2 flex flex-wrap gap-2">
          {PROPERTY_OPTIONS.map((option) => (
            <Choice
              key={option.value}
              name="explorer-property"
              value={option.value}
              checked={selection.property === option.value}
              onSelect={() => onChange({ property: option.value })}
              className="min-w-[3.5rem] flex-1"
            >
              {option.label}
            </Choice>
          ))}
        </div>
      </fieldset>

      {/*
        The native disclosure is the whole mobile layout change: `<summary>` is
        a real button for keyboard and assistive technology, opening it costs no
        JavaScript, and `open` is controlled here only so a re-render caused by
        a filter change cannot reset it.
      */}
      <details
        className="mt-5 border-t border-border pt-4"
        open={advancedOpen}
        onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}
        data-explorer-advanced="true"
      >
        <summary className="cursor-pointer text-sm font-bold text-foreground">
          Period and sample size
        </summary>

        {periodGroups.map((group) => (
          <fieldset key={group.legend} className="mt-5">
            <legend className="text-sm font-bold text-foreground">
              {group.legend}
            </legend>
            <div className="mt-2 flex flex-col gap-2">
              {group.options.map((option) => (
                <Choice
                  key={option.value}
                  name="explorer-period"
                  value={option.value}
                  checked={selection.period === option.value}
                  onSelect={() => onChange({ period: option.value })}
                >
                  {option.label}
                </Choice>
              ))}
            </div>
          </fieldset>
        ))}

        <fieldset className="mt-6">
          <legend className="text-sm font-bold text-foreground">
            Sample size
          </legend>
          <div className="mt-2 flex flex-col gap-2">
            <Choice
              name="explorer-min-sales"
              value="threshold"
              checked={selection.minSales !== null}
              onSelect={() => onChange({ minSales: THIN_SAMPLE_THRESHOLD })}
            >
              At least {atLeast} sales
            </Choice>
            <Choice
              name="explorer-min-sales"
              value="all"
              checked={selection.minSales === null}
              onSelect={() => onChange({ minSales: null })}
            >
              Show thin samples
            </Choice>
          </div>
          <p className="mt-3 text-xs text-muted-foreground">
            The {THIN_SAMPLE_THRESHOLD}-sale rule is a caution threshold chosen
            for this view, not a significance test. It applies to the selected
            period and property type, so the same area can be hidden in one
            comparison and shown in another.
          </p>
        </fieldset>

        <div className="mt-6 border-t border-border pt-4 text-xs text-muted-foreground">
          <p>Price is per transaction, not an asking price or a valuation.</p>
          <p className="mt-2">
            PSF adjusts for floor area. It does not adjust for age, remaining
            lease or location.
          </p>
        </div>
      </details>

      {summary !== null ? (
        <p className="mt-4 text-sm text-muted-foreground" role="status">
          {summary.shown} of {summary.total} areas shown.
          {summary.thin > 0
            ? ` ${summary.thin} ${summary.thin === 1 ? "area is" : "areas are"} below the ${THIN_SAMPLE_THRESHOLD}-sale threshold.`
            : null}
        </p>
      ) : null}

      <button
        type="button"
        onClick={onReset}
        className="mt-4 text-sm font-bold text-[hsl(var(--teal))] underline underline-offset-4 hover:no-underline"
      >
        Reset settings
      </button>
    </section>
  );
}
