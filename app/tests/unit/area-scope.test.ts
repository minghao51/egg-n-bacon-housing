/**
 * Unit tests for the fieldnote section-scope controller (R09/F17).
 *
 * The reproduced defect: `AreaHistoryPanel` received the section property as a
 * build-time prop, so switching the fieldnote section to Condominium still
 * loaded and labelled an HDB-resale monthly grid. The two panels are separate
 * Astro islands, so the fix is an explicit publisher/subscriber controller —
 * `AreaSectionPanel` publishes the section on screen, the history panel follows.
 *
 * These tests pin the controller's rules: client-only, area-scoped, silent when
 * unchanged, delivering the last published value to late subscribers, and the
 * compile-checked property mapping.
 */

import { afterAll, describe, expect, test } from "bun:test";

import {
  HISTORY_PROPERTY_FOR_SECTION,
  clearAreaSectionScope,
  currentAreaSectionScope,
  publishAreaSectionScope,
  subscribeAreaSectionScope,
  type AreaSectionScope,
} from "@/utils/area-scope";
import { PROPERTY_TYPES } from "@/utils/observed-periods";

const TAMPINES: AreaSectionScope = {
  areaId: "TAMPINES",
  property: "hdb",
  era: "year_2025",
};

/**
 * Stand in for the browser. `isClient()` reads `typeof window` at call time, so
 * a test can decide whether it is looking at the server render or the hydrated
 * island.
 */
function enableClient(): void {
  (globalThis as { window?: unknown }).window = globalThis;
}

function disableClient(): void {
  delete (globalThis as { window?: unknown }).window;
}

afterAll(() => {
  disableClient();
  clearAreaSectionScope();
});

describe("area scope controller", () => {
  test("stays inert during a server render", () => {
    // A static build must keep its fixed build-time scope, and module state must
    // never leak between server renders.
    disableClient();
    clearAreaSectionScope();

    publishAreaSectionScope({ areaId: "PUNGGOL", property: "condo", era: "whole" });
    expect(currentAreaSectionScope("PUNGGOL")).toBeNull();

    let calls = 0;
    const unsubscribe = subscribeAreaSectionScope(() => {
      calls += 1;
    });
    publishAreaSectionScope({ areaId: "PUNGGOL", property: "condo", era: "whole" });
    expect(calls).toBe(0);
    unsubscribe();
  });

  test("delivers a publication to every subscriber", () => {
    enableClient();
    clearAreaSectionScope();

    const seen: string[] = [];
    const stopA = subscribeAreaSectionScope((scope) => {
      seen.push(`a:${scope.areaId}:${scope.property}:${scope.era}`);
    });
    const stopB = subscribeAreaSectionScope((scope) => {
      seen.push(`b:${scope.areaId}:${scope.property}:${scope.era}`);
    });

    publishAreaSectionScope(TAMPINES);

    expect(seen).toEqual([
      "a:TAMPINES:hdb:year_2025",
      "b:TAMPINES:hdb:year_2025",
    ]);
    expect(currentAreaSectionScope("TAMPINES")).toEqual(TAMPINES);

    stopA();
    stopB();
  });

  test("a reader's section change is published once per change", () => {
    enableClient();
    clearAreaSectionScope();

    const seen: string[] = [];
    subscribeAreaSectionScope((scope) => {
      seen.push(scope.property);
    });

    publishAreaSectionScope(TAMPINES);
    // Re-rendering the same section must not wake subscribers again.
    publishAreaSectionScope({ ...TAMPINES });
    publishAreaSectionScope({ ...TAMPINES, property: "condo", era: "whole" });

    expect(seen).toEqual(["hdb", "condo"]);
    expect(currentAreaSectionScope("TAMPINES")).toEqual({
      areaId: "TAMPINES",
      property: "condo",
      era: "whole",
    });
  });

  test("a late subscriber starts from the section on screen", () => {
    enableClient();
    clearAreaSectionScope();

    // The section panel (client:load) publishes before the history island
    // (client:idle) subscribes.
    publishAreaSectionScope({ areaId: "PUNGGOL", property: "condo", era: "recent" });

    expect(currentAreaSectionScope("PUNGGOL")).toEqual({
      areaId: "PUNGGOL",
      property: "condo",
      era: "recent",
    });
    // And it keeps following later changes.
    let latest = "";
    subscribeAreaSectionScope((scope) => {
      latest = `${scope.property}:${scope.era}`;
    });
    publishAreaSectionScope({ areaId: "PUNGGOL", property: "hdb", era: "whole" });
    expect(latest).toBe("hdb:whole");
  });

  test("one page never inherits another area's scope", () => {
    enableClient();
    clearAreaSectionScope();

    publishAreaSectionScope({ areaId: "PUNGGOL", property: "condo", era: "whole" });

    // The history panel asks for its own area; a different page's publication
    // is not its scope, even when it hydrates late.
    expect(currentAreaSectionScope("TAMPINES")).toBeNull();
    expect(currentAreaSectionScope("PUNGGOL")).not.toBeNull();
  });

  test("unsubscribing stops delivery", () => {
    enableClient();
    clearAreaSectionScope();

    let calls = 0;
    const unsubscribe = subscribeAreaSectionScope(() => {
      calls += 1;
    });
    publishAreaSectionScope(TAMPINES);
    expect(calls).toBe(1);

    unsubscribe();
    publishAreaSectionScope({ ...TAMPINES, property: "condo" });
    expect(calls).toBe(1);
  });

  test("clearing drops the scope and its subscribers", () => {
    enableClient();
    let calls = 0;
    subscribeAreaSectionScope(() => {
      calls += 1;
    });
    publishAreaSectionScope(TAMPINES);

    clearAreaSectionScope();
    expect(currentAreaSectionScope("TAMPINES")).toBeNull();
    publishAreaSectionScope(TAMPINES);
    expect(calls).toBe(1);
  });
});

describe("section → history property mapping", () => {
  test("covers the fieldnote section vocabulary exactly", () => {
    const mapped = Object.keys(HISTORY_PROPERTY_FOR_SECTION).sort();
    expect(mapped).toEqual(["all", "condo", "ec", "hdb"]);
    // The history payloads use the same four ids, so a section property never
    // needs a second mapping layer.
    expect(mapped).toEqual([...PROPERTY_TYPES].sort());
  });

  test("maps every section property to itself", () => {
    for (const [section, history] of Object.entries(
      HISTORY_PROPERTY_FOR_SECTION,
    )) {
      expect(section).toBe(history);
    }
  });
});
