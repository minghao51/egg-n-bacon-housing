/**
 * Parse markdown tables from markdown content
 */

export interface TableData {
  headers: string[];
  rows: string[][];
  caption?: string;
}

export interface ChartConfig {
  types: ("time-series" | "comparison")[];
  columns?: string[];
  title?: string;
}

export interface ParsedMarkdown {
  content: string;
  tables: TableData[];
}

/**
 * Extract all tables from markdown content
 */
export function extractTables(markdown: string): TableData[] {
  const tables: TableData[] = [];
  const lines = markdown.split("\n");
  let currentTable: TableData | null = null;
  let inTable = false;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();

    // Check if line starts a table (has | characters)
    if (line.startsWith("|") && line.endsWith("|")) {
      if (!inTable) {
        // Start of new table
        inTable = true;
        currentTable = {
          headers: [],
          rows: [],
        };

        // Parse header row
        currentTable.headers = line
          .split("|")
          .slice(1, -1)
          .map((h) => h.trim());
      } else {
        // Check if this is separator row (contains only -, |, and spaces)
        const isSeparator = /^[\|\s\-:]+$/.test(line);

        if (!isSeparator && currentTable) {
          // Data row
          const row = line
            .split("|")
            .slice(1, -1)
            .map((cell) => cell.trim());
          currentTable.rows.push(row);
        }
      }
    } else if (inTable && currentTable) {
      // End of table
      tables.push(currentTable);
      currentTable = null;
      inTable = false;
    }
  }

  // Handle case where file ends with table
  if (inTable && currentTable) {
    tables.push(currentTable);
  }

  return tables;
}

/**
 * Detect if a table contains time-series data
 */
export function isTimeSeriesTable(table: TableData): boolean {
  if (table.headers.length === 0 || table.rows.length === 0) {
    return false;
  }

  // Check if first column header suggests time
  const firstHeader = table.headers[0].toLowerCase();
  const timeKeywords = [
    "month",
    "date",
    "year",
    "quarter",
    "time",
    "period",
    "q1",
    "q2",
    "q3",
    "q4",
  ];

  return timeKeywords.some((keyword) => firstHeader.includes(keyword));
}

/**
 * Detect if a table contains comparison data
 */
export function isComparisonTable(table: TableData): boolean {
  if (table.headers.length < 2) {
    return false;
  }

  const rowCount = table.rows.length;
  if (rowCount < 2) {
    return false;
  }

  const nonNumericFirstColCount = table.rows.filter(
    (row) => row.length > 0 && parseNumericValue(row[0]) === null,
  ).length;

  const numericOtherCellCount = table.rows.reduce(
    (count, row) =>
      count +
      row.slice(1).filter((cell) => parseNumericValue(cell) !== null).length,
    0,
  );

  const totalOtherCellCount = table.rows.reduce(
    (count, row) => count + Math.max(0, row.length - 1),
    0,
  );

  if (totalOtherCellCount === 0) {
    return false;
  }

  return (
    nonNumericFirstColCount / rowCount >= 0.6 &&
    numericOtherCellCount / totalOtherCellCount >= 0.6
  );
}

/**
 * Parse numeric value from cell, handling currency and percentage formats
 */
export function parseNumericValue(value: string): number | null {
  if (!value || value.trim() === "") {
    return null;
  }

  const normalized = value.trim();

  // Skip cells that are mostly descriptive text or compound/range values.
  if (
    /[a-zA-Z]/.test(normalized) ||
    /\b(?:of|to|vs|baseline)\b/i.test(normalized) ||
    /^p\s*=/.test(normalized) ||
    /\[[^\]]+\]/.test(normalized)
  ) {
    return null;
  }

  if (
    /^\d+\s*-\s*\d+/.test(normalized) ||
    /^[-+]?~?\d+%?\s+/.test(normalized)
  ) {
    return null;
  }

  // Remove currency symbols, commas, and percentage signs
  const cleaned = normalized
    .replace(/[$SGD]/gi, "")
    .replace(/,/g, "")
    .replace(/%/g, "")
    .replace(/[()]/g, "")
    .replace(/^~/, "")
    .replace(/\s*\/\s*(100m|km)\b/gi, "")
    .replace(/\s*(psf|sqm|yoy)\b/gi, "")
    .trim();

  if (!/^[-+]?\d*\.?\d+$/.test(cleaned)) {
    return null;
  }

  const parsed = Number(cleaned);
  return isNaN(parsed) ? null : parsed;
}

