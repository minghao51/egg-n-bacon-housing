/**
 * `/explore` observed-comparison workspace.
 *
 * Owns four things and nothing else: the selection (initialised from the
 * address bar, written back with `replaceState`), the list/map/table view
 * choice, the published assets the selection reads, and the release-generation
 * checks that decide whether a national baseline may be shown at all.
 *
 * Two data sources, one selection:
 *
 * - a legacy era (`whole`, `pre_covid`, `recent`, `year_2025`) reads
 *   `map_metrics.json.gz` plus `dashboard_overview.json.gz` and keeps its
 *   generation check;
 * - a concrete published period (`ttm_2026_10`, …) reads the v2 observed pack,
 *   which this island verifies itself (manifest, sizes, sha256, period parser)
 *   before building a row. An unpublished id is reported, never swapped for a
 *   different window.
 *
 * The URL is read once, before the first commit, exactly like `/dashboard/map`
 * after the S1 fix — so a deep link is never overwritten by defaults. State is
 * never derived from `window` during render.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import PublishedWindowsPanel from "@/components/observed/PublishedWindowsPanel";
import type { WindowsByType } from "@/utils/observed-pack-build";
import { type PackLoad } from "@/utils/observed-pack-loader";
import { useObservedPack } from "@/hooks/useObservedPack";
import {
  useVerifiedRelease,
  type VerifiedReleaseLoad,
} from "@/hooks/useGzipJson";
import {
  EXPLORER_DEFAULTS,
  isConcretePeriod,
  isLegacyPeriod,
  parseExplorerSelection,
  serializeExplorerSelection,
  withSelection,
  type ExplorerPackPeriod,
  type ExplorerSelection,
} from "@/utils/explorer-selection";
import { buildPackExplorerDataset } from "@/utils/explorer-pack-rows";
import { publishedPeriodOptions } from "@/utils/observed-periods";
import {
  buildExplorerDataset,
  type ExplorerDataset,
} from "@/utils/observed-rows";
import { type ReleaseStatus } from "@/utils/release-manifest";
import ExplorerSettings, {
  explorerPeriodGroups,
  type ExplorerPeriodGroup,
} from "./ExplorerSettings";
import ExplorerView, {
  EXPLORER_RESULTS_ID,
  EXPLORER_VIEW_QUERY_KEY,
  parseExplorerView,
  serializeExplorerView,
  type ExplorerViewKind,
} from "./ExplorerView";

/**
 * Query keys this workspace owns. Mirrors the selection the serializer emits;
 * used only to drop a stale key of our own (for example `search` after a reset)
 * without touching parameters owned by other surfaces.
 */
const EXPLORER_QUERY_KEYS: readonly (keyof ExplorerSelection)[] = [
  "property",
  "period",
  "metric",
  "sort",
  "direction",
  "minSales",
  "search",
  "area",
  "page",
];

/** Read the incoming selection once, before the first render commit. */
function readSelectionFromUrl(
  defaultPeriodId: ExplorerPackPeriod | null,
): ExplorerSelection {
  if (typeof window === "undefined") {
    // A server render shows the documented default; the client island
    // initialises from the real address bar.
    return defaultPeriodId === null
      ? EXPLORER_DEFAULTS
      : { ...EXPLORER_DEFAULTS, period: defaultPeriodId };
  }

  const parsed = parseExplorerSelection(window.location.search);
  if (defaultPeriodId === null) return parsed;
  // Only a bare URL adopts the new default: an explicit `?period=` is the
  // reader's choice, whatever the default is.
  const hasPeriod = new URLSearchParams(window.location.search).has("period");
  return hasPeriod ? parsed : { ...parsed, period: defaultPeriodId };
}

/**
 * The "updated default" notice is for readers who arrived on a bare URL, and
 * only when a default actually moved. An explicit window never earns it.
 */
