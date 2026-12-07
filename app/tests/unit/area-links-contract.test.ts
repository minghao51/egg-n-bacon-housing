/**
 * Unit tests for the fieldnote URL-state contract (R09/F16–F18).
 *
 * The reproduced defect: `/explore` row links carried only `property` and
 * `period`, so returning from a fieldnote reset the metric, sort, direction,
 * search, sample threshold and view to the defaults. These tests pin both
 * directions of the contract — what may be written, and what may be accepted
 * back — including the values that must never be carried at all.
 */

import { describe, expect, test } from "bun:test";

import {
  AREA_RETURN_MAX_TEXT_LENGTH,
  AREA_RETURN_PARAMETERS,
  areaHref,
  explorerReturnHref,
  isExplorerPeriodValue,
} from "@/utils/area-links";
import {
  EXPLORER_DEFAULTS,
  parseExplorerSelection,
  serializeExplorerSelection,
  type ExplorerSelection,
} from "@/utils/explorer-selection";
import { EXPLORER_VIEW_QUERY_KEY } from "@/utils/explorer-view";

const SELECTION_KEYS = [
  "property",
  "period",
  "metric",
  "sort",
  "direction",
  "minSales",
  "search",
  "area",
  "page",
] as const;

/** Query parameters of an href, without the leading `?`. */
function queryOf(href: string): URLSearchParams {
  const index = href.indexOf("?");
  return new URLSearchParams(index < 0 ? "" : href.slice(index + 1));
}

describe("areaHref outbound contract", () => {
  test("carries the whole validated selection plus the view", () => {
    const href = areaHref(
      "tampines",
      {
        property: "condo",
        period: "whole",
        metric: "volume",
        sort: "volume",
        direction: "desc",
        minSales: null,
        search: "bedok",
        page: 2,
      },
      "table",
    );

    expect(href).toBe(
      "/areas/tampines?from=explore&property=condo&period=whole&metric=volume&sort=volume&direction=desc&minSales=all&search=bedok&page=2&view=table",
    );
  });

  test("keeps the short link for a default selection", () => {
    // `property` and `period` anchor the fieldnote's section, so they are
    // always written; everything else is omitted exactly like the explorer's
    // own address bar.
    expect(areaHref("tampines")).toBe("/areas/tampines?from=explore");
    expect(
      areaHref("tampines", { ...EXPLORER_DEFAULTS }, "list"),
    ).toBe("/areas/tampines?from=explore&property=hdb&period=year_2025");
  });

  test("pins a concrete published period", () => {
    const href = areaHref("ang-mo-kio", {
      property: "hdb",
      period: "ttm_2026_10",
    });
    expect(href).toBe(
      "/areas/ang-mo-kio?from=explore&property=hdb&period=ttm_2026_10",
    );
  });

  test("never writes a value outside the published vocabularies", () => {
    const href = areaHref("tampines", {
      property: "https://example.com/",
      period: "<script>",
      metric: "yield",
      sort: "yield",
      direction: "sideways",
      minSales: 1e12,
      search: "x".repeat(AREA_RETURN_MAX_TEXT_LENGTH + 1),
      area: "<img src=x>",
      page: 0,
    });
    expect(href).toBe("/areas/tampines?from=explore");
    expect(areaHref("tampines", undefined, "bogus")).toBe(
      "/areas/tampines?from=explore",
    );
  });

  test("round-trips through the explorer's own parser", () => {
    const cases: Array<ExplorerSelection> = [
      { ...EXPLORER_DEFAULTS },
      {
        ...EXPLORER_DEFAULTS,
        property: "condo",
        period: "whole",
        metric: "median_psf",
        sort: "median_psf",
        direction: "desc",
        minSales: null,
        search: "bedok",
        page: 3,
      },
      {
        ...EXPLORER_DEFAULTS,
        property: "ec",
        period: "ttm_2026_10",
        metric: "volume",
        sort: "volume",
        minSales: 0,
        area: "PUNGGOL",
      },
    ];

    for (const selection of cases) {
      const href = areaHref("tampines", selection, "map");
      const parsed = parseExplorerSelection(queryOf(href).toString());

      // The explorer's parser is the acceptance test: what it resolves after a
      // round trip is what the reader gets back.
      expect(parsed.property).toBe(selection.property);
      expect(parsed.period).toBe(selection.period);
      expect(parsed.metric).toBe(selection.metric);
      expect(parsed.sort).toBe(selection.sort);
      expect(parsed.direction).toBe(selection.direction);
      expect(parsed.minSales).toBe(selection.minSales);
      expect(parsed.search).toBe(selection.search);
      expect(parsed.area).toBe(selection.area);
      expect(parsed.page).toBe(selection.page);
      expect(queryOf(href).get(EXPLORER_VIEW_QUERY_KEY)).toBe("map");
    }
  });

  test("omits the default view but keeps the non-default ones", () => {
    expect(queryOf(areaHref("tampines", undefined, "list")).has("view")).toBe(
      false,
    );
    expect(queryOf(areaHref("tampines", undefined, "table")).get("view")).toBe(
      "table",
    );
  });
});

