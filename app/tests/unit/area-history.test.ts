/**
 * Tests for the fieldnote monthly-history view model (RF10 slice 2b).
 *
 * The rules under test are the ones that keep a monthly table honest: the grid
 * decides which months exist (never a bounds inference), a verified zero is a
 * `no-sales` reading labelled in words, an absent area is an empty view rather
 * than a column of zeros, and the payload size is bounded by the month limit.
 */

import { describe, expect, it } from "bun:test";

import {
  HISTORY_MONTH_LIMIT,
  applyHistoryFailure,
  applyHistorySuccess,
  beginHistoryLoad,
  buildAreaHistoryView,
  historyDisplay,
  historyIdentity,
  historyStateIdentity,
  monthStatusLabel,
  resetHistoryForIdentity,
  visibleHistoryView,
  type HistoryPanelState,
  type HistoryRequest,
  type VerifiedHistory,
} from "@/utils/area-history";
import {
  parseMonthlyHistory,
  type MonthlyHistory,
} from "@/utils/observed-monthly";
import monthlyFixture from "../fixtures/v2-pack/area-monthly-hdb.json";

function fixtureHistory(): MonthlyHistory {
  const parsed = parseMonthlyHistory(monthlyFixture, { propertyType: "hdb" });
  if (!parsed.ok) {
    throw new Error(`fixture failed to parse: ${parsed.errors.join("; ")}`);
  }
  return parsed.history;
}

/** A hand-built history: one area, one grid month with a verified zero. */
function syntheticHistory(): MonthlyHistory {
  const months = ["2026-08", "2026-09", "2026-10"];
  return {
    schemaVersion: "2.1.0",
    methodVersion: "observed-aggregates-2",
    cutoffMonth: "2026-10",
    propertyType: "hdb",
    disposition: "publish",
    nationalId: "SG",
    unassignedIds: [],
    months,
    coverage: {
      firstMonth: "2026-08",
      lastMonth: "2026-10",
      monthCount: months.length,
      rule: "Covered months only.",
    },
    series: [],
    seriesById: new Map([
      [
        "SG",
        {
          geographyId: "SG",
          noSalesMonths: 1,
          cells: [
            [10, 500000, 10, 600, 10],
            [0, null, 0, null, 0],
            [4, 510000, 4, 610, 4],
          ],
        },
      ],
      [
        "EMPTY",
        {
          geographyId: "EMPTY",
          noSalesMonths: 3,
          cells: [
            [0, null, 0, null, 0],
            [0, null, 0, null, 0],
            [0, null, 0, null, 0],
          ],
        },
      ],
    ]),
  };
}