/**
 * Convert table data to chart-ready format
 */
export interface ChartData {
  labels: string[];
  datasets: {
    label: string;
    data: (number | null)[];
  }[];
}

/** Coarse unit inferred from a column header, used to keep axes honest. */
export type ChartUnit = "percent" | "currency" | "count" | "number";

export const CHART_UNIT_LABELS: Readonly<Record<ChartUnit, string>> = {
  percent: "percentage",
  currency: "S$",
  count: "transaction count",
  number: "index / score",
};

/**
 * Infer a column's unit from its header text.
 *
 * Mixing a currency premium, a per-square-foot price and a transaction count on
 * one numeric axis produces a meaningless chart, so callers group by this
 * before rendering.
 */
export function inferChartUnit(header: string): ChartUnit {
  const label = header.toLowerCase();
  if (
    label.includes("%") ||
    label.includes("yield") ||
    label.includes("accuracy") ||
    label.includes("acc ") ||
    label.endsWith("acc") ||
    label.includes("r²") ||
    label.includes("r2") ||
    label.includes("discount") ||
    label.includes("cagr") ||
    label.includes("growth")
  ) {
    return "percent";
  }
  if (
    label.includes("$") ||
    label.includes("psf") ||
    label.includes("psm") ||
    label.includes("price") ||
    label.includes("premium") ||
    label.includes("rent") ||
    label.includes("coefficient")
  ) {
    return "currency";
  }
  if (
    label.includes("transaction") ||
    label.includes("record") ||
    label.includes("count") ||
    label.includes("volume")
  ) {
    return "count";
  }
  return "number";
}

/**
 * Split chart data into one dataset group per unit, preserving column order.
 *
 * A single-unit table returns one group, so existing single-unit charts keep
 * their current shape.
 */
export function splitDatasetsByUnit(
  data: ChartData,
): { unit: ChartUnit; data: ChartData }[] {
  const groups = new Map<ChartUnit, ChartData["datasets"]>();
  for (const dataset of data.datasets) {
    const unit = inferChartUnit(dataset.label);
    const existing = groups.get(unit);
    if (existing) {
      existing.push(dataset);
    } else {
      groups.set(unit, [dataset]);
    }
  }

  return [...groups.entries()].map(([unit, datasets]) => ({
    unit,
    data: { labels: data.labels, datasets },
  }));
}

/**
 * Remove datasets whose values are all missing.
 *
 * An all-missing series usually means the source cells cannot be parsed (for
 * example a "±18.58%" uncertainty column); rendering it would show an empty
 * legend entry and imply the data was plotted.
 */
export function dropEmptyDatasets(data: ChartData): {
  data: ChartData;
  dropped: string[];
} {
  const kept: ChartData["datasets"] = [];
  const dropped: string[] = [];

  for (const dataset of data.datasets) {
    if (dataset.data.some((value) => value !== null)) {
      kept.push(dataset);
    } else {
      dropped.push(dataset.label);
    }
  }

  return { data: { labels: data.labels, datasets: kept }, dropped };
}

/**
 * A registered presentation alias for one table header.
 *
 * Ownership and removal conditions live with the entry so a later edit cannot
 * quietly widen the map into fuzzy matching. An entry is only justified when a
 * published chart marker names a column more briefly than the frozen table
 * header it obviously means, and the target header is unambiguous.
 */
export interface ChartColumnAlias {
  /** Header exactly as the table spells it (markdown escapes already resolved). */
  header: string;
  /** Published source whose chart marker uses the shorter label. */
  source: string;
  /** Owner and removal condition for this entry. */
  owner: string;
}