describe("explorerReturnHref inbound contract", () => {
  test("returns the plain route without the round-trip marker", () => {
    expect(explorerReturnHref("/explore", "")).toBe("/explore");
    expect(explorerReturnHref("/explore", "?property=hdb")).toBe("/explore");
    expect(explorerReturnHref("/explore", "?from=elsewhere")).toBe("/explore");
  });

  test("keeps every allow-listed key, in contract order", () => {
    const href = explorerReturnHref(
      "/explore",
      "?from=explore&property=condo&period=whole&metric=volume&sort=volume&direction=desc&minSales=all&search=bedok&area=bedok&page=2&view=table",
    );
    expect(href).toBe(
      "/explore?from=explore&property=condo&period=whole&metric=volume&sort=volume&direction=desc&minSales=all&search=bedok&area=BEDOK&page=2&view=table",
    );
    // The order is the contract list, so a reader's link is stable.
    expect([...queryOf(href).keys()]).toEqual([...AREA_RETURN_PARAMETERS]);
  });

  test("rejects a return target that is not a same-origin path", () => {
    // An absolute URL, a protocol-relative host and an embedded query are all
    // reduced to the plain route: the return link can never become a redirect.
    for (const target of [
      "https://evil.example/explore",
      "//evil.example/explore",
      "javascript:alert(1)",
      "explore",
      "",
    ]) {
      expect(explorerReturnHref(target, "?from=explore&property=hdb")).toBe(
        "/explore?from=explore&property=hdb",
      );
    }
    expect(
      explorerReturnHref("/explore?next=https://evil.example", "?from=explore"),
    ).toBe("/explore?from=explore");
  });

  test("rejects backslash-based external targets", () => {
    // Review finding (critical): browsers treat `\` as `/` in authority
    // parsing, so `/<backslash>evil.example/explore` is a protocol-relative
    // URL that resolves to `https://evil.example/explore` while still starting
    // with a single `/`. The old guard only rejected a literal `//` prefix.
    const backslashTargets = [
      "/\\evil.example/explore",
      "/\\/evil.example/explore",
      "/\\\\evil.example/explore",
      "/\\evil.example",
      // Tabs and newlines are stripped by URL parsing, which turns these into
      // `//evil.example/explore` as well.
      "/\t/evil.example/explore",
      "/\n/evil.example/explore",
    ];

    for (const target of backslashTargets) {
      // Prove the bypass is real for this spelling before asserting the guard.
      expect(new URL(target, "http://same-origin.invalid").origin).toBe(
        "http://evil.example",
      );
      expect(explorerReturnHref(target, "?from=explore&property=hdb")).toBe(
        "/explore?from=explore&property=hdb",
      );
    }

    // A percent-encoded backslash is an ordinary path segment, not an
    // authority separator, so a valid internal path stays intact.
    expect(
      explorerReturnHref(
        "/%5Cevil.example/explore",
        "?from=explore&property=hdb",
      ),
    ).toBe("/%5Cevil.example/explore?from=explore&property=hdb");
  });

  test("keeps every valid internal path", () => {
    for (const target of [
      "/explore",
      "/egg-n-bacon-housing/explore",
      "/a/nested/explore",
    ]) {
      expect(explorerReturnHref(target, "?from=explore&property=hdb")).toBe(
        `${target}?from=explore&property=hdb`,
      );
    }
  });

  test("keeps a deployment base prefix", () => {
    expect(
      explorerReturnHref(
        "/egg-n-bacon-housing/explore",
        "?from=explore&property=condo&period=year_2025",
      ),
    ).toBe(
      "/egg-n-bacon-housing/explore?from=explore&property=condo&period=year_2025",
    );
  });

  test("drops duplicate and conflicting keys", () => {
    // Conflicting values are not a selection: dropping the key beats picking a
    // winner the reader never chose.
    expect(
      explorerReturnHref(
        "/explore",
        "?from=explore&property=hdb&property=condo&metric=volume",
      ),
    ).toBe("/explore?from=explore&metric=volume");

    // A marker repeated with different values is not "came from the explorer".
    expect(
      explorerReturnHref("/explore", "?from=explore&from=elsewhere&property=hdb"),
    ).toBe("/explore");

    // Identical duplicates are canonicalised to one value.
    expect(
      explorerReturnHref(
        "/explore",
        "?from=explore&property=hdb&property=hdb",
      ),
    ).toBe("/explore?from=explore&property=hdb");
  });

  test("drops unsupported values", () => {
    expect(
      explorerReturnHref(
        "/explore",
        "?from=explore&property=landed&period=%3Cscript%3E&metric=yield&sort=yield&direction=sideways&minSales=lots&page=x&view=bogus",
      ),
    ).toBe("/explore?from=explore");
  });

  test("bounds free text and rejects control characters", () => {
    const long = "x".repeat(AREA_RETURN_MAX_TEXT_LENGTH + 1);
    expect(
      explorerReturnHref("/explore", `?from=explore&search=${long}`),
    ).toBe("/explore?from=explore");

    const atLimit = "x".repeat(AREA_RETURN_MAX_TEXT_LENGTH);
    expect(
      explorerReturnHref("/explore", `?from=explore&search=${atLimit}`),
    ).toBe(`/explore?from=explore&search=${atLimit}`);

    expect(
      explorerReturnHref("/explore", "?from=explore&search=a%0Ab"),
    ).toBe("/explore?from=explore");
    expect(
      explorerReturnHref("/explore", "?from=explore&area=%3Cscript%3E"),
    ).toBe("/explore?from=explore");
  });

  test("never carries financing or income inputs", () => {
    const privateKeys = [
      "income",
      "salary",
      "loan",
      "loanAmount",
      "deposit",
      "downpayment",
      "cash",
      "rate",
      "tenure",
    ];
    for (const key of privateKeys) {
      expect([...AREA_RETURN_PARAMETERS]).not.toContain(key);
    }

    const href = explorerReturnHref(
      "/explore",
      "?from=explore&property=hdb&income=137777&loan=765432&deposit=50000&rate=2.6",
    );
    expect(href).toBe("/explore?from=explore&property=hdb");
    for (const key of privateKeys) {
      expect(href).not.toContain(key);
    }
    for (const value of ["137777", "765432", "50000"]) {
      expect(href).not.toContain(value);
    }
  });

  test("ignores unknown fields on the outbound object", () => {
    const href = areaHref("tampines", {
      property: "hdb",
      income: 137777,
      loanAmount: 765432,
    } as never);
    expect(href).toBe("/areas/tampines?from=explore&property=hdb");
    expect(href).not.toContain("137777");
  });
});