describe("monthly history view", () => {
  it("renders the newest grid months in ascending order", () => {
    const history = fixtureHistory();
    const view = buildAreaHistoryView(history, "PUNGGOL");

    expect(view.rows.length).toBe(
      Math.min(HISTORY_MONTH_LIMIT, history.months.length),
    );
    expect(view.months).toEqual(history.months.slice(-view.rows.length));
    // Ascending, oldest first: no reversed table by accident.
    expect(view.months).toEqual([...view.months].sort());
    expect(view.rows[0]?.month).toBe(view.months[0] as string);
    expect(view.rows.at(-1)?.month).toBe(history.months.at(-1) as string);
  });

  it("honours a smaller month limit", () => {
    const view = buildAreaHistoryView(fixtureHistory(), "PUNGGOL", 3);
    expect(view.rows).toHaveLength(3);
    expect(view.rows.at(-1)?.month).toBe("2026-10");
  });

  it("carries the payload's own coverage statement and cutoff", () => {
    const history = fixtureHistory();
    const view = buildAreaHistoryView(history, "PUNGGOL");
    expect(view.coverageRule).toBe(history.coverage.rule);
    expect(view.cutoffMonth).toBe(history.cutoffMonth);
  });

  it("returns an empty view for an area the release does not carry", () => {
    const view = buildAreaHistoryView(fixtureHistory(), "NOT AN AREA");
    expect(view.rows).toEqual([]);
    expect(view.months).toEqual([]);
    expect(view.hasObservations).toBe(false);
  });

  it("counts verified zero months without turning them into a value", () => {
    const view = buildAreaHistoryView(syntheticHistory(), "SG");
    const zeroMonth = view.rows.find((row) => row.month === "2026-09")!;

    expect(zeroMonth.status).toBe("no-sales");
    expect(zeroMonth.transactionCount).toBe(0);
    // The reader-facing label is a sentence, never "0".
    expect(monthStatusLabel(zeroMonth)).toBe("No observed sales");
    expect(view.noSalesMonths).toBe(1);
    expect(view.hasObservations).toBe(true);
  });

  it("distinguishes an all-zero area from a missing one", () => {
    const view = buildAreaHistoryView(syntheticHistory(), "EMPTY");
    expect(view.rows).toHaveLength(3);
    expect(view.hasObservations).toBe(false);
    expect(view.noSalesMonths).toBe(3);
    // Every row is a verified zero, not a missing-source placeholder.
    for (const row of view.rows) {
      expect(row.status).toBe("no-sales");
    }
  });

  it("labels missing source differently from a zero", () => {
    expect(
      monthStatusLabel({
        month: "2020-01",
        status: "missing-source",
        transactionCount: null,
        medianPrice: null,
        priceObservations: 0,
        medianPsf: null,
        psfObservations: 0,
      }),
    ).toBe("Not covered by this release");
    expect(
      monthStatusLabel({
        month: "2026-10",
        status: "available",
        transactionCount: 12,
        medianPrice: 500000,
        priceObservations: 12,
        medianPsf: 600,
        psfObservations: 12,
      }),
    ).toBe("");
  });
});

/**
 * R05/F07 panel state: a failed re-verification must keep the last verified
 * rows and their release identity, and a view committed for one request must
 * never be shown (or replaced) under another.
 */
