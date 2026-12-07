/**
 * Monthly history view model for an area fieldnote (RF10 slice 2b).
 *
 * The monthly payload is the one asset big enough to matter (up to ~233 KB), so
 * the fieldnote fetches it **only when the reader asks** and this module keeps
 * the derivation pure and testable.
 *
 * Two rules from RF09 that this module exists to keep:
 * - Months are enumerated from `history.months` (the published grid), never from
 *   `coverage.firstMonth`/`lastMonth` — the grid may contain an interior gap.
 * - A month inside the grid with zero sales is a verified `no-sales` reading; a
 *   month outside the grid, or an area the release does not carry, is
 *   `missing-source`. Neither is ever rendered as 0.
 */

import {
  readMonth,
  type MonthlyHistory,
  type MonthlyReading,
  type PropertyTypeId,
} from "./observed-monthly";

/** How many of the newest covered months the fieldnote renders. */
export const HISTORY_MONTH_LIMIT = 24;

export interface AreaHistoryView {
  /** Grid months rendered, oldest → newest. */
  months: string[];
  rows: MonthlyReading[];
  /** True when at least one rendered month has observed sales. */
  hasObservations: boolean;
  /** Rendered months that are verified zeros (inside the grid, no sales). */
  noSalesMonths: number;
  /** The payload's own coverage statement. */
  coverageRule: string;
  cutoffMonth: string;
}

/**
 * Rows for one area, newest `limit` grid months.
 *
 * An area the release does not carry returns an empty view rather than a grid
 * of "missing" rows: absence of the area and absence of a month are different
 * facts, and the fieldnote states the first one itself.
 */
export function buildAreaHistoryView(
  history: MonthlyHistory,
  areaId: string,
  limit: number = HISTORY_MONTH_LIMIT,
): AreaHistoryView {
  if (!history.seriesById.has(areaId)) {
    return {
      months: [],
      rows: [],
      hasObservations: false,
      noSalesMonths: 0,
      coverageRule: history.coverage.rule,
      cutoffMonth: history.cutoffMonth,
    };
  }

  const grid = history.months;
  const start = Math.max(0, grid.length - Math.max(1, limit));
  const months = grid.slice(start);
  const rows = months.map((month) => readMonth(history, areaId, month));

  return {
    months,
    rows,
    hasObservations: rows.some((row) => row.status === "available"),
    noSalesMonths: rows.filter((row) => row.status === "no-sales").length,
    coverageRule: history.coverage.rule,
    cutoffMonth: history.cutoffMonth,
  };
}

/** Reader-facing sentence for one month's status. */
export function monthStatusLabel(row: MonthlyReading): string {
  if (row.status === "no-sales") return "No observed sales";
  if (row.status === "missing-source") return "Not covered by this release";
  return "";
}

// ---------------------------------------------------------------------------
// Panel state: one initial load, then refreshes that never blank the table
//
// The defect this exists to prevent (R05/F07): a failed re-verification used to
// replace the panel with an error, deleting rows the reader had already been
// shown as verified. Initial load and refresh are therefore different
// transitions, and every committed state carries the identity of the request
// that produced it, so a view can never be shown for another area, property
// type or base path.
// ---------------------------------------------------------------------------

/** The request a panel is showing (or about to show). */
export interface HistoryRequest {
  base: string;
  property: PropertyTypeId;
  areaId: string;
}

/** Stable key for one request; state committed for another key is not shown. */
export function historyIdentity(request: HistoryRequest): string {
  return JSON.stringify([request.base, request.property, request.areaId]);
}

/** Rows that were verified, plus the release identity that verified them. */
export interface VerifiedHistory {
  identity: string;
  view: AreaHistoryView;
  /** Manifest generation id recomputed for this view. */
  generation: string;
  /** Payload cutoff month (part of the verified payload itself). */
  cutoffMonth: string;
}

/**
 * Panel state. Every non-idle state carries the identity of its request: an
 * attempt is only "loading" for the request it was started for, so a scope
 * change can never leave the panel showing another request's progress or error
 * with no load control.
 */
