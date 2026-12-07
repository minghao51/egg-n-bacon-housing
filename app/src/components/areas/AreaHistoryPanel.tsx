/**
 * Monthly history for an area fieldnote (RF10 slice 2b; R05 last-verified state).
 *
 * The monthly payload is the largest asset in the release (up to ~233 KB per
 * property type), so nothing is fetched until the reader asks. The island then
 * verifies the payload against the published manifest before rendering a single
 * number: a tampered or missing payload is an error state, not a shorter series.
 *
 * Rules carried from RF09:
 * - A month inside the grid with zero sales is `no-sales` — a verified zero, not
 *   a gap and not "cold".
 * - A month outside the grid, or an area the release does not carry, is
 *   `missing-source` and never renders as 0.
 *
 * R05/F07 — initial load and re-verification are different transitions:
 * - Rows that were verified stay on screen when a later re-verification fails;
 *   the failure is reported beside them with a retry, and it names the release
 *   generation and cutoff those rows were verified against, so last-verified
 *   values are never presented as a newly verified release.
 * - A successful re-verification replaces the view wholesale (rows are never
 *   merged across identities) and clears the warning.
 * - One attempt per panel at a time: a second click while a request is in
 *   flight is ignored, and a response that arrives after the request was
 *   superseded, the identity changed, or the island unmounted is dropped by the
 *   shared request tracker.
 * - Status and errors are announced in live regions and the retry controls stay
 *   in place, so focus is never removed from the control the reader used.
 *
 * R11/F19 — the *initial* load is the one transition whose trigger disappears:
 * - The load button (and its Retry) is replaced by the revealed body (or by
 *   the error and its Retry control), so focus would otherwise fall to `<body>`.
 *   The panel hands focus to the new surface instead: the named, scrollable
 *   table region on success — or the equivalent named region when the verified
 *   response carries no rows — and the Retry control on failure, whose notice
 *   is a live `alert`.
 * - Re-verification is unchanged: the notice is announced and the control the
 *   reader used keeps focus (see `RefreshFailureNotice`).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { RefObject } from "react";

import {
  applyHistoryFailure,
  applyHistorySuccess,
  beginHistoryLoad,
  buildAreaHistoryView,
  historyDisplay,
  historyIdentity,
  monthStatusLabel,
  resetHistoryForIdentity,
  type AreaHistoryView,
  type HistoryPanelState,
  type HistoryRequest,
} from "@/utils/area-history";
import type { PropertyTypeId } from "@/utils/observed-monthly";
import {
  currentAreaSectionScope,
  subscribeAreaSectionScope,
} from "@/utils/area-scope";
import {
  loadObservedHistory,
  loadVerifiedV2Manifest,
} from "@/utils/observed-pack-loader";
import { createRequestTracker } from "@/utils/request-state";

export interface AreaHistoryPanelProps {
  areaName: string;
  /** Pack geography id (`"PUNGGOL"`), not the route slug. */
  areaId: string;
  /**
   * The build-time default section's property.
   *
   * It is what the static page shows — and what a reader without JavaScript
   * keeps — but it is only the default. The section panel publishes the
   * property actually on screen through `@/utils/area-scope`, and this panel
   * follows it (R09/F17).
   */
  property: PropertyTypeId;
  /** Deployment base without its trailing slash ("" at the root path). */
  base: string;
}

const PROPERTY_LABELS: Record<PropertyTypeId, string> = {
  hdb: "HDB resale",
  ec: "executive condominium",
  condo: "private residential",
  all: "all residential",
};

type HistoryResult =
  | {
      ok: true;
      view: AreaHistoryView;
      generation: string;
      cutoffMonth: string;
    }
  | { ok: false; message: string };

function formatCount(value: number | null): string {
  return value === null ? "—" : value.toLocaleString("en-US");
}

function formatPrice(value: number | null): string {
  return value === null
    ? "—"
    : `S$${Math.round(value).toLocaleString("en-US")}`;
}

function formatPsf(value: number | null): string {
  return value === null
    ? "—"
    : `S$${Math.round(value).toLocaleString("en-US")}`;
}

/**
 * Verify the release identity, then the one payload this panel will render.
 *
 * The manifest is checked by the shared `loadVerifiedV2Manifest` operation, so
 * this path recomputes the generation identity exactly like the core pack
 * loader: a manifest edited around its payloads cannot lend its identity to a
 * rendered month. Only after that does `loadObservedHistory` verify (and fetch)
 * the single property payload, which keeps the other three monthly payloads
 * unrequested.
 */