describe("explorer period vocabulary", () => {
  test("accepts legacy eras and concrete ids only", () => {
    expect(isExplorerPeriodValue("whole")).toBe(true);
    expect(isExplorerPeriodValue("ttm_2026_10")).toBe(true);
    expect(isExplorerPeriodValue("ttm")).toBe(false);
    expect(isExplorerPeriodValue("since_forever")).toBe(false);
  });

  test("the emit path and the serializer agree on what is redundant", () => {
    const explicit = serializeExplorerSelection(
      { ...EXPLORER_DEFAULTS, metric: "volume" },
      EXPLORER_DEFAULTS,
    );
    expect([...explicit.keys()]).toEqual(["metric"]);
  });
});

/** The two directions must agree: everything written can be read back. */
describe("contract self-consistency", () => {
  test("every outbound key is an accepted inbound key", () => {
    const href = areaHref(
      "tampines",
      {
        property: "condo",
        period: "whole",
        metric: "volume",
        sort: "volume",
        direction: "desc",
        minSales: null,
        search: "bedok",
        area: "BEDOK",
        page: 2,
      },
      "table",
    );
    const outbound = [...queryOf(href).keys()].filter(
      (key) => key !== "from" && key !== "page" && key !== "area",
    );
    for (const key of outbound) {
      expect([...AREA_RETURN_PARAMETERS]).toContain(key);
    }

    // And the inbound direction returns exactly what was written.
    const returned = queryOf(explorerReturnHref("/explore", `?${queryOf(href).toString()}`));
    for (const key of outbound) {
      expect(returned.get(key)).toBe(queryOf(href).get(key));
    }
    expect(outbound.length).toBe(8);
    expect(SELECTION_KEYS.length).toBe(9);
  });
});