export type HistoryPanelState =
  | { kind: "idle" }
  | { kind: "loading"; identity: string }
  | {
      kind: "ready";
      verified: VerifiedHistory;
      /** True while a re-verification of the same identity is in flight. */
      refreshing: boolean;
      /** Why the last refresh failed; null once a refresh succeeds. */
      refreshError: string | null;
    }
  | { kind: "error"; identity: string; message: string };

/** Identity a state belongs to, or `null` for idle. */
export function historyStateIdentity(
  state: HistoryPanelState,
): string | null {
  if (state.kind === "loading" || state.kind === "error") {
    return state.identity;
  }
  if (state.kind === "ready") return state.verified.identity;
  return null;
}

/**
 * Drop state that belongs to a previous request.
 *
 * Called when the panel's identity changes: the stored attempt is replaced by an
 * explicit idle state, so the reader always gets a load control for the request
 * the panel now represents (and never another request's progress, error or
 * verified rows).
 */
export function resetHistoryForIdentity(
  state: HistoryPanelState,
  identity: string,
): HistoryPanelState {
  const current = historyStateIdentity(state);
  if (current === null || current === identity) return state;
  return { kind: "idle" };
}

/**
 * Transition for a new attempt.
 *
 * A refresh of the request already on screen keeps the verified view and records
 * that it is being re-verified; anything else blocks the panel under the new
 * request's identity.
 */
export function beginHistoryLoad(
  state: HistoryPanelState,
  identity: string,
): HistoryPanelState {
  if (state.kind === "ready" && state.verified.identity === identity) {
    return { ...state, refreshing: true, refreshError: null };
  }
  return { kind: "loading", identity };
}

/**
 * Transition for a successful attempt: the new view replaces the old one
 * wholesale (rows are never merged across releases) and clears any warning.
 */
export function applyHistorySuccess(
  verified: VerifiedHistory,
): HistoryPanelState {
  return { kind: "ready", verified, refreshing: false, refreshError: null };
}

/**
 * Transition for a failed attempt.
 *
 * If this identity already has verified rows, they stay exactly as verified and
 * the failure is reported beside them; otherwise there is nothing honest to
 * show and the panel becomes an error state for that request.
 */
export function applyHistoryFailure(
  state: HistoryPanelState,
  message: string,
  requestedIdentity: string,
): HistoryPanelState {
  if (state.kind === "ready") {
    if (state.verified.identity === requestedIdentity) {
      return { ...state, refreshing: false, refreshError: message };
    }
    // A failure reported for a request this panel no longer represents says
    // nothing about the verified rows it does represent: drop it.
    return state;
  }
  return { kind: "error", identity: requestedIdentity, message };
}

/** What the panel may render for one identity. */
export type HistoryDisplay =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | {
      kind: "ready";
      view: AreaHistoryView;
      refreshing: boolean;
      refreshError: string | null;
      generation: string;
      cutoffMonth: string;
    };

/**
 * Resolve the render state for `identity`.
 *
 * A state belonging to another request resolves to `idle` — never to its own
 * loading, error or verified rows — so a scope change always leaves a loadable
 * panel rather than another request's progress or values.
 */
export function historyDisplay(
  state: HistoryPanelState,
  identity: string,
): HistoryDisplay {
  switch (state.kind) {
    case "ready":
      if (state.verified.identity !== identity) return { kind: "idle" };
      return {
        kind: "ready",
        view: state.verified.view,
        refreshing: state.refreshing,
        refreshError: state.refreshError,
        generation: state.verified.generation,
        cutoffMonth: state.verified.cutoffMonth,
      };
    case "loading":
      return state.identity === identity ? { kind: "loading" } : { kind: "idle" };
    case "error":
      return state.identity === identity
        ? { kind: "error", message: state.message }
        : { kind: "idle" };
    default:
      return { kind: "idle" };
  }
}

/**
 * The view a panel may render for `identity`, or `null`.
 *
 * A committed view for a different identity is withheld, not relabelled: after a
 * selection change the reader sees an unloaded panel rather than another
 * area's (or property type's) numbers under the new heading.
 */
export function visibleHistoryView(
  state: HistoryPanelState,
  identity: string,
): AreaHistoryView | null {
  const display = historyDisplay(state, identity);
  return display.kind === "ready" ? display.view : null;
}
