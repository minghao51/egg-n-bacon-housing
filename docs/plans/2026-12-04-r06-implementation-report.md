# R06 — Mobile explorer and bounded provenance — 2026-12-04

- **Slice / F IDs:** R06 (F08, F15) · **Status:** complete locally (browser-measured; no formal UX sign-off, see Limitations)
- **Baseline SHA / pre-existing changes:** implementation baseline `dc987d9f1f41b6beaf237af8401fdb13ba714b7a` with the completed R01–R05 working-tree diffs and the programme planning documents already present and untouched. R06 adds its own diff on top (`git diff --stat`: 35 files changed overall; the R06 part is the 8 files listed below plus one new unit-test file).
- **Reproduction:** measured in a real browser against the built artifact (`node scripts/serve-dist.mjs`, root build), before any R06 change:
  - document scroll width **477 px** at 320/360/390 px viewports (viewport +157/+117/+87) in the default, list and table states, and **494 px** in the map state; 768 and 1440 were already clean. The single offender was the 64-character generation id — `<code class="font-mono">` rendered 461 px wide, right edge at 477 px.
  - at 390×844 the first results heading started at **y = 2176 px** (settings rail 1213 px tall, top at 885 px), i.e. ~2.6 screens down.
  - the table's horizontal overflow was already locally contained but the scroll region had no accessible name and no keyboard focus, so a keyboard reader could not reach the clipped columns.
  - a long error path (`HTTP 404 for …/observed-asset-…json.gz`) already wrapped because that one paragraph carried `break-words`; the generation ids in both footers did not.

- **Decisions:**
  - **One shared wrapping rule, applied only to provenance tokens.** `.wrap-token { overflow-wrap: anywhere; }` in `globals.css`, applied to generation/period ids and error paths. `anywhere` (not `break-word`) is required: it also lets the token shrink the min-content width of a grid/flex item. No truncation, ellipsis, `overflow: hidden` or inner scroll container — the identifier stays fully readable, and no global overflow-hiding workaround was introduced.
  - **Native `<details>` disclosure for the advanced settings.** Below `lg` the rail stacks above the results, so the period list + sample rule + threshold notes collapse; at `lg` and up it opens by default beside the results (unchanged two-column layout). `open` is React-controlled *only* so a filter-driven re-render cannot reset the reader's state; the element, its keyboard behaviour and its semantics are the platform's.
  - **Active-scope summary kept visible** (`HDB · 12 months to 2026-10 · at least 150 sales`) with property type as the always-visible primary choice, plus a `lg:hidden` "Jump to results" link to `#explorer-results` (`tabIndex={-1}`), so the fragment both scrolls and moves focus.
  - **Table overflow stays local and named:** `<section aria-label="Observed values table" tabIndex={0} class="overflow-x-auto …">`. Focus ring reuses the existing global ring tokens. The long provenance sentence moved out of `<caption>` (which scrolls sideways with the columns) into a wrapping paragraph above the region; the table keeps a short `sr-only` caption.
  - **Rejected:** duplicating the settings rail (mobile + desktop copies) — duplicate radio groups with one `name`; JS-measured layout; a CSS-only "force open at lg" override of a closed `<details>` (fragile across engines); adding any dependency (none added).

- **Changed files:**
  - `app/src/components/explorer/ExplorerSettings.tsx` — `<details>` disclosure, scope summary, jump link, exported `selectedPeriodLabel` / `sampleRuleLabel` / `scopeSummaryText` helpers, `resultsId` prop.
  - `app/src/components/explorer/ExplorerView.tsx` — `EXPLORER_RESULTS_ID` on the view root (`tabIndex={-1}`, `scroll-mt-20`), named focusable table scroll region, mobile scroll hint, provenance paragraph outside the scroll box, token wrapping.
  - `app/src/components/explorer/ExplorerWorkspace.tsx` — passes `resultsId`; wraps generation/period tokens; message paragraph uses `.wrap-token`.
  - `app/src/components/explorer/ExplorerMap.tsx` — wraps generation/period/section tokens in the figure footer.
  - `app/src/styles/globals.css` — the single `.wrap-token` rule, with its rationale.
  - `app/tests/e2e/explore.spec.ts` — new R06 suites (13 tests, below).
  - `app/tests/e2e/explorer-map.spec.ts` — the table-provenance assertions now target the paragraph beside the table instead of the in-table caption (R06 moved it deliberately).
  - `app/tests/e2e/pages-base.spec.ts` — the 390 px pack test reads the always-visible scope summary, then opens the disclosure before asserting the checked period radio (the radio is now inside the disclosure at that width).
  - `app/tests/unit/explorer-settings-scope.test.ts` — 5 new unit tests for the summary helpers.
  - **Invariants preserved:** R01 map scope guards, R02 publication gates, R03 serving contract, R04 manifest parity and R05 history state are untouched (no edits to `PriceMap.tsx`, workflows, `serve-*`, `release-manifest.ts`, `AreaHistoryPanel.tsx`, `area-history.ts`). No assets, data, ledgers, editions or hashes changed. No R09 files (`area-links`, fieldnote navigation/loaders) were touched.