/**
 * Whitelisted chart-marker labels that map to one exact table header.
 *
 * Keys are matched case-insensitively against the requested label; values must
 * name a header verbatim. There is no prefix, substring or similarity matching
 * here: a label absent from this map and from the table is reported as missing
 * (F09), never paired with a lookalike column.
 *
 * Owned by `app/src/utils/data-parser.ts` (analytics chart renderer).
 */
export const CHART_COLUMN_ALIASES: Readonly<Record<string, ChartColumnAlias>> =
  Object.freeze({
    // `docs/analytics/editions/legacy/2026-11-12/mrt-impact.md` §2 (frozen
    // 2026-11-12 bytes) and the current `docs/analytics/mrt-impact.md` §2 ask
    // for `MRT Premium`; the table header is `MRT Premium per 100m`. Without
    // this entry the marker renders a chart of PSF and transaction counts under
    // the title "Town-level MRT premium variation", claiming the one thing the
    // chart is not showing.
    "mrt premium": {
      header: "MRT Premium per 100m",
      source:
        "docs/analytics/editions/legacy/2026-11-12/mrt-impact.md §2 (frozen); docs/analytics/mrt-impact.md §2",
      owner:
        "app/src/utils/data-parser.ts — analytics chart renderer. Remove when the marker is rewritten to the full header in a new edition; never by editing frozen markdown.",
    },
  });

/**
 * Resolution of one column named by a chart marker.
 *
 * `unmatched` (no such header) and `ambiguous` (several candidates, or the same
 * column requested twice) are separate states from `exact`/`alias`, so a caller
 * can tell a marker mistake from a matched column whose cells cannot be plotted.
 */
export interface ChartColumnMatch {
  /** The label exactly as the marker spelled it. */
  requested: string;
  /** Header this label resolved to, or null when it did not resolve. */
  header: string | null;
  /** Column index in `TableData.headers`, or null when it did not resolve. */
  index: number | null;
  status: "exact" | "alias" | "unmatched" | "ambiguous";
  /** Competing headers, for an ambiguous match. */
  candidates: string[];
  /** Why an ambiguous match was rejected. */
  reason: "duplicate-header" | "duplicate-selection" | null;
}

/**
 * Full outcome of resolving a chart marker's requested columns against a table.
 *
 * `data` stays the chart-ready series (so callers that only need a chart can use
 * `tableToChartData`), while `matches`, `unmatched`, `ambiguous` and
 * `unparseable` carry the intent the renderer must be able to report.
 */
export interface ChartSelection {
  data: ChartData | null;
  matches: ChartColumnMatch[];
  /** Requested labels with no matching header (exact or registered alias). */
  unmatched: string[];
  /** Requested labels that resolved to several columns, or were repeated. */
  ambiguous: string[];
  /** Matched columns whose cells hold no numeric value at all. */
  unparseable: string[];
  /** True when every requested column resolved once and can be plotted. */
  complete: boolean;
}

function indicesOfHeader(headers: string[], header: string): number[] {
  const indices: number[] = [];
  headers.forEach((candidate, index) => {
    if (candidate === header) indices.push(index);
  });
  return indices;
}

function resolveChartColumn(
  headers: string[],
  requested: string,
): ChartColumnMatch {
  const match: ChartColumnMatch = {
    requested,
    header: null,
    index: null,
    status: "unmatched",
    candidates: [],
    reason: null,
  };

  const exact = indicesOfHeader(headers, requested);
  if (exact.length === 1) {
    return {
      ...match,
      header: requested,
      index: exact[0],
      status: "exact",
    };
  }
  if (exact.length > 1) {
    return {
      ...match,
      status: "ambiguous",
      candidates: [requested],
      reason: "duplicate-header",
    };
  }

  const alias = CHART_COLUMN_ALIASES[requested.toLowerCase()];
  if (alias === undefined) return match;

  const aliased = indicesOfHeader(headers, alias.header);
  if (aliased.length === 1) {
    return {
      ...match,
      header: alias.header,
      index: aliased[0],
      status: "alias",
    };
  }
  if (aliased.length > 1) {
    return {
      ...match,
      status: "ambiguous",
      candidates: [alias.header],
      reason: "duplicate-header",
    };
  }
  // The alias target is not in this table: still a missing column, never a
  // reason to pick a different one.
  return match;
}

