/**
 * Unit tests for the shared `/explore` view vocabulary (R09/F16).
 *
 * The view vocabulary moved out of `ExplorerView.tsx` into a pure module so the
 * fieldnote link contract can validate `?view=` without importing React. These
 * tests pin the fallback rule and the serialiser that both sides now share.
 */

import { describe, expect, test } from "bun:test";

import {
  EXPLORER_VIEW_DEFAULT,
  EXPLORER_VIEW_QUERY_KEY,
  EXPLORER_VIEW_TABS,
  isExplorerView,
  parseExplorerView,
  serializeExplorerView,
} from "@/utils/explorer-view";

describe("explorer view vocabulary", () => {
  test("lists exactly the three representations", () => {
    expect(EXPLORER_VIEW_TABS.map((tab) => tab.value)).toEqual([
      "list",
      "map",
      "table",
    ]);
    expect(EXPLORER_VIEW_DEFAULT).toBe("list");
    expect(EXPLORER_VIEW_QUERY_KEY).toBe("view");
  });

  test("parses an exact value, including the default", () => {
    expect(parseExplorerView("map")).toBe("map");
    expect(parseExplorerView("table")).toBe("table");
    expect(parseExplorerView("list")).toBe("list");
  });

  test("falls back to the documented default, never another view", () => {
    for (const value of [
      null,
      "",
      "MAP",
      "Table",
      "chart",
      "map/../table",
      "<script>",
    ]) {
      expect(parseExplorerView(value)).toBe(EXPLORER_VIEW_DEFAULT);
    }
  });

  test("the default view is omitted from the URL", () => {
    expect(serializeExplorerView("list")).toBeNull();
    expect(serializeExplorerView("map")).toBe("map");
    expect(serializeExplorerView("table")).toBe("table");
  });

  test("a serialised value always parses back to itself", () => {
    for (const tab of EXPLORER_VIEW_TABS) {
      const written = serializeExplorerView(tab.value) ?? "list";
      expect(parseExplorerView(written)).toBe(tab.value);
      expect(isExplorerView(written)).toBe(true);
    }
  });

  test("isExplorerView rejects anything outside the vocabulary", () => {
    expect(isExplorerView("map")).toBe(true);
    expect(isExplorerView("chart")).toBe(false);
    expect(isExplorerView("")).toBe(false);
  });
});