async function fetchHistory(
  base: string,
  property: PropertyTypeId,
  areaId: string,
): Promise<HistoryResult> {
  const baseUrl = base === "" ? "/" : `${base}/`;

  const published = await loadVerifiedV2Manifest({ baseUrl });
  if (published.state === "absent") {
    return {
      ok: false,
      message:
        "No published release manifest was found, so no monthly history can be verified. Nothing is shown rather than an unverified series.",
    };
  }
  if (published.state === "invalid") {
    return {
      ok: false,
      message: `The published manifest did not verify: ${published.errors.join("; ")}.`,
    };
  }

  const loaded = await loadObservedHistory(published.manifest, property, {
    baseUrl,
  });
  if (loaded.state !== "ready") {
    return {
      ok: false,
      message: `This release does not serve a verified monthly history for ${PROPERTY_LABELS[property]}: ${loaded.errors.join("; ")}.`,
    };
  }

  return {
    ok: true,
    view: buildAreaHistoryView(loaded.history, areaId),
    generation: published.manifest.generation,
    cutoffMonth: loaded.history.cutoffMonth,
  };
}

export default function AreaHistoryPanel({
  areaName,
  areaId,
  property: defaultProperty,
  base,
}: AreaHistoryPanelProps) {
  //
  // The property type this grid represents. It starts as the build-time default
  // — exactly what the static page shows, so the no-JS/no-hydration reading
  // stays truthful — and follows the section panel once one has been
  // published (R09/F17). It is *not* the selected aggregate period: the grid is
  // its own monthly scope, which the intro states explicitly.
  const [property, setProperty] = useState<PropertyTypeId>(defaultProperty);

  //
  // Follow the shared fieldnote scope. The last published value is read first,
  // so an island that hydrates after the section panel (`client:idle` usually
  // does) starts from the section on screen instead of the build-time default.
  useEffect(() => {
    const apply = (scope: { areaId: string; property: PropertyTypeId }) => {
      if (scope.areaId !== areaId) return;
      setProperty(scope.property);
    };
    const published = currentAreaSectionScope(areaId);
    if (published !== null) apply(published);
    return subscribeAreaSectionScope(apply);
  }, [areaId]);

  const [panel, setPanel] = useState<HistoryPanelState>({ kind: "idle" });
  const trackerRef = useRef(createRequestTracker());
  const mountedRef = useRef(true);
  /** Identity of the attempt currently in flight, or null. */
  const inFlightRef = useRef<string | null>(null);
  /** True while an attempt started from the initial load control resolves. */
  const initialLoadRef = useRef(false);
  /** The render state at the moment `load` ran, for the initial-load check. */
  const displayKindRef = useRef<HistoryPanelState["kind"]>("idle");
  const retryRef = useRef<HTMLButtonElement | null>(null);
  const resultRegionRef = useRef<HTMLDivElement | null>(null);

  const request = useMemo<HistoryRequest>(
    () => ({ base, property, areaId }),
    [base, property, areaId],
  );
  const identity = useMemo(() => historyIdentity(request), [request]);

  // Latest values for the async closure: a load resolves against the request it
  // started with, never against a newer prop value.
  const requestRef = useRef(request);
  requestRef.current = request;
  const identityRef = useRef(identity);
  identityRef.current = identity;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      // Invalidate any attempt still in flight: a late resolution must not queue
      // state work for an island that no longer exists.
      trackerRef.current.next();
      inFlightRef.current = null;
    };
  }, []);

  // A scope change drops the previous request's attempt (loading or error) at
  // once, so the panel is explicitly idle and loadable for the new identity
  // instead of showing another request's progress or failure.
  useEffect(() => {
    setPanel((current) => resetHistoryForIdentity(current, identity));
  }, [identity]);

  const load = useCallback(async () => {
    const requestedIdentity = identityRef.current;
    // A duplicate concurrent re-verification of the same request would race two
    // responses for one table, so the second click is ignored instead.
    if (inFlightRef.current === requestedIdentity) return;
    inFlightRef.current = requestedIdentity;

    const token = trackerRef.current.next();
    const isActive = (): boolean =>
      mountedRef.current &&
      trackerRef.current.isCurrent(token) &&
      identityRef.current === requestedIdentity;

    // Only the initial load and its Retry remove the control the reader
    // activated; a re-verification keeps its control, so it must keep focus
    // exactly there.
    initialLoadRef.current =
      displayKindRef.current === "idle" || displayKindRef.current === "error";

    setPanel((current) => beginHistoryLoad(current, requestedIdentity));

    const started = requestRef.current;
    const result = await fetchHistory(
      started.base,
      started.property,
      started.areaId,
    );

    // A superseded, unmounted or re-scoped attempt must not touch the panel at
    // all: its result describes a request this panel no longer represents.
    if (!isActive()) {
      if (inFlightRef.current === requestedIdentity) {
        inFlightRef.current = null;
      }
      return;
    }
    inFlightRef.current = null;

    setPanel((current) =>
      result.ok
        ? applyHistorySuccess({
            identity: requestedIdentity,
            view: result.view,
            generation: result.generation,
            cutoffMonth: result.cutoffMonth,
          })
        : applyHistoryFailure(current, result.message, requestedIdentity),
    );
  }, []);

  // The render state for the request this panel currently represents. A
  // loading/error/view belonging to another request resolves to `idle` here, so
  // a scope change always leaves a load control rather than a stuck panel.
  const display = historyDisplay(panel, identity);
  displayKindRef.current = display.kind;
  const refreshing = display.kind === "ready" && display.refreshing;
  const refreshError =
    display.kind === "ready" ? display.refreshError : null;
  const initialError = display.kind === "error" ? display.message : null;

  // Hand focus to the surface an initial load reveals, because the control that
  // started it is gone by then. Every other transition leaves focus alone.
  // `resultRegion` is set for both verified outcomes — the history table and a
  // verified-empty response — so no success path drops focus to the body.
  useEffect(() => {
    if (!initialLoadRef.current || display.kind === "loading") return;
    initialLoadRef.current = false;
    if (display.kind === "error") retryRef.current?.focus();
    else if (display.kind === "ready") resultRegionRef.current?.focus();
  }, [display.kind]);

  return (
    <section
      aria-labelledby="area-history-heading"
      aria-busy={display.kind === "loading" || refreshing}
      className="mt-8 min-w-0"
      data-history-property={property}
      data-history-scope="monthly-series"
    >
      <h2
        id="area-history-heading"
        className="text-2xl font-bold text-foreground"
      >
        Monthly history
      </h2>
      <p className="mt-2 text-sm text-muted-foreground">
        Month-by-month observed sales and medians for {areaName} (
        {PROPERTY_LABELS[property]}). This grid has its own scope: the months
        of the published monthly payload, ending at the release cutoff
        &mdash; not the aggregate period selected above. It is loaded only when
        you ask for it, and nothing here is fetched on page load.
      </p>

      {display.kind === "idle" && property !== defaultProperty ? (
        <p
          className="mt-3 rounded border border-border bg-muted px-3 py-2 text-sm text-foreground"
          data-history-scope-change
        >
          The selected section is now {PROPERTY_LABELS[property]}, so this grid
          has to be loaded for that property type. No rows from another property
          type are shown.
        </p>
      ) : null}

      {display.kind === "idle" ? (
        <button
          type="button"
          onClick={load}
          className="mt-4 rounded border border-input bg-card px-4 py-2 text-sm font-bold text-foreground"
          data-history-load
        >
          Load monthly history for {PROPERTY_LABELS[property]}
        </button>
      ) : null}

      {display.kind === "loading" ? (
        <p
          role="status"
          className="mt-4 rounded border border-border bg-muted px-3 py-2 text-sm text-muted-foreground"
          data-history-loading
        >
          Verifying the monthly payload against the published manifest…
        </p>
      ) : null}

      {initialError !== null ? (
        <div
          role="alert"
          className="mt-4 rounded border border-border bg-muted px-3 py-2 text-sm"
        >
          <p className="font-bold text-foreground">
            Monthly history unavailable
          </p>
          <p className="mt-1 text-muted-foreground" data-history-error>
            {initialError}
          </p>
          <button
            ref={retryRef}
            type="button"
            onClick={load}
            className="mt-2 rounded border border-input px-3 py-1 text-sm font-bold text-foreground"
            data-history-retry
          >
            Retry
          </button>
        </div>
      ) : null}

      {display.kind === "ready" ? (
        <>
          {refreshing ? (
            <p
              role="status"
              className="mt-4 rounded border border-border bg-muted px-3 py-2 text-sm text-muted-foreground"
              data-history-refresh-status
            >
              Re-verifying the published payload… The values below stay until a
              new release verifies.
            </p>
          ) : null}

          {refreshError !== null ? (
            <RefreshFailureNotice
              message={refreshError}
              generation={display.generation}
              cutoffMonth={display.cutoffMonth}
              onRetry={load}
            />
          ) : null}

          <HistoryTable
            view={display.view}
            areaName={areaName}
            onRefresh={load}
            refreshing={refreshing}
            regionRef={resultRegionRef}
          />
        </>
      ) : null}
    </section>
  );
}