/**
 * Resolve a chart marker's requested columns against a table without deciding
 * how to present the gaps.
 *
 * Column order follows the request order (matching the marker, not the table),
 * and each dataset keeps a null cell for an unparseable value so partially
 * published columns stay honest. Auto-detection (no `valueColumns`) keeps its
 * existing behaviour: every column with at least one numeric cell is a series.
 */
/** Numeric columns when a table is charted without an explicit request. */
function autoDetectNumericIndices(table: TableData): number[] {
  const indices: number[] = [];
  for (let i = 1; i < table.headers.length; i++) {
    const hasNumericData = table.rows.some(
      (row) => parseNumericValue(row[i] || "") !== null,
    );
    if (hasNumericData) indices.push(i);
  }
  return indices;
}

/**
 * Reject two requested labels that land on the same column.
 *
 * Charting one column twice is a marker mistake, not a comparison; both entries
 * become ambiguous so the caller withholds instead of drawing it.
 */
function rejectDuplicateSelections(matches: ChartColumnMatch[]): void {
  const byIndex = new Map<number, ChartColumnMatch[]>();
  for (const match of matches) {
    if (match.index === null) continue;
    const group = byIndex.get(match.index);
    if (group === undefined) {
      byIndex.set(match.index, [match]);
    } else {
      group.push(match);
    }
  }

  for (const group of byIndex.values()) {
    if (group.length < 2) continue;
    for (const match of group) {
      match.status = "ambiguous";
      match.reason = "duplicate-selection";
      match.candidates = match.header === null ? [] : [match.header];
      match.header = null;
      match.index = null;
    }
  }
}

export function tableToChartSelection(
  table: TableData,
  valueColumns?: string[],
): ChartSelection {
  const empty: ChartSelection = {
    data: null,
    matches: [],
    unmatched: [],
    ambiguous: [],
    unparseable: [],
    complete: false,
  };
  if (table.rows.length === 0) return empty;

  const labelIndex = 0;
  const requested = valueColumns
    ?.map((column) => column.trim())
    .filter((column) => column !== "");

  let dataIndices: number[];
  let matches: ChartColumnMatch[];

  if (requested === undefined) {
    dataIndices = autoDetectNumericIndices(table);
    matches = dataIndices.map((index) => ({
      requested: table.headers[index],
      header: table.headers[index],
      index,
      status: "exact" as const,
      candidates: [],
      reason: null,
    }));
  } else {
    matches = requested.map((label) => resolveChartColumn(table.headers, label));
    rejectDuplicateSelections(matches);

    dataIndices = matches
      .filter((match) => match.index !== null)
      .map((match) => match.index as number);
  }

  const labels = table.rows.map((row) => row[labelIndex] || "");
  const datasets = dataIndices.map((colIndex) => ({
    label: table.headers[colIndex],
    data: table.rows.map((row) => parseNumericValue(row[colIndex] || "")),
  }));

  // A matched column with no numeric cell in any row cannot be plotted: it is a
  // different gap from an unmatched request, and the renderer reports it as such.
  const unparseable = datasets
    .filter((dataset) => dataset.data.every((value) => value === null))
    .map((dataset) => dataset.label);

  const unmatched = matches
    .filter((match) => match.status === "unmatched")
    .map((match) => match.requested);
  const ambiguous = matches
    .filter((match) => match.status === "ambiguous")
    .map((match) => match.requested);

  const data: ChartData | null =
    datasets.length > 0 ? { labels, datasets } : null;

  return {
    data,
    matches,
    unmatched,
    ambiguous,
    unparseable,
    complete:
      data !== null &&
      unmatched.length === 0 &&
      ambiguous.length === 0 &&
      unparseable.length === 0,
  };
}

