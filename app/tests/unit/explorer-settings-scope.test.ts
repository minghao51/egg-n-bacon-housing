/**
 * Unit tests for the R06 mobile settings summary
 * (src/components/explorer/ExplorerSettings.tsx).
 *
 * The summary line is what a reader keeps when the period list and sample rule
 * are folded away, so it must name the *published label* of the selected
 * window — never the raw id — and must state the sample rule in the same words
 * the radio uses. Only a selection the option list does not contain at all (a
 * stale deep link) falls back to the id, because blank would be worse.
 */

import { describe, expect, test } from "bun:test";

import {
  explorerPeriodGroups,
  sampleRuleLabel,
  scopeSummaryText,
  selectedPeriodLabel,
} from "../../src/components/explorer/ExplorerSettings";
import {
  EXPLORER_DEFAULTS,
  THIN_SAMPLE_THRESHOLD,
  withSelection,
  type ExplorerSelection,
} from "../../src/utils/explorer-selection";

const published = [
  { value: "ttm_2026_10", label: "12 months to 2026-10" },
  { value: "ytd_2026_10", label: "2026 January to 2026-10 (partial year)" },
] as const;

const groups = explorerPeriodGroups([...published]);

function selection(patch: Partial<ExplorerSelection>): ExplorerSelection {
  return withSelection(EXPLORER_DEFAULTS, patch);
}

describe("explorer scope summary", () => {
  test("names the published label, not the window id", () => {
    const chosen = selection({ property: "hdb", period: "ttm_2026_10" });
    expect(selectedPeriodLabel(chosen, groups)).toBe("12 months to 2026-10");
    expect(scopeSummaryText(chosen, groups)).toBe(
      "HDB · 12 months to 2026-10 · at least 150 sales",
    );
  });

  test("keeps the threshold and the thin-sample rule distinct", () => {
    const thin = selection({ minSales: null });
    expect(sampleRuleLabel(thin)).toBe("thin samples shown");
    expect(scopeSummaryText(thin, groups)).toContain("thin samples shown");

    const atThreshold = selection({ minSales: THIN_SAMPLE_THRESHOLD });
    expect(sampleRuleLabel(atThreshold)).toBe(
      `at least ${THIN_SAMPLE_THRESHOLD} sales`,
    );
  });

  test("names the property in words, including the combined scope", () => {
    expect(
      scopeSummaryText(selection({ property: "all", period: "year_2025" }), groups),
    ).toBe("all property types · 2025 complete year · at least 150 sales");
  });

  test("an option the list does not contain still reports its id", () => {
    // A deep link can name a window this build does not publish; the label is
    // then the id rather than an empty string.
    const stale = selection({ period: "ttm_2026_07" });
    expect(selectedPeriodLabel(stale, groups)).toBe("ttm_2026_07");
  });

  test("published windows and historical eras stay separately labelled", () => {
    expect(groups.map((group) => group.legend)).toEqual([
      "Published windows",
      "Historical windows",
    ]);
    // Without a published pack the single group is called "Period".
    expect(explorerPeriodGroups([]).map((group) => group.legend)).toEqual([
      "Period",
    ]);
  });
});