- **Tests:**
  - New unit suite `app/tests/unit/explorer-settings-scope.test.ts`: **5 pass / 0 fail** — published label not raw id; threshold vs thin-sample wording; combined-property wording; stale id still reported; published/historical group labels.
  - `bun run test:unit`: **621 pass / 0 fail** (616 before; +5 new), exit 0.
  - New E2E, `playwright test tests/e2e/explore.spec.ts -g "R06"` (against the root artifact server): **13 passed / 0 failed**, exit 0.
    - `Explore - responsive document width (R06)` ×5 widths (320, 360, 390, 768, 1440): each test walks default / long-error / list / map / table and asserts `documentElement.scrollWidth <= innerWidth + 1`.
    - `results start within two viewport heights with advanced controls closed` (390×844: closed disclosure, `#explorer-results` top ≤ 1688).
    - `the summary names the active property, period and sample rule` (exact text, then follows a selection change).
    - `the disclosure is keyboard operable and never resets a selection` (Enter opens; choosing `period=whole` keeps it open and in the URL; collapse/re-open keeps the checked radio).
    - `the jump link focuses the results region` (`#explorer-results` hash and `toBeFocused`).
    - `the table scrolls locally and the region is keyboard reachable` (320 px: `overflow-x: auto`, region `scrollWidth > clientWidth`, ArrowRight scrolls it, document width still ≤ 321).
    - `the generation id is wrapped in full, never truncated or clipped` (`overflow-wrap: anywhere`, `scrollWidth ≤ clientWidth + 1`, no ellipsis, full 64-char text).
    - `a long error path wraps inside the message` (real 96-char asset path through the pack loader, 320 px).
    - `Explore - filters reachable at zoom (R06)` at 640×900 (200 % of 1280): document fits, primary choices visible, both group legends and every radio labelled.
  - `playwright test tests/e2e/explore.spec.ts tests/e2e/explorer-map.spec.ts`: **38 passed / 0 failed**.
  - `bun run astro check`: **0 errors / 0 warnings / 18 hints**, exit 0. Hint count matches R03–R05 (the historical 22 in `AGENTS.md` was already reconciled downward); the touched files add none.
  - Baseline failures observed during the slice: my first R06 run failed once on my own too-narrow group-legend regex (fixed in the test); the moved table provenance broke `explorer-map.spec.ts` and the disclosure hid the period radio in `pages-base.spec.ts` — both are R06-introduced integration effects, fixed by updating those two assertions, not by weakening a gate.

