# R01 — Scope-safe research map — 2026-12-04

- **Slice / F IDs:** R01 (F01) · **Status:** complete (local implementation and gates pass; mandatory project review pending)
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a`. Pre-existing and untouched: modified `docs/plans/README.md`, `prompts/handoffs.md`; untracked `docs/plans/2026-12-04-application-reliability-specification.md`, `prompts/application-reliability-handoff.md`.
- **Reproduction:** before any source edit, the published `app/public/data/map_metrics.json.gz` was read directly:

  ```
  zcat app/public/data/map_metrics.json.gz | python3 -c "import json,sys; d=json.load(sys.stdin); ..."
  ```

  For TAMPINES, the scope-qualified quantities differ across `whole`, `whole_hdb`, `recent_condo`, `pre_covid_ec` (median_price 360000 / 330800 / 1450000 / 1215000; median_psf 299 / 276 / 1592 / 1154; volume 97723 / 84847 / 6999 / 961), but `yoy_change_pct = -29.11`, `rental_yield_median = 6.02`, `affordability_ratio = 4.24`, `momentum = 33.58` and `momentum_signal = "Strong Acceleration"` are byte-identical in all four. The pre-fix map took `currentMetrics[metric]` for any of the six metrics, so those whole-population margins were rendered as scoped observations under four different labels. Baseline gates recorded before editing: `bun run test:unit` 575 pass / 0 fail; `bun run astro check` 0 errors / 0 warnings / 19 hints (236 files). A pre-change browser capture was not taken; the asset-level reproduction above plus the new E2E assertions pin the behaviour.
- **Decisions:**
  - One shared support matrix in `app/src/utils/metric-support.ts`. It aliases the existing evidence restriction `OBSERVED_METRICS` in `observed-data.ts`; `leaderboard-observed.ts` now derives `SCOPED_RANK_METRICS` and `UNSUPPORTED_METRIC_REASONS` from it instead of keeping a second allowlist. Only `median_price`, `median_psf`, `volume` are scoped.
  - Growth (`yoy_change_pct`/`yoy_growth_pct`), momentum, mean/median rental yield and affordability are withheld for **every** period and property type, including `whole`: their published values are repeated margins and `whole` (all history) cannot own a year-over-year change. The reason is named from the shared matrix.
  - The map keeps the requested (unsupported) metric in state and URL rather than relabelling it. It renders a neutral `NO_DATA` fill, no rank, a reason in the legend/notice/inspector, and a deliberate `Show Median Price` offer. The dropdown also marks unsupported options and is linked to the reason via `aria-describedby`.
  - Presets were re-pointed to supported lenses with honest labels (`Show highest PSF`, `Show busiest areas by sales`); the archive preset keeps its three layers on `median_price`. No preset silently reuses an old growth/affordability label.
  - Tooltip and Area Inspector no longer read unscoped `yoy_change_pct`, `rental_yield_median`, `affordability_ratio`, `affordability_class` or `momentum_signal`; growth/momentum/affordability show `Withheld`, and the tooltip names the whole-population-margin reason rather than only a generic withholding note. The explorer handoff keeps its disclosed fallback and now names the scope reason.
  - Archived layer inspection, its historical forecast gate and group-isolated load failures were not changed.
- **Changed files:**
  - `app/src/utils/metric-support.ts` (new) — shared scoped allowlist, reasons, `isScopedMetric`, `unsupportedMetricReason`, `metricSupport`.
  - `app/src/utils/leaderboard-observed.ts` — Compare Areas aliases the shared allowlist/reasons.
  - `app/src/utils/map-archive.ts` — `observedLegend` returns `supported`/`reason`, withholds unit/status for unscoped metrics.
  - `app/src/components/dashboard/PriceMap.tsx` — support guard for fills, legend, tooltip, rankings, inspector, presets, metric selector, direct URL state and offer.
  - `app/src/components/dashboard/map/lib/handoff.ts` — handoff note names the scope reason.
  - `app/tests/unit/metric-support.test.ts` (new) — support matrix, leaderboard parity, direct-link parsing, published duplicate-value evidence.
  - `app/tests/unit/map-archive.test.ts`, `app/tests/unit/map-handoff.test.ts` — legend/handoff reason expectations.
  - `app/tests/e2e/research/map.spec.ts` — root E2E: presets, unsupported deep link, inspector, filters, tooltip.
  - `app/tests/e2e/pages-base.spec.ts` — Pages E2E: unsupported deep link, preset, inspector, filters under the base path.
  - **Invariants preserved:** Hamilton/Medallion untouched; no published-data regeneration; missing-source/empty/unknown stay distinct; archive gates intact; no evidence/hash ledger edits.
- **Tests:**
  - `cd app && PATH="$HOME/.bun/bin:$PATH" bun install --frozen-lockfile` — exit 0, no changes.
  - `bun run test:unit` — **584 pass / 0 fail**, 37 files (baseline 575/0, 36 files; +9 tests).
  - `bun run astro check` — **0 errors / 0 warnings / 18 hints**, 237 files (baseline 0/0/19, 236 files; the new support file adds no hints, and removing the stale unused default `React` import from the touched `PriceMap.tsx` reduces the count by one).
  - `bun run validate-data` — exit 0: 19 assets, release `0e1013ee485f`, v2 pack `2c30e2aa836c`, monthly history 4 payloads / 47104 cells.
  - `bun run build` — exit 0, 235 pages. `bun run build:pages` — exit 0, 235 pages.
  - `git diff --check` — exit 0, no whitespace errors.
  - Remaining shared gates run post-change (recorded as current-state evidence, not retroactive baseline): pipeline pytest 31 passed, ingestion pytest 155 passed, bronze/export pytest 95 passed; `ruff check .` and `ruff format --check .` clean (139 files); `mypy` clean (46 source files); pyright ratchet 218 errors / 22 files with no growth; agent-skills validator clean (2 skills). All exit 0.
  - Focused regression names: `support matrix > only price, PSF and volume are scoped`; `… Compare Areas uses the same allowlist`; `… every map metric has an explicit outcome`; `… withholding covers every period/property pair, including whole HDB, recent condo and pre-COVID EC`; `direct URL links cannot bypass the guard`; `published asset evidence > Tampines repeats growth, yield and affordability across four scopes`; `observed legend > an unscoped metric gets a named reason`.
- **Root/Pages/browser evidence:**
  - Root: `PLAYWRIGHT_SERVER_COMMAND='bun run preview -- --host 127.0.0.1' PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' bunx playwright test tests/e2e/research/map.spec.ts` — **17 passed**, exit 0. Includes unsupported direct link (neutral legend, no rank, 3× `Withheld`, `Show Median Price` recovery), all four presets selecting supported metrics, supported median/count changes under `CONDO` + `Recent`, and a tooltip without unscoped values. Server started/stopped by Playwright; no interception.
  - Compatibility route: `tests/e2e/dashboard/map.spec.ts` — **4 passed**, exit 0 (after rebuilding the root artifact; a prior run against the Pages layout failed only because its assets are base-prefixed).
  - Pages: `bun run build:pages` then `PAGES_ORIGIN=http://127.0.0.1:4402 PAGES_BASE_PATH=/egg-n-bacon-housing PLAYWRIGHT_BASE_URL=http://127.0.0.1:4402/egg-n-bacon-housing/ PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages' bunx playwright test tests/e2e/pages-base.spec.ts` — **10 passed**, exit 0, including the new map scope test. No interception; the Pages static server serves raw `.gz` bytes.
  - Active LSP diagnostics on the 10 touched source/test files: no TypeScript errors; only repository-wide style advisories (extensionless relative imports, pre-existing nested ternaries/non-null assertions in `map-archive.ts`/`leaderboard-observed.ts`).
