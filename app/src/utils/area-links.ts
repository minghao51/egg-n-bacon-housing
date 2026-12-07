/**
 * Client-safe builders for `/areas/<slug>` links and for the return path.
 *
 * Lives outside `area-page.ts` because that module reads the published assets
 * with Node built-ins at build time; importing it from a React island would
 * pull `node:fs` into the browser bundle. This file may import pure,
 * browser-safe modules only — never `area-page.ts`, `node:*`, a component or
 * React.
 *
 * ## The URL-state contract (R09/F16–F18)
 *
 * The explorer → fieldnote → explorer round trip is a two-direction contract,
 * and this module is its only owner. Both directions validate; neither
 * forwards an arbitrary query.
 *
 * **Outbound** ({@link areaHref}) writes exactly the keys in
 * {@link AREA_RETURN_PARAMETERS}, each one validated against the explorer's own
 * vocabulary before it is written:
 *
 * | Key | Accepted | Note |
 * | --- | --- | --- |
 * | `from` | the literal `explore` | the round-trip marker |
 * | `property` | `EXPLORER_PROPERTIES` | always written when supplied |
 * | `period` | a legacy era id or a concrete observed-period id | always written when supplied |
 * | `metric`, `sort` | `EXPLORER_METRICS` | omitted when equal to the default |
 * | `direction` | `asc` \| `desc` | omitted when equal to the default |
 * | `minSales` | `all` or 0–999999 | omitted when equal to the default |
 * | `search` | free text, ≤ 80 characters, no control characters | omitted when empty |
 * | `area` | a planning-area token, ≤ 64 characters | uppercased |
 * | `page` | 1–9999 | omitted when 1 |
 * | `view` | `list` \| `map` \| `table` | omitted when the default |
 *
 * Redundant values are dropped by the explorer's own
 * `serializeExplorerSelection`, so a default selection keeps the short link it
 * always had and the link cannot drift from the address bar it returns to.
 * Nothing else is ever written: an unknown field on the object passed in is
 * ignored, and the lists themselves are imported from
 * `explorer-selection.ts`/`explorer-view.ts` rather than restated here.
 *
 * **Inbound** ({@link explorerReturnHref}) rebuilds the explorer query from the
 * fieldnote's own search string, and rejects:
 *
 * - **Nothing at all** unless the fieldnote was reached from the explorer
 *   (`from=explore`), so a direct visit returns to the plain route.
 * - **External targets**: `exploreHref` is reduced to a same-origin absolute
 *   path; anything with a scheme, a protocol-relative `//host` prefix, a
 *   backslash-based spelling such as `/\evil.example/explore`, a control
 *   character or an embedded query falls back to `/explore`. A leading `/` is
 *   not trusted on its own: the path must resolve to the placeholder origin.
 * - **Unsupported values**: every key is checked against the table above, so a
 *   hand-edited or truncated URL lands on the documented default instead of a
 *   different valid selection.
 * - **Duplicate or conflicting keys**: a key repeated with more than one
 *   distinct value is dropped rather than resolved arbitrarily.
 * - **Excessive free text**: `search` and `area` are length- and character-
 *   bounded.
 *
 * **Never carried**: financing or income inputs. They are not in the key list,
 * so they cannot be written into a link, and this module has no storage,
 * telemetry or logging path at all — it returns strings to its caller.
 */

import {
  EXPLORER_DEFAULTS,
  EXPLORER_METRICS,
  EXPLORER_PROPERTIES,
  isConcretePeriod,
  isLegacyPeriod,
  serializeExplorerSelection,
  type ExplorerPeriod,
  type ExplorerSelection,
} from "@/utils/explorer-selection";
import { isExplorerView, parseExplorerView } from "@/utils/explorer-view";

/** The one marker that means "this reader came from `/explore`". */
export const AREA_RETURN_MARKER = "explore";

/**
 * Every query key the fieldnote may hand back, in the order the return link
 * writes them. This list is the contract: a key outside it is never forwarded.
 */
export const AREA_RETURN_PARAMETERS = [
  "from",
  "property",
  "period",
  "metric",
  "sort",
  "direction",
  "minSales",
  "search",
  "area",
  "page",
  "view",
] as const;

/** Longest accepted free-text value (`search`, `area`), in characters. */
export const AREA_RETURN_MAX_TEXT_LENGTH = 80;

/** Longest accepted planning-area token, in characters. */
const AREA_TOKEN_MAX_LENGTH = 64;

/** Highest accepted `?page=`; the explorer itself never emits more digits. */
const MAX_PAGE = 9999;

/** Highest accepted `?minSales=`; mirrors the explorer's clamp bound. */
const MAX_MIN_SALES = 100000;

/** A cheap ceiling for every value, before any per-key rule. */
const MAX_VALUE_LENGTH = 96;

/** Control characters never belong in a link, in any key. */
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f]/;

