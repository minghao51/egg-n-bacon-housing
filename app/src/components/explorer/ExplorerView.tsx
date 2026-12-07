/**
 * View switcher and accessible table for `/explore`.
 *
 * One derived `ExplorerDataset` is the single source of truth for every
 * representation: the list, the map and this table all read the same rows, so
 * they cannot disagree about the selected property, period, sample threshold or
 * search text. This module owns the tablist, the table markup and nothing else —
 * the view value itself lives in the workspace, which owns the address bar.
 *
 * The table is not a duplicate rendering for convenience: it is the
 * always-available reading surface. It works with the map geometry missing, and
 * it is what a reader is pointed at when the map cannot be drawn.
 */

import { useRef, type KeyboardEvent } from "react";
import type {
  ExplorerMetric,
  ExplorerSelection,
} from "@/utils/explorer-selection";
import type { ExplorerDataset, ExplorerRow } from "@/utils/observed-rows";
import { areaHref } from "@/utils/area-links";
import {
  EXPLORER_VIEW_DEFAULT,
  EXPLORER_VIEW_QUERY_KEY,
  EXPLORER_VIEW_TABS,
  parseExplorerView,
  serializeExplorerView,
  type ExplorerViewKind,
} from "@/utils/explorer-view";
import ExplorerList, { type ExplorerListProps } from "./ExplorerList";
import ExplorerMap from "./ExplorerMap";
import { METRIC_OPTIONS, propertyNoun } from "./ExplorerSettings";

/**
 * The view vocabulary lives in `@/utils/explorer-view` so the fieldnote link
 * contract can validate it without importing React (R09/F16). Re-exported here
 * so every existing caller keeps one import.
 */
export {
  EXPLORER_VIEW_DEFAULT,
  EXPLORER_VIEW_QUERY_KEY,
  EXPLORER_VIEW_TABS,
  parseExplorerView,
  serializeExplorerView,
  type ExplorerViewKind,
};

/** Shared id so every tab controls the single, swapped panel. */
const PANEL_ID = "explorer-view-panel";

/**
 * Fragment target for the settings rail's "Jump to results" link (R06).
 *
 * A skip link needs a real target in the document; `tabIndex={-1}` lets the
 * browser move focus there as well as scrolling, so the link works for a
 * keyboard reader and not only for a pointer.
 */
export const EXPLORER_RESULTS_ID = "explorer-results";

function tabId(view: ExplorerViewKind): string {
  return `explorer-tab-${view}`;
}

/**
 * Display value for one metric. `null` is never rendered as a number: the
 * caller decides how to say "not published".
 */
function formatTableValue(metric: ExplorerMetric, value: number): string {
  const digits = Math.round(value).toLocaleString("en-US");
  if (metric === "median_psf") return `S$${digits} psf`;
  if (metric === "volume") return digits;
  return `S$${digits}`;
}

/**
 * Fieldnote link for one table row: the whole selection plus `view=table`, so
 * the return link comes back to this representation (R09/F16).
 */
function rowHref(row: ExplorerRow, selection: ExplorerSelection): string {
  const base = import.meta.env.BASE_URL.replace(/\/$/, "");
  return `${base}${areaHref(row.slug, selection, "table")}`;
}

function TableCell({
  row,
  metric,
}: {
  row: ExplorerRow;
  metric: ExplorerMetric;
}) {
  const value =
    metric === "median_price"
      ? row.medianPrice
      : metric === "median_psf"
        ? row.medianPsf
        : row.volume;

  if (value === null) {
    return (
      <td className="px-3 py-2 text-right text-muted-foreground">
        <span title="Not published for this area in the selected section">
          N/A
        </span>
      </td>
    );
  }

  return (
    <td className="px-3 py-2 text-right text-foreground" data-numeric>
      {formatTableValue(metric, value)}
    </td>
  );
}

/**
 * The table view: every area the current filters keep, with the three observed
 * metrics side by side. No paging, so the whole selection is readable (and
 * printable) in one pass.
 */