function readDefaultMigration(
  defaultPeriodId: ExplorerPackPeriod | null,
  previous: { label: string; query: string } | null,
): { label: string; query: string } | null {
  if (defaultPeriodId === null || previous === null) return null;
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.search);
  return params.has("period") ? null : previous;
}

/**
 * The view lives beside the selection, not inside it: `explorer-selection.ts`
 * owns the filter state its parsers and tests pin, and the representation is a
 * presentation choice with the same "unknown value falls back to the default"
 * rule. A server render shows the default; the client reads the address bar.
 */
function readViewFromUrl(): ExplorerViewKind {
  if (typeof window === "undefined") return "list";
  return parseExplorerView(
    new URLSearchParams(window.location.search).get(EXPLORER_VIEW_QUERY_KEY),
  );
}

export interface ExplorerWorkspaceProps {
  mapMetricsUrl: string;
  overviewUrl: string;
  manifestUrl: string;
  /** Verified v2 windows; absent when no pack is published. */
  publishedWindows?: WindowsByType | null;
  observedCutoff?: { cutoffMonth: string; generation: string } | null;
  /** D03's bare-URL default while `PUBLIC_OBSERVED_RELEASE=v2`; else `null`. */
  observedDefault?: { periodId: string; label: string } | null;
  /** The window a bare URL used to open on, for the migration notice. */
  previousDefault?: { label: string; query: string } | null;
}

/** Manifest path of the area payload this screen plots. */
const MAP_METRICS_ASSET = "map_metrics.json.gz";
/** Manifest path of the national aggregate this screen compares against. */
const OVERVIEW_ASSET = "dashboard_overview.json.gz";

/**
 * Release identity and payloads are resolved by one verified load, so what is
 * rendered is the response that was hashed — never a second fetch of the same
 * URL (UI-1). The cache entries are generation-qualified per asset.
 */
function releaseScope(path: string): string {
  return `explore:${path}`;
}

/**
 * Release identity is resolved before any figure is shown, and the decoded
 * payloads come from exactly the bytes that verified.
 */
export default function ExplorerWorkspace({
  mapMetricsUrl,
  overviewUrl,
  manifestUrl,
  publishedWindows = null,
  observedCutoff = null,
  observedDefault = null,
  previousDefault = null,
}: ExplorerWorkspaceProps) {
  const release = useVerifiedRelease({
    manifestUrl,
    assetUrls: {
      [MAP_METRICS_ASSET]: mapMetricsUrl,
      [OVERVIEW_ASSET]: overviewUrl,
    },
    verifyOnly: [MAP_METRICS_ASSET, OVERVIEW_ASSET],
    scopeFor: releaseScope,
  });
  // `null` while the pack is still being verified; the v2 payloads are hashed
  // in this request, so nothing is rendered from an unverified response.
  const packLoad = useObservedPack();

  //
  // The two sources are independent (R09/F18). The legacy release check used to
  // gate this whole render, so a slow, unavailable or stalled
  // `dashboard-release.json`/`map_metrics` request withheld a published v2
  // window it had nothing to do with. The selection and its view now mount
  // immediately, and the *selected window* decides which verification it waits
  // for: a legacy era waits for its own authoritative pair, a published window
  // waits only for the verified pack. `check` is therefore nullable here, and
  // `null` means "not known yet", never "unavailable".
  return (
    <ExplorerData
      release={release}
      packLoad={packLoad}
      publishedWindows={publishedWindows}
      observedCutoff={observedCutoff}
      observedDefault={observedDefault}
      previousDefault={previousDefault}
    />
  );
}