/**
 * Human-readable reasons an explicitly requested chart cannot be drawn.
 *
 * Names the requested label so a reader can fix the marker or the table, and
 * keeps "not a column here" separate from "this column has no plottable value".
 */
export function describeChartSelectionGaps(
  selection: ChartSelection,
): string[] {
  const reasons: string[] = [];

  for (const match of selection.matches) {
    if (match.status === "unmatched") {
      reasons.push(`“${match.requested}” is not a column header in this table`);
    } else if (match.status === "ambiguous") {
      reasons.push(
        match.reason === "duplicate-selection"
          ? `“${match.requested}” is requested more than once`
          : `“${match.requested}” matches more than one column header (${match.candidates.join(", ")})`,
      );
    }
  }

  for (const header of selection.unparseable) {
    reasons.push(
      `“${header}” holds no single numeric value in any row (ranges, ± uncertainty or text)`,
    );
  }

  return reasons;
}

/**
 * Chart-ready data for a table.
 *
 * Kept as the low-level accessor used by callers that auto-detect columns; a
 * caller that must report resolver intent uses `tableToChartSelection` so an
 * unmatched request cannot disappear silently.
 */
export function tableToChartData(
  table: TableData,
  valueColumns?: string[],
): ChartData | null {
  return tableToChartSelection(table, valueColumns).data;
}

/**
 * Parse HTML Table Element into TableData
 */
export function parseTableFromElement(
  tableElement: HTMLTableElement,
): TableData | null {
  const headers: string[] = [];
  const rows: string[][] = [];

  // Parse Headers
  const thead = tableElement.querySelector("thead");
  if (thead) {
    const headerCells = thead.querySelectorAll("th");
    headerCells.forEach((th) => headers.push(th.textContent?.trim() || ""));
  } else {
    // Try to find first row as header if no thead
    const firstRow = tableElement.querySelector("tr");
    if (firstRow) {
      const cells = firstRow.querySelectorAll("th, td");
      cells.forEach((cell) => headers.push(cell.textContent?.trim() || ""));
    }
  }

  // Parse Rows
  const tbody = tableElement.querySelector("tbody");
  const rowElements = tbody
    ? tbody.querySelectorAll("tr")
    : tableElement.querySelectorAll("tr");

  rowElements.forEach((tr) => {
    // Skip header row if we already parsed it from tr (when no thead)
    if (!tbody && tr === tableElement.querySelector("tr")) return;

    const row: string[] = [];
    const cells = tr.querySelectorAll("td");

    // Only process if it looks like a data row
    if (cells.length > 0) {
      cells.forEach((td) => row.push(td.textContent?.trim() || ""));
      rows.push(row);
    }
  });

  if (headers.length === 0 && rows.length === 0) return null;

  return {
    headers,
    rows,
    caption: tableElement.caption?.textContent || undefined,
  };
}

export function parseChartConfigFromElement(
  tableElement: HTMLTableElement,
): ChartConfig | null {
  const previousElement = tableElement.previousElementSibling;

  if (!(previousElement instanceof HTMLElement)) {
    return null;
  }

  if (previousElement.dataset.chartMetadata !== "true") {
    return null;
  }

  const rawTypes =
    previousElement.dataset.chart?.split(",").map((type) => type.trim()) ?? [];
  const validTypes = rawTypes.filter(
    (type): type is "time-series" | "comparison" =>
      type === "time-series" || type === "comparison",
  );

  if (validTypes.length === 0) {
    return null;
  }

  const columns = previousElement.dataset.chartColumns
    ?.split(",")
    .map((column) => column.trim())
    .filter(Boolean);

  const title = previousElement.dataset.chartTitle?.trim();

  return {
    types: validTypes,
    columns: columns && columns.length > 0 ? columns : undefined,
    title: title || undefined,
  };
}