function ExplorerTable({
  dataset,
  selection,
}: {
  dataset: ExplorerDataset;
  selection: ExplorerSelection;
}) {
  const rows = dataset.filtered;
  const metricOption =
    METRIC_OPTIONS.find((option) => option.value === selection.metric) ??
    METRIC_OPTIONS[0];

  return (
    <div className="min-w-0">
      <h2 className="text-2xl font-bold text-foreground">
        {dataset.label} {propertyNoun(dataset.property)} {metricOption.noun}
      </h2>
      <p className="mt-1 text-sm text-muted-foreground">
        Every area the current settings keep, with all three observed metrics.
      </p>

      {/*
        Provenance stays outside the scroll region (R06). The caption used to
        carry it inside a 36rem-wide table, so on a phone it scrolled out of the
        box that is supposed to keep it readable. As a paragraph it wraps like
        any other sentence, and the table keeps a short caption for the
        accessible name.
      */}
      <p
        className="wrap-token mt-3 text-xs text-muted-foreground"
        data-explorer-table-provenance="true"
      >
        {`Observed values for ${rows.length} ${
          rows.length === 1 ? "planning area" : "planning areas"
        } · ${propertyNoun(dataset.property)} · ${dataset.label} · `}
        {dataset.kind === "pack" ? (
          <>
            <code className="font-mono">observed pack</code>
            {" ("}
            <code className="wrap-token font-mono">{dataset.periodId}</code>
            {"), verified in this request. "}
          </>
        ) : (
          <>
            <code className="wrap-token font-mono">
              map_metrics.{dataset.section}
            </code>
            {". "}
          </>
        )}
        {"N/A means the window does not publish that value for the area."}
      </p>

      <p className="mt-3 text-xs text-muted-foreground lg:hidden">
        The table is wider than this screen. Focus it and scroll sideways to
        read every metric; the page itself does not scroll sideways.
      </p>

      <section
        aria-label="Observed values table"
        tabIndex={0}
        className="mt-2 overflow-x-auto rounded border border-transparent focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[hsl(var(--ring))]"
        data-explorer-table-region="true"
      >
        <table className="w-full min-w-[36rem] border-collapse text-sm">
          <caption className="sr-only">
            {`Observed values for ${rows.length} ${
              rows.length === 1 ? "planning area" : "planning areas"
            }`}
          </caption>
          <thead>
            <tr className="border-b border-border text-left">
              <th scope="col" className="px-3 py-2 font-bold text-foreground">
                Planning area
              </th>
              <th
                scope="col"
                className="px-3 py-2 text-right font-bold text-foreground"
              >
                Median price
              </th>
              <th
                scope="col"
                className="px-3 py-2 text-right font-bold text-foreground"
              >
                Median PSF
              </th>
              <th
                scope="col"
                className="px-3 py-2 text-right font-bold text-foreground"
              >
                Transactions
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((row) => (
              <tr key={row.areaId}>
                <th
                  scope="row"
                  className="px-3 py-2 text-left font-bold text-foreground"
                >
                  <a
                    href={rowHref(row, selection)}
                    className="text-foreground underline-offset-4 hover:underline"
                  >
                    {row.areaName}
                  </a>
                </th>
                <TableCell row={row} metric="median_price" />
                <TableCell row={row} metric="median_psf" />
                <TableCell row={row} metric="volume" />
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {rows.length === 0 ? (
        <p className="mt-4 rounded border border-border bg-muted px-3 py-2 text-sm text-muted-foreground">
          No planning areas match these settings, so the table has no rows.
          Widen the period, clear the search or lower the sample threshold.
        </p>
      ) : null}
    </div>
  );
}

export interface ExplorerViewProps extends ExplorerListProps {
  view: ExplorerViewKind;
  onViewChange: (view: ExplorerViewKind) => void;
}

export default function ExplorerView({
  view,
  onViewChange,
  ...listProps
}: ExplorerViewProps) {
  const { dataset, selection } = listProps;
  const tabRefs = useRef<
    Partial<Record<ExplorerViewKind, HTMLButtonElement | null>>
  >({});

  /** Move selection to another tab and put focus on it, per the tab pattern. */
  const selectAndFocus = (next: ExplorerViewKind) => {
    onViewChange(next);
    tabRefs.current[next]?.focus();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const current = EXPLORER_VIEW_TABS.findIndex((tab) => tab.value === view);
    if (current < 0) return;

    let nextIndex: number | null = null;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      nextIndex = (current + 1) % EXPLORER_VIEW_TABS.length;
    } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
      nextIndex =
        (current - 1 + EXPLORER_VIEW_TABS.length) % EXPLORER_VIEW_TABS.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = EXPLORER_VIEW_TABS.length - 1;
    }

    if (nextIndex === null) return;
    event.preventDefault();
    selectAndFocus(EXPLORER_VIEW_TABS[nextIndex].value);
  };

  return (
    <div
      id={EXPLORER_RESULTS_ID}
      tabIndex={-1}
      className="min-w-0 scroll-mt-20 focus:outline-none"
    >
      <div
        role="tablist"
        aria-label="Explorer view"
        className="flex flex-wrap gap-2"
      >
        {EXPLORER_VIEW_TABS.map((tab) => {
          const selected = tab.value === view;
          return (
            <button
              key={tab.value}
              ref={(element) => {
                tabRefs.current[tab.value] = element;
              }}
              type="button"
              role="tab"
              id={tabId(tab.value)}
              aria-selected={selected}
              aria-controls={PANEL_ID}
              tabIndex={selected ? 0 : -1}
              onClick={() => onViewChange(tab.value)}
              onKeyDown={handleKeyDown}
              className={`rounded border px-3 py-2 text-sm ${
                selected
                  ? "border-[hsl(var(--teal))] bg-accent font-bold text-[hsl(var(--teal))]"
                  : "border-input bg-card font-medium text-foreground"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      <div
        role="tabpanel"
        id={PANEL_ID}
        aria-labelledby={tabId(view)}
        className="mt-4"
      >
        {view === "list" ? <ExplorerList {...listProps} /> : null}
        {view === "map" ? (
          <ExplorerMap dataset={dataset} selection={selection} />
        ) : null}
        {view === "table" ? (
          <ExplorerTable dataset={dataset} selection={selection} />
        ) : null}
      </div>
    </div>
  );
}