/**
 * A planning-area token: one leading alphanumeric, then letters, digits,
 * spaces and the punctuation published ids actually contain
 * (`KALLANG/WHAMPOA`, `MARINE PARADE`, `BUKIT TIMAH`).
 */
const AREA_TOKEN = /^[A-Za-z0-9][A-Za-z0-9 ,'/.()\-]{0,63}$/;

/** Legacy era id or a well-formed concrete observed-period id. */
export function isExplorerPeriodValue(value: string): boolean {
  return isLegacyPeriod(value) || isConcretePeriod(value);
}

export interface AreaHrefSelection {
  property?: string;
  period?: string;
  metric?: string;
  sort?: string;
  direction?: string;
  minSales?: number | null;
  search?: string;
  area?: string | null;
  page?: number;
}

/**
 * One allow-listed value, or `null` when it must be dropped.
 *
 * Every vocabulary is checked against what `/explore` actually accepts, so a
 * hand-edited fieldnote URL cannot smuggle an arbitrary value back into the
 * explorer's address bar, and this module cannot write one out either.
 */
function acceptedValue(key: string, value: string): string | null {
  if (value.length === 0 || value.length > MAX_VALUE_LENGTH) return null;
  if (CONTROL_CHARACTERS.test(value)) return null;

  // Free-text keys are the only ones where surrounding whitespace is
  // meaningless; a blank value is dropped rather than echoed.
  const trimmed = value.trim();
  if (trimmed === "") return null;

  switch (key) {
    case "from":
      return value === AREA_RETURN_MARKER ? value : null;
    case "property":
      return (EXPLORER_PROPERTIES as readonly string[]).includes(trimmed)
        ? trimmed
        : null;
    case "period":
      return isExplorerPeriodValue(trimmed) ? trimmed : null;
    case "metric":
    case "sort":
      return (EXPLORER_METRICS as readonly string[]).includes(trimmed)
        ? trimmed
        : null;
    case "direction":
      return trimmed === "asc" || trimmed === "desc" ? trimmed : null;
    case "minSales":
      return trimmed === "all" || /^\d{1,6}$/.test(trimmed) ? trimmed : null;
    case "page":
      return /^\d{1,4}$/.test(trimmed) && Number(trimmed) >= 1
        ? trimmed
        : null;
    case "view":
      return isExplorerView(trimmed) ? trimmed : null;
    case "area":
      if (trimmed.length > AREA_TOKEN_MAX_LENGTH) return null;
      if (!AREA_TOKEN.test(trimmed)) return null;
      // The explorer's own parser uppercases; writing the canonical form keeps
      // a shared link stable across a round trip.
      return trimmed.toUpperCase();
    case "search":
      return trimmed.length > AREA_RETURN_MAX_TEXT_LENGTH ? null : trimmed;
    default:
      return null;
  }
}

/** One enumerated value, or `null` when it is not in `allowed`. */
function pickEnum<T extends string>(
  value: string | undefined,
  allowed: readonly T[],
): T | null {
  if (value === undefined) return null;
  for (const candidate of allowed) {
    if (candidate === value) return candidate;
  }
  return null;
}

/** A legacy era id or a concrete observed-period id, or `null`. */
function pickPeriod(value: string | undefined): ExplorerPeriod | null {
  if (value === undefined) return null;
  if (isLegacyPeriod(value)) return value;
  if (isConcretePeriod(value)) return value;
  return null;
}

/** Validate the supplied fields and layer them over the documented defaults. */
function acceptedSelection(input: AreaHrefSelection): ExplorerSelection {
  const next: ExplorerSelection = { ...EXPLORER_DEFAULTS };

  const property = pickEnum(input.property, EXPLORER_PROPERTIES);
  if (property !== null) next.property = property;

  const period = pickPeriod(input.period);
  if (period !== null) next.period = period;

  const metric = pickEnum(input.metric, EXPLORER_METRICS);
  if (metric !== null) next.metric = metric;

  const sort = pickEnum(input.sort, EXPLORER_METRICS);
  if (sort !== null) next.sort = sort;

  const direction = pickEnum(input.direction, ["asc", "desc"] as const);
  if (direction !== null) next.direction = direction;

  if (input.minSales === null) {
    next.minSales = null;
  } else if (
    input.minSales !== undefined &&
    Number.isSafeInteger(input.minSales) &&
    input.minSales >= 0 &&
    input.minSales <= MAX_MIN_SALES
  ) {
    next.minSales = input.minSales;
  }

  const search = input.search?.trim();
  if (search !== undefined && search !== "") {
    const accepted = acceptedValue("search", search);
    if (accepted !== null) next.search = accepted;
  }

  const area = input.area === null ? null : input.area?.trim();
  if (area !== null && area !== undefined && area !== "") {
    const accepted = acceptedValue("area", area);
    if (accepted !== null) next.area = accepted;
  }

  if (
    input.page !== undefined &&
    Number.isSafeInteger(input.page) &&
    input.page >= 1 &&
    input.page <= MAX_PAGE
  ) {
    next.page = input.page;
  }

  return next;
}

/**
 * Build an area-page path, carrying the whole explorer selection so the page
 * can offer a return link that restores it.
 *
 * `property` and `period` are always written when the caller supplied a valid
 * value: the fieldnote anchors its section on them, and a concrete published
 * period must stay pinned in the URL (the explorer's default period is
 * release-dependent). Every other key is omitted when it equals the explorer's
 * documented default, exactly like the explorer's own address bar.
 *
 * `view` is the representation the reader clicked from, when the caller knows
 * it; the list is the default and writes nothing.
 */
export function areaHref(
  slug: string,
  selected?: AreaHrefSelection,
  view?: string | null,
): string {
  const input = selected ?? {};
  const selection = acceptedSelection(input);

  const params = new URLSearchParams();
  params.set("from", AREA_RETURN_MARKER);

  const property = pickEnum(input.property, EXPLORER_PROPERTIES);
  if (property !== null) params.set("property", property);
  const period = pickPeriod(input.period);
  if (period !== null) params.set("period", period);

  const serialized = serializeExplorerSelection(
    selection,
    EXPLORER_DEFAULTS,
  );
  for (const [key, value] of serialized) {
    // The two keys the fieldnote needs are already pinned above.
    if (key === "property" || key === "period") continue;
    params.set(key, value);
  }

  const serializedView = serializedViewFor(view);
  if (serializedView !== null) params.set("view", serializedView);

  return `/areas/${encodeURIComponent(slug)}?${params.toString()}`;
}

/**
 * The `?view=` value for a link, or `null` when it adds nothing.
 *
 * Round-trips through the shared parser/serialiser, so an unknown view — or the
 * default — never reaches the URL.
 */
function serializedViewFor(view: string | null | undefined): string | null {
  if (view === undefined || view === null) return null;
  if (!isExplorerView(view)) return null;
  return parseExplorerView(view) === "list" ? null : view;
}

/**
 * Reduce a caller-supplied explorer href to a same-origin absolute path.
 *
 * The fieldnote's return link points at a path this site renders; an absolute
 * URL, a protocol-relative one or a backslash-based spelling would be an open
 * redirect, so each is replaced by the plain route.
 *
 * A leading `/` is **not** sufficient: browsers treat `\` as `/` in authority
 * parsing (and drop tabs and newlines entirely), so `/\evil.example/explore`
 * resolves to `https://evil.example/explore` even though it is neither an
 * absolute nor a protocol-relative URL. The path is therefore rejected for
 * backslashes and control characters outright, and then *proved* same-origin by
 * resolving it against a placeholder base — the check that holds even for a
 * spelling nobody thought of. Valid internal paths (`/explore`,
 * `/egg-n-bacon-housing/explore`) resolve to the placeholder origin and pass
 * through unchanged.
 */
function safeExplorePath(exploreHref: string): string {
  const path = exploreHref.split(/[?#]/)[0] ?? "";
  if (!path.startsWith("/") || path.startsWith("//")) return "/explore";
  if (path.includes("\\")) return "/explore";
  if (CONTROL_CHARACTERS.test(path)) return "/explore";

  // Same-origin proof: the placeholder is not a real host, so any path that
  // resolves away from it has smuggled an authority in.
  const placeholder = "http://same-origin.invalid";
  try {
    if (new URL(path, placeholder).origin !== placeholder) return "/explore";
  } catch {
    return "/explore";
  }

  return path;
}

/**
 * The explorer URL a fieldnote's return link should point at.
 *
 * `search` is the fieldnote's own query string. Only keys in
 * {@link AREA_RETURN_PARAMETERS} survive, each in its published vocabulary, and
 * only when the reader actually arrived from `/explore` — otherwise the link is
 * the plain explorer route.
 */
export function explorerReturnHref(
  exploreHref: string,
  search: string,
): string {
  const target = safeExplorePath(exploreHref);

  let params: URLSearchParams;
  try {
    params = new URLSearchParams(search);
  } catch {
    return target;
  }

  // A repeated marker with different values is not a selection.
  const markers = [...new Set(params.getAll("from"))];
  if (markers.length !== 1 || markers[0] !== AREA_RETURN_MARKER) return target;

  const query = new URLSearchParams();
  for (const key of AREA_RETURN_PARAMETERS) {
    const values = [...new Set(params.getAll(key))];
    // Absent (0) or duplicated/conflicting (>1): drop the key entirely rather
    // than pick a winner the reader never chose.
    if (values.length !== 1) continue;
    const value = acceptedValue(key, values[0] ?? "");
    if (value !== null) query.set(key, value);
  }

  const qs = query.toString();
  return qs === "" ? target : `${target}?${qs}`;
}