describe("last-verified panel state", () => {
  const requestA: HistoryRequest = {
    base: "",
    property: "hdb",
    areaId: "PUNGGOL",
  };
  const requestB: HistoryRequest = {
    base: "",
    property: "hdb",
    areaId: "TAMPINES",
  };
  const identityA = historyIdentity(requestA);
  const identityB = historyIdentity(requestB);

  function ready(identity = identityA): VerifiedHistory {
    return {
      identity,
      view: buildAreaHistoryView(syntheticHistory(), "SG"),
      generation: "a".repeat(64),
      cutoffMonth: "2026-10",
    };
  }

  it("identifies a request by base, property type and area", () => {
    expect(historyIdentity(requestA)).toBe(historyIdentity({ ...requestA }));
    expect(historyIdentity(requestA)).not.toBe(historyIdentity(requestB));
    expect(
      historyIdentity({ ...requestA, property: "ec" }),
    ).not.toBe(historyIdentity(requestA));
    expect(
      historyIdentity({ ...requestA, base: "/egg-n-bacon-housing" }),
    ).not.toBe(historyIdentity(requestA));
  });

  it("shows a blocking state only when nothing is verified yet", () => {
    expect(beginHistoryLoad({ kind: "idle" }, identityA)).toEqual({
      kind: "loading",
      identity: identityA,
    });
    expect(applyHistoryFailure({ kind: "idle" }, "boom", identityA)).toEqual({
      kind: "error",
      identity: identityA,
      message: "boom",
    });
    // Retrying after an initial failure blocks again: there is no table to keep.
    expect(
      beginHistoryLoad({ kind: "error", identity: identityA, message: "boom" }, identityA),
    ).toEqual({ kind: "loading", identity: identityA });
  });

  it("renders idle, not another request's progress, after a scope change", () => {
    // The reviewed defect: a loading state carried no identity, so a late
    // initial response dropped after a prop change left the panel showing
    // "verifying" for a request it no longer represented — with no load control.
    const loadingA: HistoryPanelState = { kind: "loading", identity: identityA };
    expect(historyDisplay(loadingA, identityA)).toEqual({ kind: "loading" });
    expect(historyDisplay(loadingA, identityB)).toEqual({ kind: "idle" });

    // A stale initial error is equally not B's to show.
    const errorA: HistoryPanelState = {
      kind: "error",
      identity: identityA,
      message: "503 from the manifest",
    };
    expect(historyDisplay(errorA, identityA)).toEqual({
      kind: "error",
      message: "503 from the manifest",
    });
    expect(historyDisplay(errorA, identityB)).toEqual({ kind: "idle" });

    // The display for another identity then accepts its own attempt normally.
    expect(beginHistoryLoad(loadingA, identityB)).toEqual({
      kind: "loading",
      identity: identityB,
    });
    expect(historyStateIdentity(loadingA)).toBe(identityA);
    expect(historyStateIdentity({ kind: "idle" })).toBeNull();
  });

  it("resets a previous request's state when the identity changes", () => {
    const loadingA: HistoryPanelState = { kind: "loading", identity: identityA };
    expect(resetHistoryForIdentity(loadingA, identityA)).toBe(loadingA);
    expect(resetHistoryForIdentity(loadingA, identityB)).toEqual({
      kind: "idle",
    });
    // Verified rows are dropped too: they belong to the other request.
    const readyA = applyHistorySuccess(ready(identityA));
    expect(resetHistoryForIdentity(readyA, identityB)).toEqual({ kind: "idle" });
    // Idle has no identity, so it survives any identity.
    const idle: HistoryPanelState = { kind: "idle" };
    expect(resetHistoryForIdentity(idle, identityB)).toBe(idle);
  });

  it("retains the verified rows and identity when a refresh fails", () => {
    const loaded = applyHistorySuccess(ready());
    const refreshing = beginHistoryLoad(loaded, identityA);
    expect(refreshing.kind).toBe("ready");
    if (refreshing.kind !== "ready") return;
    expect(refreshing.refreshing).toBe(true);
    expect(refreshing.verified.view).toBe(loaded.kind === "ready" ? loaded.verified.view : null);

    const failed = applyHistoryFailure(refreshing, "503 from the manifest", identityA);
    expect(failed.kind).toBe("ready");
    if (failed.kind !== "ready") return;
    // Same rows, same identity, warning beside them.
    expect(failed.verified).toEqual(ready());
    expect(failed.refreshing).toBe(false);
    expect(failed.refreshError).toBe("503 from the manifest");
  });

  it("clears the warning on the next success and replaces rows wholesale", () => {
    const failed = applyHistoryFailure(
      applyHistorySuccess(ready()),
      "payload hash mismatch",
      identityA,
    );
    expect(failed.kind).toBe("ready");
    if (failed.kind !== "ready") return;
    expect(failed.refreshError).toBe("payload hash mismatch");

    // A later success is a new release: different generation, its own rows, and
    // no leftover warning from the failed attempt.
    const recovered = applyHistorySuccess({
      identity: identityA,
      view: buildAreaHistoryView(syntheticHistory(), "EMPTY"),
      generation: "b".repeat(64),
      cutoffMonth: "2026-10",
    });
    expect(recovered.kind).toBe("ready");
    if (recovered.kind !== "ready") return;
    expect(recovered.refreshError).toBeNull();
    expect(recovered.refreshing).toBe(false);
    expect(recovered.verified.generation).toBe("b".repeat(64));
    expect(recovered.verified.view.rows).not.toEqual(
      (failed.kind === "ready" && failed.verified.view.rows) || [],
    );
  });

  it("never relabels a view committed for another request", () => {
    const loadedB = applyHistorySuccess(ready(identityB));
    // The panel now represents request A; B's rows must not be shown or edited.
    expect(visibleHistoryView(loadedB, identityA)).toBeNull();
    expect(visibleHistoryView(loadedB, identityB)).not.toBeNull();

    const staleFailure = applyHistoryFailure(loadedB, "late failure", identityA);
    expect(staleFailure).toBe(loadedB);
    expect(visibleHistoryView(staleFailure, identityB)).not.toBeNull();
    expect(
      visibleHistoryView({ kind: "error", identity: identityA, message: "x" }, identityA),
    ).toBeNull();
    expect(
      visibleHistoryView({ kind: "error", identity: identityB, message: "x" }, identityA),
    ).toBeNull();
  });
});