function ExplorerData({
  release,
  packLoad,
  publishedWindows,
  observedCutoff,
  observedDefault,
  previousDefault,
}: {
  /** Legacy release identity and its payloads; `check` is `null` while unknown. */
  release: VerifiedReleaseLoad;
  packLoad: PackLoad | null;
  publishedWindows: WindowsByType | null;
  observedCutoff: { cutoffMonth: string; generation: string } | null;
  observedDefault: { periodId: string; label: string } | null;
  previousDefault: { label: string; query: string } | null;
}) {
  const releaseCheck = release.check;
  const defaultPeriodId =
    observedDefault !== null && isConcretePeriod(observedDefault.periodId)
      ? observedDefault.periodId
      : null;

  const [selection, setSelection] = useState<ExplorerSelection>(() =>
    readSelectionFromUrl(defaultPeriodId),
  );
  const [view, setView] = useState<ExplorerViewKind>(readViewFromUrl);
  const [defaultMigration] = useState(() =>
    readDefaultMigration(defaultPeriodId, previousDefault),
  );

  /**
   * The defaults this route actually uses. In v2 mode the bare URL opens on a
   * published window, so a legacy selection must stay in the address bar;
   * comparing against the legacy constant would drop it and a reload would
   * silently switch the reader's window.
   */
  const activeDefaults = useMemo<ExplorerSelection>(
    () =>
      defaultPeriodId === null
        ? EXPLORER_DEFAULTS
        : { ...EXPLORER_DEFAULTS, period: defaultPeriodId },
    [defaultPeriodId],
  );

  /**
   * The figures below are the payloads whose digests were checked in this load.
   * There is no second fetch of `map_metrics`/`dashboard_overview`: the verified
   * bytes are the rendered bytes (UI-1), and they are cached per generation.
   */
  const mapMetricsData = release.payloads[MAP_METRICS_ASSET]?.data ?? null;
  const overviewData = release.payloads[OVERVIEW_ASSET]?.data ?? null;

  const update = useCallback((patch: Partial<ExplorerSelection>) => {
    setSelection((current) => withSelection(current, patch));
  }, []);

  const reset = useCallback(() => {
    setSelection(
      defaultPeriodId === null
        ? { ...EXPLORER_DEFAULTS }
        : { ...EXPLORER_DEFAULTS, period: defaultPeriodId },
    );
  }, [defaultPeriodId]);

  //
  // `null` means "not verified yet" and is deliberately not folded into
  // `unverified`: a pending check proves nothing about compatibility, and the
  // legacy rendering below reports it as its own gate (R09/F18).
  const releaseStatus: ReleaseStatus | null = releaseCheck?.status ?? null;

  const period = selection.period;
  const legacyPeriod = isLegacyPeriod(period) ? period : null;

  // The legacy builder only runs for a legacy era, and only once the payload
  // whose digest was checked is in hand; a published period never falls back
  // to `map_metrics`. Both builders share `finaliseExplorerRows`, so ordering,
  // the sample threshold and the search behave identically.
  const legacyDataset = useMemo(
    () =>
      legacyPeriod === null || mapMetricsData === null
        ? null
        : buildExplorerDataset({
            mapMetrics: mapMetricsData,
            overviewStats: overviewData,
            selection: {
              property: selection.property,
              period: legacyPeriod,
              minSales: selection.minSales,
              search: selection.search,
              sort: selection.sort,
              direction: selection.direction,
            },
            // Only a verified pair may drive a comparison, and only when both
            // payloads came from those verified bytes.
            baselineCompatible:
              releaseStatus === "verified" &&
              mapMetricsData !== null &&
              overviewData !== null,
          }),
    [legacyPeriod, mapMetricsData, overviewData, selection, releaseStatus],
  );

  const packResult = useMemo(
    () =>
      legacyPeriod !== null || packLoad === null || packLoad.state !== "ready"
        ? null
        : buildPackExplorerDataset({
            pack: packLoad.pack,
            generation: packLoad.manifest.generation,
            periodId: period,
            property: selection.property,
            minSales: selection.minSales,
            search: selection.search,
            sort: selection.sort,
            direction: selection.direction,
          }),
    [legacyPeriod, packLoad, period, selection],
  );

  /**
   * What the selected window resolves to.
   *
   * `unavailable` is a first-class state: an unpublished id is reported with the
   * id and the published list, not replaced by another window's numbers.
   *
   * The legacy and v2 families resolve independently (R09/F18): a legacy era
   * waits only for the `map_metrics`/`dashboard_overview` pair whose digests it
   * must check, and a published window waits only for the verified pack. Neither
   * one can report the other's progress or failure as its own.
   */
  type WindowView =
    | { state: "ready"; dataset: ExplorerDataset }
    | { state: "pending"; title: string; message: string }
    | { state: "unavailable"; title: string; message: string }
    | { state: "error"; title: string; message: string };

  const legacyTitle = `${period} is not available in this build`;

  function legacyWindow(): WindowView {
    if (legacyDataset !== null) {
      return { state: "ready", dataset: legacyDataset };
    }
    // The era is a legacy id, so the pack is irrelevant here whatever it says.
    //
    // A hash/generation disagreement is its own state: it proves the pair is
    // mixed, which is a different fact from "not verified yet" and from "could
    // not be read". No payload survives a mismatch, so no area row is drawn
    // from it either — only the reason, in the wording this screen has always
    // used.
    if (releaseCheck !== null && releaseCheck.status === "mismatch") {
      return {
        state: "unavailable",
        title:
          "Assets do not share one publication generation; national comparison withheld",
        message: `The published release manifest does not match the bytes served for map_metrics or dashboard_overview, so ${period} is not shown from them and no national figure is computed from these area values. ${releaseCheck.mismatches[0] ?? ""}`.trim(),
      };
    }
    if (release.error !== null) {
      return {
        state: "error",
        title: "The observed transaction data could not be loaded",
        message: release.error,
      };
    }
    return {
      state: "pending",
      title: `Reading the published ${period} era from map_metrics`,
      message:
        "The historical eras read map_metrics and dashboard_overview, and both are verified before any figure is shown. The published windows below do not depend on them.",
    };
  }

  function packWindow(): WindowView {
    if (packLoad === null) {
      return {
        state: "pending",
        title: `Checking the published ${period} window`,
        message: `Verifying the published ${period} window against its manifest\u2026`,
      };
    }
    if (packLoad.state === "absent") {
      return {
        state: "unavailable",
        title: legacyTitle,
        message: `This build publishes no verified observed-period pack, so ${period} cannot be shown here. The historical windows below still resolve from map_metrics.`,
      };
    }
    if (packLoad.state === "invalid") {
      return {
        state: "unavailable",
        title: legacyTitle,
        message: `The published observed-period pack did not verify (${packLoad.errors.join("; ")}), so ${period} is not shown. The historical windows below still resolve from map_metrics.`,
      };
    }
    if (packResult !== null && !packResult.ok) {
      return {
        state: "unavailable",
        title: legacyTitle,
        message: packResult.reason,
      };
    }
    if (packResult !== null) {
      return { state: "ready", dataset: packResult.dataset };
    }
    return {
      state: "pending",
      title: `Checking the published ${period} window`,
      message: `Reading the published ${period} window\u2026`,
    };
  }

  const windowView: WindowView =
    legacyPeriod !== null ? legacyWindow() : packWindow();

  /**
   * Period choices: the pack's published descriptors first (when this build has
   * a verified pack), then the legacy eras as their own labelled group.
   */
  const periodGroups: readonly ExplorerPeriodGroup[] = useMemo(
    () =>
      explorerPeriodGroups(
        packLoad !== null && packLoad.state === "ready"
          ? publishedPeriodOptions(packLoad.pack)
          : [],
      ),
    [packLoad],
  );

  // Keep the address bar in step with the selection and the view. A deep link
  // is already reflected in state, so the first run only rewrites the URL when
  // the selection serialises differently (the serialiser omits default values,
  // so an explicit `?property=hdb&period=year_2025` link is canonicalised
  // rather than treated as new state). Parameters this workspace does not own
  // are left untouched.
  useEffect(() => {
    if (typeof window === "undefined") return;

    const next = serializeExplorerSelection(selection, activeDefaults);
    const url = new URL(window.location.href);
    let changed = false;

    for (const key of EXPLORER_QUERY_KEYS) {
      if (!next.has(key) && url.searchParams.has(key)) {
        url.searchParams.delete(key);
        changed = true;
      }
    }
    next.forEach((value, key) => {
      if (url.searchParams.get(key) !== value) {
        url.searchParams.set(key, value);
        changed = true;
      }
    });

    // `view` is not part of the selection, so it is written (or dropped when it
    // is the default) here rather than in the selection serialiser.
    const nextView = serializeExplorerView(view);
    const currentView = url.searchParams.get(EXPLORER_VIEW_QUERY_KEY);
    if (nextView === null) {
      if (currentView !== null) {
        url.searchParams.delete(EXPLORER_VIEW_QUERY_KEY);
        changed = true;
      }
    } else if (currentView !== nextView) {
      url.searchParams.set(EXPLORER_VIEW_QUERY_KEY, nextView);
      changed = true;
    }

    if (!changed) return;
    window.history.replaceState({}, "", url.toString());
  }, [selection, view, activeDefaults]);

  // Back/forward: the URL is the source of truth, so re-apply it.
  useEffect(() => {
    if (typeof window === "undefined") return;

    const handlePopState = () => {
      setSelection(parseExplorerSelection(window.location.search));
      setView(readViewFromUrl());
    };

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const reloadAll = release.reload;
  const retryAll = useCallback(() => {
    void reloadAll();
  }, [reloadAll]);

  const retryNational = useCallback(() => {
    void reloadAll();
  }, [reloadAll]);

  return (
    <div className="mt-8">
      {defaultMigration !== null && observedDefault !== null ? (
        <p
          className="mt-8 rounded-lg border border-border bg-muted px-4 py-3 text-sm text-foreground"
          data-observed-default-notice="true"
        >
          <span className="font-bold">Updated default.</span> This page now
          opens on {observedDefault.label}. The earlier default was{" "}
          {defaultMigration.label} &mdash;{" "}
          <a
            href={`${import.meta.env.BASE_URL.replace(/\/$/, "")}/explore?${defaultMigration.query}`}
            className="font-bold text-[hsl(var(--teal))] underline underline-offset-4 hover:no-underline"
          >
            open that view
          </a>
          .
        </p>
      ) : null}

      {publishedWindows && observedCutoff ? (
        <PublishedWindowsPanel
          windows={publishedWindows}
          series={selection.property}
          cutoffMonth={observedCutoff.cutoffMonth}
          generation={observedCutoff.generation}
          intro={
            legacyPeriod === null
              ? `National figures for the published windows. The area table below reads the same verified pack for the window you select, and the historical eras stay listed separately.`
              : `National figures for the published windows. The area table below compares planning areas on the legacy era selection, which is labelled separately.`
          }
        />
      ) : null}

      {/*
        The grid renders even when nothing verified: the period selector has
        to stay usable, and the release-status disclosure below explains why
        the table is empty rather than leaving a silent blank. A legacy era's
        own pending/error gate is the results column below (R09/F18), so it is
        never reported twice and never blocks another window's rows.
      */}
      <>
        {/* `grid-cols-1` is `repeat(1, minmax(0, 1fr))`: below `lg` the implicit
            `auto` column took its min-content width, so the settings fieldset's
            `min-w-[3.5rem]` labels widened the page and made it scroll
            sideways at 390px. */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[280px_minmax(0,1fr)] lg:items-start lg:gap-8">
          <ExplorerSettings
            selection={selection}
            periodGroups={periodGroups}
            summary={
              windowView.state === "ready"
                ? {
                    shown: windowView.dataset.filtered.length,
                    total: windowView.dataset.totalAreas,
                    thin: windowView.dataset.thinCount,
                  }
                : null
            }
            resultsId={
              windowView.state === "ready" ? EXPLORER_RESULTS_ID : null
            }
            onChange={update}
            onReset={reset}
          />
          {windowView.state === "ready" ? (
            <ExplorerView
              view={view}
              onViewChange={setView}
              dataset={windowView.dataset}
              selection={selection}
              // A verified legacy dataset implies a known status; for a pack
              // dataset the list renders its own national scope and never
              // reads this, so the pending value is never a claim about the
              // legacy pair.
              releaseStatus={releaseStatus ?? "unverified"}
              nationalLoading={release.loading && overviewData === null}
              nationalError={release.error}
              onRetryNational={retryNational}
              onChange={update}
              onReset={reset}
            />
          ) : (
            <div
              role={windowView.state === "pending" ? "status" : "alert"}
              className="rounded-lg border border-border bg-card p-6 text-sm"
            >
              <p className="font-bold text-foreground">{windowView.title}</p>
              {/* The message can carry a 64-character generation id or a data
                  path with no break opportunity; `wrap-token` breaks inside
                  the token without hiding any of it. */}
              <p className="wrap-token mt-2 text-muted-foreground">
                {windowView.message}
              </p>
              {windowView.state === "error" ? (
                <button
                  type="button"
                  onClick={retryAll}
                  className="mt-3 rounded border border-input px-3 py-2 font-bold text-foreground"
                >
                  Try again
                </button>
              ) : null}
            </div>
          )}
        </div>

        <footer className="mt-10 border-t border-border pt-4 text-xs text-muted-foreground">
          {windowView.state === "ready" &&
          windowView.dataset.kind === "pack" ? (
            <>
              <p>
                Area values: the verified{" "}
                <code className="font-mono">observed pack</code> &mdash;{" "}
                <code className="wrap-token font-mono">
                  {windowView.dataset.periodId}
                </code>{" "}
                ({windowView.dataset.label}), generation{" "}
                <code className="wrap-token font-mono">
                  {windowView.dataset.generation}
                </code>{" "}
                &mdash; one row per planning area, read from the payload this
                page verified.
              </p>
              <p className="mt-1">
                National value: the pack's own{" "}
                <code className="font-mono">SG</code> scope for the same window
                &mdash; read from the national aggregate, never computed from
                these area rows.
              </p>
              <p className="mt-1">
                The manifest, payload sizes and sha256 digests were checked
                before these numbers were read. The legacy{" "}
                <code className="font-mono">map_metrics</code> assets were not
                used for this view.
              </p>
            </>
          ) : null}
          {windowView.state === "ready" &&
          windowView.dataset.kind === "legacy" ? (
            <>
              <p>
                Area values:{" "}
                <code className="font-mono">
                  map_metrics.{windowView.dataset.section}
                </code>{" "}
                &mdash; one row per planning area in that joint period and
                property section.
              </p>
              {windowView.dataset.baselineCompatible &&
              windowView.dataset.national !== null ? (
                <p className="mt-1">
                  National value:{" "}
                  <code className="font-mono">
                    dashboard_overview.stats.{windowView.dataset.section}
                  </code>{" "}
                  &mdash; read from the national aggregate, never computed from
                  these area rows.
                </p>
              ) : null}
              {releaseStatus === "verified" ? (
                <p className="mt-1">
                  Publication generation verified for{" "}
                  <code className="font-mono">map_metrics</code> and{" "}
                  <code className="font-mono">dashboard_overview</code> (the two
                  assets this screen compares): the values above are read from
                  the very responses whose sizes and sha256 digests were
                  checked, not from a second download. The other dashboard files
                  were not checked by this screen.
                </p>
              ) : (
                <p className="mt-1">
                  Release generation could not be verified (status:{" "}
                  {releaseStatus}). National comparison stays withheld until one
                  publication generation is proven, and no area or national
                  figure above is drawn from unchecked bytes.
                </p>
              )}
            </>
          ) : null}
          <p className="mt-1">
            Observed sale records from the published snapshot, not asking
            prices, live listings or a valuation.
          </p>
        </footer>
      </>
    </div>
  );
}
