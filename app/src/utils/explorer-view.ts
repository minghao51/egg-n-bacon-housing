/**
 * The `/explore` representation vocabulary: `list`, `map`, `table`.
 *
 * The view lives beside the selection, not inside it: `explorer-selection.ts`
 * owns the filter state, and the representation is a presentation choice with
 * the same "unknown value falls back to the documented default" rule.
 *
 * It is its own module (rather than living in `ExplorerView.tsx`) because two
 * non-React consumers need the same vocabulary:
 *
 * - `area-links.ts`, which builds the fieldnote link and validates the return
 *   query, must stay free of React so the static `/areas/[slug]` page and the
 *   islands can both import it; and
 * - `ExplorerWorkspace.tsx`, which owns the address bar.
 *
 * One list, one parser, one serialiser — a second copy would let the link and
 * the tablist drift (R09/F16).
 *
 * Pure and client-safe: no React, no DOM, no `window`.
 */

/** The three representations of the same dataset. */
export type ExplorerViewKind = "list" | "map" | "table";

/** Query parameter that carries the view. Not part of `ExplorerSelection`. */
export const EXPLORER_VIEW_QUERY_KEY = "view";

/** The documented default, and the value the URL omits. */
export const EXPLORER_VIEW_DEFAULT: ExplorerViewKind = "list";

/**
 * Tab labels. The design sheet's first tab is "Chart + list"; this slice has no
 * chart, so the label says what the tab actually shows.
 */
export const EXPLORER_VIEW_TABS: readonly {
  value: ExplorerViewKind;
  label: string;
}[] = [
  { value: "list", label: "List" },
  { value: "map", label: "Map" },
  { value: "table", label: "Table" },
];

/**
 * Parse a `?view=` value with the same fallback rule as the rest of the
 * explorer state: an unknown or malformed value lands on the documented
 * default, never on a different valid view.
 */
export function parseExplorerView(value: string | null): ExplorerViewKind {
  if (value === null) return EXPLORER_VIEW_DEFAULT;
  // Exact matching, like every other enumerated query parameter: a misspelt or
  // differently-cased value falls back to the documented default instead of
  // being silently coerced.
  for (const tab of EXPLORER_VIEW_TABS) {
    if (tab.value === value) return tab.value;
  }
  return EXPLORER_VIEW_DEFAULT;
}

/** True when `value` is one of the published view ids. */
export function isExplorerView(value: string): value is ExplorerViewKind {
  return EXPLORER_VIEW_TABS.some((tab) => tab.value === value);
}

/** The value to write into the address bar, or `null` for the default. */
export function serializeExplorerView(view: ExplorerViewKind): string | null {
  return view === EXPLORER_VIEW_DEFAULT ? null : view;
}