- **Root/Pages/browser evidence:** all servers were started by this work and stopped afterwards (verified: no `serve-dist`/`serve-pages-base`/`astro` process and nothing listening on 4321 or 4402).
  - `bun install --frozen-lockfile` → exit 0, "no changes"; `app/bun.lock` unchanged.
  - `bun run build` (root) → exit 0, 235 pages; `app/public/data/catalog.jsonl.gz` unchanged (no diff before or after; nothing to restore).
  - Root suite against `bun run preview` (`scripts/serve-dist.mjs`, **no request interception** for the R06 tests except the deliberate long-error route): **298 passed / 13 skipped / 0 failed**, exit 0. `tests/e2e/explore.spec.ts` and `tests/e2e/explorer-map.spec.ts` were re-run after the final source state: 38 passed.
  - `bun run build:pages` → exit 0; Pages suite (`PAGES_ORIGIN=http://127.0.0.1:4402`, `PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages'`): **10 passed / 0 failed**, exit 0.
  - `git diff --check` → exit 0 (no whitespace errors, no stray files; `app/test-results/` and `app/playwright-report/` are gitignored).
  - Browser measurements for the report used an isolated `pi-browser` session against the artifact server; screenshots are local evidence only, not durable release evidence, and live in `/tmp/r06-shots/` (outside the repository): `final-390-collapsed-viewport.png`, `final-390-collapsed-full.png`, `final-390-expanded-full.png`, `final-{default,list,map,table,long-error}-{320,360,390,768,1440}[-full].png` (25 states), and the before set under the same names prefixed `before-`.

**Before / after document scroll width (CSS px; `<= viewport + 1` required).** Root production artifact, real browser, `document.documentElement.scrollWidth`:

| Viewport | State | Before | After | Viewport | Overflow before → after |
| --- | --- | --- | --- | --- | --- |
| 320 | default / list / table | 477 | 320 | 320 | +157 → 0 |
| 320 | long-error | 320 | 320 | 320 | 0 → 0 |
| 320 | map | 494 | 320 | 320 | +174 → 0 |
| 360 | default / list / table | 477 | 360 | 360 | +117 → 0 |
| 360 | long-error | 360 | 360 | 360 | 0 → 0 |
| 360 | map | 494 | 360 | 360 | +134 → 0 |
| 390 | default / list / table | 477 | 390 | 390 | +87 → 0 |
| 390 | long-error | 390 | 390 | 390 | 0 → 0 |
| 390 | map | 494 | 390 | 390 | +104 → 0 |
| 768 | all five states | 768 | 768 | 768 | 0 → 0 |
| 1440 | all five states | 1440 | 1440 | 1440 | 0 → 0 |

**First-results position (top of `#explorer-view-panel`, document coordinates), advanced controls closed:**

| Viewport | Before | After | Requirement |
| --- | --- | --- | --- |
| 390×844 | **2176** | **1332** | ≤ 1688 (two viewport heights) |
| 360×740 | 2236 | 1380 | — |
| 320×640 | 2360 | 1464 | — |
| 768×1024 | 1802 | 1006 | — |
| 1440×900 | 593 | 593 | desktop unchanged |

The desktop column (1440) is identical before and after: the disclosure is open by default at `lg`, the jump link is hidden, and the two-column rail is unchanged.

- **Asset/ledger/hash impacts:** none. `app/public/data/catalog.jsonl.gz`, `app/bun.lock` and every `public/data` asset are unchanged (`git status` clean for all three); `public/data/README.md` carries a pre-existing R04 diff that was not touched. No data refresh, no regeneration, no ledger/edition/hash edits, no dependency added.

- **Review:** final verdict **approve with notes**. No critical or should-fix findings; the reviewer suggested broader zoom coverage for non-settings controls, noted as a non-blocking enhancement. Open limitations:
  - No formal UX/a11y sign-off and no WCAG audit — the acceptance evidence is the measured layout and the automated keyboard/width assertions only.
  - `PublishedWindowsPanel` still abbreviates the generation to 12 characters without an ellipsis; the full id is disclosed in the exploration footer, so provenance is not lost, but the abbreviation itself is unchanged (separate surface, not required by R06).
  - The disclosure's initial open/closed state is read once at mount from `matchMedia("(min-width: 1024px)")`; resizing across `lg` does not re-open or re-close it. The island is `client:only`, so no-JS visitors only get the page's `<noscript>` explanation, which is unchanged and still describes the data assets.
  - `document` width was measured in Chromium only (the project's single Playwright project).
  - The table remains 36 rem wide and scrolls locally below ~640 px; that is allowed by the acceptance criteria but a reader on a 320 px screen must scroll the region to see Median PSF and Transactions.

- **Next pickup:** orchestrator/spec-tracker update for R06 after required review of this diff (the tracker row is intentionally **not** edited here), then R09 — context and independent data sources (F16–F18) — which owns `app/src/utils/area-links.ts` and the fieldnote navigation/loaders this slice deliberately left untouched.