/**
 * The retained-values notice.
 *
 * `role="alert"` announces the failure without moving focus: the retry button is
 * added beside the table and the "Re-verify this payload" control the reader
 * used stays exactly where it was.
 */
function RefreshFailureNotice({
  message,
  generation,
  cutoffMonth,
  onRetry,
}: {
  message: string;
  generation: string;
  cutoffMonth: string;
  onRetry: () => void;
}) {
  return (
    <div
      role="alert"
      className="mt-4 rounded border border-border bg-muted px-3 py-2 text-sm"
      data-history-refresh-error
    >
      <p className="font-bold text-foreground">
        Re-verification failed — these are the last verified values
      </p>
      <p className="mt-1 text-muted-foreground">
        <span data-history-refresh-error-message>{message}</span> The table below
        is unchanged and still belongs to release{" "}
        <span className="font-mono text-xs">{generation.slice(0, 12)}</span>{" "}
        (cutoff {cutoffMonth}). It has not been re-verified against a newer
        release.
      </p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-2 rounded border border-input px-3 py-1 text-sm font-bold text-foreground"
        data-history-refresh-retry
      >
        Retry verification
      </button>
    </div>
  );
}

function HistoryTable({
  view,
  areaName,
  onRefresh,
  refreshing,
  regionRef,
}: {
  view: AreaHistoryView;
  areaName: string;
  onRefresh: () => void;
  refreshing: boolean;
  /** Receives focus when an initial load reveals this body (R11/F19). */
  regionRef?: RefObject<HTMLDivElement | null>;
}) {
  if (view.rows.length === 0) {
    // A verified response with no rows is still a revealed surface: the load
    // control is gone, so this named region takes focus instead of the document
    // body, and it stays in the tab order like the table region.
    return (
      <div
        ref={regionRef}
        role="region"
        aria-label={`Monthly history for ${areaName}: no monthly series published`}
        tabIndex={0}
        className="mt-4 rounded border border-border bg-muted px-3 py-2 text-sm text-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[hsl(var(--ring))]"
        data-history-empty
        data-history-region
      >
        This release carries no monthly series for {areaName} in this property
        type. Nothing is shown rather than a column of zeros.
      </div>
    );
  }

  return (
    <div className="mt-4">
      <p className="text-sm text-muted-foreground">
        Last {view.rows.length} months of the published grid, ending{" "}
        {view.cutoffMonth}. {view.coverageRule}
        {view.noSalesMonths > 0 ? (
          <>
            {" "}
            {view.noSalesMonths} of these months have no observed sales — a
            verified zero for this population, not missing data.
          </>
        ) : null}
      </p>
      {!view.hasObservations ? (
        <p className="mt-2 rounded border border-border bg-muted px-3 py-2 text-sm text-foreground">
          Every month in this window is a verified zero for {areaName}. That
          usually means the area has little or no stock of this property type,
          not a quiet market.
        </p>
      ) : null}
      <div
        ref={regionRef}
        role="region"
        aria-label={`Monthly history table for ${areaName}`}
        tabIndex={0}
        className="mt-3 overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[hsl(var(--ring))]"
        data-history-region
      >
        <table
          className="w-full min-w-[34rem] border-collapse text-sm"
          data-history-table
        >
          <caption className="sr-only">
            Monthly observed sales and medians for {areaName}
          </caption>
          <thead>
            <tr className="border-b border-border text-left">
              <th scope="col" className="py-2 pr-4 font-bold">
                Month
              </th>
              <th scope="col" className="py-2 pr-4 font-bold">
                Observed sales
              </th>
              <th scope="col" className="py-2 pr-4 font-bold">
                Median price
              </th>
              <th scope="col" className="py-2 font-bold">
                Median psf
              </th>
            </tr>
          </thead>
          <tbody>
            {view.rows.map((row) => (
              <tr
                key={row.month}
                className="border-b border-border"
                data-history-row={row.month}
                data-history-status={row.status}
              >
                <th
                  scope="row"
                  className="py-2 pr-4 text-left font-mono text-xs"
                >
                  {row.month}
                </th>
                <td className="py-2 pr-4" data-numeric>
                  {row.status === "available"
                    ? formatCount(row.transactionCount)
                    : monthStatusLabel(row)}
                </td>
                <td className="py-2 pr-4" data-numeric>
                  {formatPrice(row.medianPrice)}
                </td>
                <td className="py-2" data-numeric>
                  {formatPsf(row.medianPsf)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-sm">
        <button
          type="button"
          onClick={onRefresh}
          className="font-bold text-[hsl(var(--teal))] underline underline-offset-4 hover:no-underline"
          data-history-refresh
        >
          Re-verify this payload
        </button>
        {refreshing ? (
          <span className="ml-2 text-muted-foreground">Re-verifying…</span>
        ) : null}
      </p>
    </div>
  );
}