- **Asset/ledger/hash impacts:** none. `app/public/data/catalog.jsonl.gz` and `app/bun.lock` remained unchanged after both builds; no asset, edition, attestation or hash ledger was touched.
- **Review:** required project review returned no blocking findings. Follow-up should-fix resolved: the period test now exercises every period/property pair against the published joint sections and explicitly covers whole HDB, recent condo and pre-COVID EC. Follow-up suggestion resolved: the tooltip's withheld-quantities note now names the whole-population-margin reason. Final review verdict: **approve; no implementation changes required**. Re-verified after the follow-up: `bun run test:unit` 584 pass / 0 fail; `bun run astro check` 0 errors / 0 warnings / 18 hints; root `tests/e2e/research/map.spec.ts` 17 passed; Pages `tests/e2e/pages-base.spec.ts` 10 passed after `bun run build:pages`; `bun run build` exit 0 with catalog/bun.lock unchanged. A stale TS6133 advisory for the pre-existing unused `React` default import was cleared by removing that import under `jsx: react-jsx`. Open limitations: pre-change browser capture was not taken (asset reproduction used); the map still displays price/PSF/volume for an unsupported selection's tooltip because those three remain scope-proven, while the selected metric is explicitly marked unpublished; no new dependency was added.
- **Next pickup:** await explicit parent instruction. R02–R13 remain pending; no commits, deployments or data refresh were performed.
