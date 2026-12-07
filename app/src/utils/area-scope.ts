/**
 * The fieldnote section scope: one property type shared by the page's two
 * islands (R09/F17).
 *
 * `/areas/<slug>` is a static page with two independent React roots —
 * `AreaSectionPanel` (the selected joint section) and `AreaHistoryPanel` (the
 * on-demand monthly grid). Astro mounts each island separately, so a React
 * context cannot span them, and the build-time `property` prop the history
 * panel receives is only the *default* section. Before this module the panel
 * stayed on that build-time property, so a reader who switched the section to
 * Condominium still got an HDB-resale monthly grid under a condo heading.
 *
 * The section panel owns the selection; this module is the explicit, typed
 * controller that publishes it and lets the history panel follow:
 *
 * - **One owner.** `AreaSectionPanel` is the only publisher. It publishes the
 *   section actually on screen — after resolving `?property=`/`?period=`, after
 *   a reader picks a section, and never during render.
 * - **Scoped to one area.** A published scope carries the pack geography id, so
 *   a page can only ever receive its own area's scope. Nothing is carried
 *   between routes.
 * - **Independent period scopes.** The scope names the section's *era*; the
 *   monthly grid has its own month-by-month window and must never present
 *   itself as the selected aggregate period. Consumers label the two
 *   separately.
 * - **Late subscribers still see it.** `currentAreaSectionScope` returns the
 *   last published value, so an island that hydrates after the publisher (an
 *   island's `client:idle` history panel usually does) starts from the section
 *   on screen rather than from the build-time default.
 * - **Client only.** Publishing and reading are no-ops during a server render,
 *   so a static build keeps its fixed build-time scope and no state can leak
 *   between server renders.
 *
 * Pure and browser-safe: no React, no DOM, no `node:*`.
 */

import type { AreaPageProperty } from "@/utils/area-selection";
import type { PropertyTypeId } from "@/utils/observed-periods";

/**
 * The history property type for a fieldnote section property.
 *
 * The two vocabularies are the same four ids, and this map is deliberately
 * explicit rather than a cast: it fails to compile if either side is renamed,
 * and the unit tests pin that the two sets agree.
 */
export const HISTORY_PROPERTY_FOR_SECTION: Readonly<
  Record<AreaPageProperty, PropertyTypeId>
> = {
  all: "all",
  hdb: "hdb",
  ec: "ec",
  condo: "condo",
};

/** What the fieldnote is currently showing, published by the section panel. */
export interface AreaSectionScope {
  /** Pack geography id (`"TAMPINES"`), not the route slug. */
  areaId: string;
  /** The joint section's property type, as the history panel needs it. */
  property: PropertyTypeId;
  /** The joint era id (`year_2025`, `whole`, …) the section reports. */
  era: string;
}

type AreaSectionListener = (scope: AreaSectionScope) => void;

const listeners = new Set<AreaSectionListener>();

let currentScope: AreaSectionScope | null = null;

function isClient(): boolean {
  return typeof window !== "undefined";
}

/**
 * Publish the section on screen.
 *
 * Called only from the section panel (an effect or an event handler), never
 * during render. A no-op on the server, and a no-op when the scope is unchanged
 * so re-renders do not wake every subscriber.
 */
export function publishAreaSectionScope(scope: AreaSectionScope): void {
  if (!isClient()) return;
  if (
    currentScope !== null &&
    currentScope.areaId === scope.areaId &&
    currentScope.property === scope.property &&
    currentScope.era === scope.era
  ) {
    return;
  }
  currentScope = scope;
  for (const listener of [...listeners]) {
    listener(scope);
  }
}

/**
 * The last published scope for `areaId`, or `null`.
 *
 * Scoped by area id: a subscriber on a different area never inherits another
 * page's selection, even when an island hydrates late.
 */
export function currentAreaSectionScope(
  areaId: string,
): AreaSectionScope | null {
  if (!isClient()) return null;
  if (currentScope === null || currentScope.areaId !== areaId) return null;
  return currentScope;
}

/**
 * Follow the published scope. Returns the unsubscribe function.
 *
 * Subscribers receive every later publication; the caller decides whether a
 * scope for another area is relevant (it cannot be, for a single fieldnote).
 */
export function subscribeAreaSectionScope(
  listener: AreaSectionListener,
): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Drop the controller's state (tests, or a forced remount). */
export function clearAreaSectionScope(): void {
  currentScope = null;
  listeners.clear();
}
