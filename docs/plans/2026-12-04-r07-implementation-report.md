# R07 — Complete chart-column intent — 2026-12-04

- **Slice / F IDs:** R07 (F09) · **Status:** complete (implementation and slice verification passed; required review pending — orchestrator verifies before tracker update)
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a`. The working tree already carried the R01–R06 diffs and their planning docs/reports (`git diff --stat` at start: 35 files, +2376/−472, plus untracked R01–R06 sources, tests, fixtures and reports). None were reverted, restored or overwritten. `app/public/data/README.md` was already modified by R03; it is untouched by this slice. No data, ledger, hash, asset or workflow file was edited.
- **Reproduction:** `bun /tmp/repro-r07.ts` (parser called with the frozen marker + table from `docs/analytics/editions/legacy/2026-11-12/mrt-impact.md:47`) printed, before the change:

  ```
  dataset labels: [ "Mean Price PSF", "Transactions" ]
  dropped: []
  rendered units: [ ["currency",["Mean Price PSF"]], ["count",["Transactions"]] ]
  exit=0
  ```

  `data-chart-columns="MRT Premium,Mean Price PSF,Transactions"` produced a non-null chart with the requested `MRT Premium` column silently discarded (`headers.indexOf("MRT Premium") === -1` against the header `MRT Premium per 100m`), so the renderer drew a chart titled **"Town-level MRT premium variation"** from PSF and transaction counts only. Both `tableToChartData()` and its single explicit-column caller (`InlineChartRenderer.tsx`) returned/consumed a nullable `ChartData`, which cannot express "matched but unparseable" separately from "requested but absent".
- **Decisions:**
  1. **New resolver instead of a wider return type.** `tableToChartSelection(table, valueColumns?)` returns `{ data, matches, unmatched, ambiguous, unparseable, complete }`; `tableToChartData()` now delegates to it and keeps its old `ChartData | null` contract for the auto-detect caller (`ChartRenderer.tsx`). Distinguishing requested-but-unmatched from matched-but-unparseable therefore reaches the renderer without a breaking signature change.
  2. **Withholding is the default for explicit requests.** `InlineChartRenderer` withholds the whole chart when any requested column is unmatched, ambiguous or holds no plottable value in any row, and renders a note naming each column; the source table is untouched. Auto-detected tables (no `data-chart-columns`) keep their previous drop-empty-series behaviour. Withheld notes use `data-chart-withheld="true"` and no longer claim the `.chart-container` class, so "a chart was drawn" stays a meaningful assertion.
  3. **One explicitly registered presentation alias, not fuzzy matching.** `CHART_COLUMN_ALIASES` maps the marker label `MRT Premium` to the exact header `MRT Premium per 100m`, and each entry carries `source` (the frozen edition and current article) and `owner` (this file; removal condition). Exact header matches always win over the alias; alias targets must resolve to exactly one header; no prefix/substring/similarity matching exists. Duplicate headers and two requests resolving to one column are reported as `ambiguous` (`duplicate-header` / `duplicate-selection`) and reject.
  4. **Frozen markdown was not edited.** The mismatch is fixed in the renderer only; the legacy MRT edition, signed articles and evidence hashes are byte-identical.
  5. **Observed consequence, deliberately accepted by the rule:** the legacy `price-forecasts` archive chart is now withheld (its requested `95% CI Width` column holds only `±…%` cells), and the existing no-chart tables in legacy `macro-sensitivity` / `temporal-evolution` now name the columns instead of a generic message. Legacy/current `spatial-hotspots` still charts: the markdown `Gi\* Statistic` header reaches the DOM as `Gi* Statistic`, an exact match (verified in `dist/…/spatial-hotspots/index.html`).
- **Changed files:** `app/src/utils/data-parser.ts` (resolver, alias register, gap description), `app/src/components/charts/InlineChartRenderer.tsx` (withhold + note path), `app/tests/unit/data-parser-charts.test.ts`, `app/tests/e2e/analytics/archive.spec.ts` · **Invariants preserved:** per-unit chart splitting (`splitDatasetsByUnit` untouched), missing-value treatment (nulls preserved; only an all-null matched column is reported), lease-chart withholding (`studyEvidence().chartsWithheld` gate untouched — re-verified by E2E), root/rAF/ResizeObserver teardown (withheld notes are tracked in `createdNodes` and removed on teardown), frozen assets/evidence, no data refresh, no commits.
- **Tests:**

  | Command | Result |
  | --- | --- |
  | `bun test tests/unit/data-parser-charts.test.ts` | **exit 0 — 25 passed, 0 failed** (12 pre-existing + 13 new R07 cases) |
  | `bun test tests/unit/data-parser-charts.test.ts tests/unit/area-page.test.ts tests/unit/edition-registry.test.ts` | **exit 0 — 91 passed, 0 failed** |
  | `bun run test:unit` | **exit 0 — 634 passed, 0 failed** (40 files) |
  | `bun run astro check` | **exit 0 — 0 errors / 0 warnings / 18 hints** (245 files; no hint added by touched files; matches the post-R01–R06 observed 18, the historical guidance quotes 22 and the audit baseline 19 — reconcile, not headroom) |
  | `git diff --check` | **exit 0** |
  | Active LSP diagnostics on the four touched files | 1 pre-existing warning (`data-parser.ts:186` global `isNaN`, present at baseline, unchanged) |

  New unit coverage (names abbreviated): exact matches render in request order; requested-but-unmatched separated from unparseable; all-missing request; registered MRT alias resolves to the frozen header; exact header beats alias; lookalike labels never fuzzy-match; duplicated header ambiguous; two requests to one column ambiguous; label requested twice ambiguous; partially published cells stay null; auto-detect unchanged; alias entries carry source+owner; alias target still exists in the frozen edition and the frozen marker still asks for the short label.

  New E2E (`tests/e2e/analytics/archive.spec.ts`, `chart column intent`): the MRT archive charts `MRT Premium per 100m` alongside `Mean Price PSF` and `Transactions` with no withheld note and the table present; legacy `price-forecasts` withholds with a note naming `95% CI Width` and no `.chart-container`; legacy `macro-sensitivity` names `SORA Rate (%)`; the existing lease-withholding test still passes.
- **Root/Pages/browser evidence:** `bun install --frozen-lockfile` (bun 1.2.23, no changes) · `bun run build` **exit 0, 235 pages**, `app/public/data/catalog.jsonl.gz` and `app/bun.lock` unmodified · `bun run build:pages` **exit 0, 235 pages**, no catalog drift. Playwright against the built root artifact (owned server, no interception):

  ```
  $ PLAYWRIGHT_SERVER_COMMAND='bun run preview' PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' \
    bunx playwright test tests/e2e/analytics/archive.spec.ts
  exit 0 — 7 passed (5.2s)

  $ PLAYWRIGHT_SERVER_COMMAND='bun run preview' PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' \
    bunx playwright test tests/e2e/analytics
  exit 0 — 78 passed (11.3s)
  ```

  The analytics suite includes the lease gate (`articles.spec.ts` "withholds the lease study chart and states the unit review"), the height ratchet, and the `Render tests` for findings charts, so withholding did not shrink/lose an expected chart. Pages-base specs were not re-run for this slice: the archive spec routes are root-relative and no base path was changed. Servers: every server was Playwright-owned and stopped; ports 4321/4402 verified free afterwards. No browser session left running.
- **Asset/ledger/hash impacts:** none. `git status --porcelain app/public/data app/bun.lock` shows only the pre-existing R03 `README.md` modification. No generation, cutoff, edition, ledger, evidence record or signed artifact was regenerated, re-pinned or edited.
- **Review:** final verdict **approve with notes**. No critical or should-fix findings; the reviewer suggested stronger E2E assertions on rendered chart legend labels, noted as a non-blocking coverage improvement. A focused test file assumes the `app/` working directory, as documented in the verification commands. Open limitations: (a) the alias is a renderer-side presentation mapping, so a future edition that renames the header must update `CHART_COLUMN_ALIASES` — the unit test pins the frozen source and fails loudly if the target header disappears; (b) the rule withholds rather than partially charting, so authors of new markers must name headers exactly (or register an owned alias); (c) legacy tables that were already uncharted now carry a more specific note — a copy change reviewed in the E2E assertions.
- **Next pickup:** orchestrator verification/review, then a tracker-row update for R07; otherwise await instruction. No commits, deploys or data refresh performed.
