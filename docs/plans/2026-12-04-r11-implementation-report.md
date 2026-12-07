# R11 — Accessible regression journeys — 2026-12-04

- **Slice / F IDs:** R11 (F19) · **Status:** complete locally, including the mandatory-review follow-up (one critical focus gap and one should-fix fixed — see **Review disposition**). Two documented pre-existing shortfalls remain unfixed by design (see **Limitations** and **Findings**). One minimal source fix was made and disclosed below. No commit, deploy, data refresh, asset/ledger edit or tracker update.
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a` (HEAD unchanged; no commits). `git diff --stat` before any R11 edit: **53 files changed, 6152 insertions(+), 884 deletions(-)** — the completed R01–R10 diffs — plus the untracked R01–R10 reports and programme planning documents. None of that was reverted, overwritten or extended outside the two R11 file sets listed under **Changed files**. After R11: 53 files changed, 6307 insertions(+), 886 deletions(-). The delta over the baseline (`+155 / −2`) is exactly this slice: the `AreaHistoryPanel.tsx` focus fix plus the two additive Pages journeys (the new spec is untracked and therefore not in `git diff --stat`).
- **Reproduction:** the work order's journey list was audited against the existing suite before writing anything; the inventory and the reproduced gaps are in **Reproduction and inventory** below.
- **Decisions:** see **Decisions**.
- **Changed files:** see **Changed files** · **Invariants preserved:** R01 scope guards and withheld quantities; R02 publication graph (untouched); R03 raw-byte serving (untouched); R04 manifest parity and verified-v2 operation (the history panel still verifies manifest then payload); R05 last-verified state semantics (identity-keyed reset, retained rows on refresh failure, one attempt per panel); R06 mobile layout/provenance; R07 chart-column withholding; R08/R09/R10 (untouched). No data, asset, edition, ledger, hash or workflow was edited.
- **Tests:** see **Tests**.
- **Root/Pages/browser evidence:** see **Root/Pages/browser evidence**.
- **Asset/ledger/hash impacts:** **none** — `app/public/data/catalog.jsonl.gz` and `app/bun.lock` are byte-identical to the pre-slice tree; `git status --porcelain app/public/data` lists only the pre-existing R01–R09 `README.md` diff. No approvals beyond the standing no-data-refresh/no-deploy boundary were needed.
- **Review:** final verdict **approve**. The initial critical empty-history focus gap and should-fix catalog Tab-reachability concern were fixed, regression-covered and confirmed by re-review (see **Review disposition**).
- **Next pickup:** see **Next pickup**.

## Reproduction and inventory

Baseline gates (all before the R11 edit, `PATH="$HOME/.bun/bin:$PATH"`, bun **1.2.23**):

| Command | Result |
| --- | --- |
| `bun install --frozen-lockfile` | 643 installs / 682 packages, **no changes**; `app/bun.lock` unchanged |
| `bun run test:unit` | **669 pass / 0 fail** |
| `bun run astro check` | **0 errors / 0 warnings / 18 hints** |
| `bun run build` (root, v2) | **235 pages**, exit 0; catalog and lockfile unchanged |
| `PLAYWRIGHT_SERVER_COMMAND='bun run preview' … bunx playwright test tests/e2e/integration.spec.ts tests/e2e/explorer-map.spec.ts tests/e2e/dashboard/leaderboard.spec.ts` | **38 passed** |

Existing F19-relevant coverage found (consolidated, not duplicated): explorer list/map/table presentation and the map shape link (`explore.spec.ts`, `explorer-map.spec.ts`), R09 fieldnote round trip, R05 history states and retry (`areas.spec.ts`), research-map keyboard select/pressed state (`research/map.spec.ts`), tool tab arrow/Home/End pattern (`research/tools.spec.ts`), leaderboard **first-row** keyboard select and segment table keyboard select (`dashboard/leaderboard.spec.ts`, `research/segments.spec.ts` — the segment test already uses a non-first row), catalog search/sort keyboard (`catalog.spec.ts`), article disclosures open + table keyboard scroll (`analytics/layout-budget.spec.ts`), three dialogs open/Tab-trap/Escape/restore and the mobile drawer (`integration.spec.ts`), Pages drawer and pointer round trip (`pages-base.spec.ts`).

Journey gaps reproduced or measured against the built artifact before writing the spec:

- **Explorer view tabs** — `role="tab"` with roving `tabindex` and Arrow/Home/End handling exists (`ExplorerView.tsx:293–350`) but **no E2E walked it**. Measured in the browser: ArrowRight List→Map, ArrowRight Map→Table, Home→List, focus retained on the tab, `aria-selected`/`tabindex` follow, panel `aria-labelledby` follows. Now covered.
- **Explorer list row → fieldnote → return**, keyboard only — the round trip was only pointer-driven (R09). Measured: Tab order reaches rows; Enter navigates; a document load resets focus to `<body>` and the **skip link is the first stop**; the return link hands the selection back. Now covered.
- **Explorer map alternative selection** — shape links were asserted focusable but never activated by keyboard. Measured: Enter on the Ang Mo Kio shape reaches `/areas/ang-mo-kio?...&view=map`, the return link restores the map tab. Now covered.
- **Fieldnote history** — the initial load's trigger (`[data-history-load]`) is **removed** on success *and* on failure, so focus fell to `<body>`; the initial failure block had **no live region**. Reproduced in the browser at `dc987d9` (`document.activeElement` = `BODY#` after the error, `role` inventory of the panel empty for the new error). See **Decisions** for the fix.
- **Tools switching** — the desktop tab pattern was covered; the **narrow native select** (`#tool-select`, `ArrowDown`) was not. Measured working, focus retained. Now covered.
- **Non-first-row selection** — the segment table already used row 2; the leaderboard only ever selected row 1. Measured: row 3's `Select …` button sets its own `?area=` and keeps focus. Now covered for both surfaces (row 3 / row 3).
- **Catalog dialogs** — **there is no dialog layer to cover**: 0 `[role="dialog"]`, 0 `<details>` on `/catalog`, `/catalog/{bronze,silver,gold,platinum}` and dataset routes; the interactive surfaces are the search inputs, sortable headers, links and the React Flow graph. The spec covers the real surfaces and the dialog contract it *does* have (leaderboard metric guide, under the shared `useModalDialog` stack). Documented rather than invented.
- **Article table disclosures** — open + revealed-table keyboard scroll were covered; **close** (Enter again, Space), the hidden body and focus retention on `summary` were not. Now covered.
- **Dialogs** — open/Tab-trap/Escape/restore covered; **Shift+Tab backwards wrap**, and the *closed* overlay leaving no background focus, were not. Now covered for the leaderboard guide (the segment guide and mobile sheet stay covered by `integration.spec.ts`).
- **Responsive/zoom** — measured document overflow for ten routes at 320/390/640/768. `390` (R06 breakpoint), `640` (200% zoom of 1280) and `768` pass on every route. **320 fails on `/` (+31px) and `/research/map` (+49px)** — see **Findings**.
- **Long text** — the generation id and long error path were covered (R06); an 80-character unbroken `?search=` token was not. Measured wrapping, now covered.
- **Contrast** — no existing coverage. Measured all visible text on eight journey routes (`/`, `/explore` list and table, fieldnote, tools, research map, Compare Areas, findings): **no failure below 3.0:1 large / 4.5:1 normal**, focus ring `hsl(--ring)` #006B65 ≥ 2px against the page background. **The catalog fails** — see **Findings**. Now covered for the passing surfaces.
- **Loading/error states** — the history loading `role="status"`, the new initial-failure `role="alert"`, and the refresh-failure `role="alert"` are now asserted with a deterministic gate (no timing race).
- **Verified-but-empty history (found in review, not in the first inventory).** A *valid* response that carries no series for the area rendered only a paragraph: the initial-load hand-off targeted a table region that does not exist in that branch, so focus fell to `<body>` again. Reproduced with a re-pinned fixture manifest that verifies (`identity.roles` + `generatedAt`-free generation recomputed, payload self-consistent) and confirmed the product rejects an inconsistent payload (`geographies.areaCount disagrees with the declared series`) before the fix. Now covered: the empty branch is a named focusable region and receives the hand-off.

## Decisions

1. **One new journey spec, no duplicate suites.** `app/tests/e2e/a11y-journeys.spec.ts` covers only what the inventory above shows is *not* already covered; it does not restate per-slice functional assertions, and it references the existing tests that own them. Existing tests were not weakened or deleted. The only edit to an existing spec is **additive** (`pages-base.spec.ts`: two prefixed keyboards journeys).
2. **Keyboard, not `focus()`.** Journeys walk the real tab order (`tabUntil`) except where a control is deliberately focused first (as the existing map/tools specs already do); at least one case per surface presses the real activation key (Enter/Space/Arrow).
3. **One minimal, disclosed source fix** in `AreaHistoryPanel.tsx` (an R05 surface), because it is the exact control the work order names ("fieldnote … history retry") and the panel's own module contract already promised *"Status and errors are announced in live regions … so focus is never removed from the control the reader used"* — on the initial load that contract was false. The fix:
   - records that a load started from `idle` (the load button) or `error` (its Retry), i.e. from a control that disappears;
   - hands focus to the revealed **named, scrollable table region** (`role="region"`, `aria-label="Monthly history table for <area>"`, `tabIndex=0`, focus-visible ring) on success, or to the **Retry** control on failure, whose notice is now a live `role="alert"`;
   - uses the **same hand-off for a verified response with no rows**: the empty branch is now a named, focusable region (`role="region"`, `aria-label="Monthly history for <area>: no monthly series published"`, `tabIndex=0`, focus-visible ring, `data-history-empty` + `data-history-region`) instead of a bare paragraph, so no success path — table or empty — drops focus to the body;
   - leaves re-verification exactly as designed: the failure notice is announced and the control the reader used keeps focus (asserted, and the pre-existing R05 test still passes).
   No state-machine, identity, retention, ordering or data semantics changed; the table's content and provenance are untouched.
4. **No automated accessibility dependency.** `app/package.json` gains nothing; there is no axe/pa11y/lighthouse dependency and none was requested — the programme has no approved dependency addition, so contrast and keyboard properties are checked with existing Playwright/ARIA APIs and computed styles, plus manual browser checks.
5. **Known shortfalls are excluded by name, never by a loosened threshold.** The 320px matrix skips `/` and `/research/map` in a named set with a comment, and the contrast matrix omits `/catalog*`; both are measured and reported below. Everything else runs the real assertion at full strength.
6. **Catalog reachability is proved by Tab, not `focus()`.** The review's should-fix was correct: focusing the sort control and the dataset link by script proved nothing about reachability. Both are now reached by walking the tab order (`tabUntil(page, "th button", …)` from the schema search field, and from the dataset search field to the `unified_dataset` link), and the assertion is that the walked-to element *is* the focused one. No `.focus()` fallback remains in the catalog test.
7. **640px is a viewport proxy, not a zoom test.** It reproduces the stacked layout a 200%-zoomed 1280px window gets, but no actual zoom change, per-tab zoom or OS magnification is exercised; the report and the spec now say so instead of claiming zoom coverage.
8. **Not touched:** R01–R10 source except the disclosed `AreaHistoryPanel.tsx` fix; workflows, serving scripts, loaders, assets, editions, ledgers, hashes, `catalog.jsonl.gz`, `bun.lock`; the specification tracker.

## Changed files

- `app/src/components/areas/AreaHistoryPanel.tsx` — initial-load/Retry focus hand-off, live `alert` on initial failure, focusable named monthly-history table region **and the same for a verified-empty response**, `RefObject` import, docstring for the new rule. No R05 state/identity/retention semantics changed.
- `app/tests/e2e/a11y-journeys.spec.ts` *(new, 18 tests)* — explorer tabs, row→fieldnote→return, map alternative, history load/failure/retry/re-verify, **verified-empty history**, narrow tools select, non-first-row leaderboard and segment selection, catalog keyboard surfaces (both reached by Tab) and the dialog Escape/restore/closed-overlay contract, article disclosure open/close, 320/390/640/768 reflow, long unbroken token, rendered-text contrast and focus-ring contrast.
- `app/tests/e2e/pages-base.spec.ts` — **additive**: "Pages base path - keyboard journeys (R11)" suite (2 tests) for the prefixed explorer tabs + fieldnote round trip and the prefixed dialog Escape/restore. The round-trip test now waits for the hydrated return link before reading it (the static fieldnote renders the build-time default link), matching the existing R09 round trip rather than asserting a pre-hydration `href`.

## Tests

All commands from `app/` with `PATH="$HOME/.bun/bin:$PATH"` (bun 1.2.23), root artifact = `bun run build` + `bun run preview`, Pages artifact = `bun run build:pages` + `bun run serve:pages`; **every command below exited 0**.

| Command | Result |
| --- | --- |
| `bun run test:unit` (after the review fixes) | **669 pass / 0 fail**, 43 files |
| `bun run astro check` (after the review fixes) | **0 errors / 0 warnings / 18 hints** (251 files; no new hint in a touched file) |
| `bun run build` | **235 pages**, exit 0 |
| `bunx playwright test tests/e2e/a11y-journeys.spec.ts` (preview) | **18 passed / 0 failed / 0 skipped** |
| `bunx playwright test tests/e2e/areas.spec.ts tests/e2e/catalog.spec.ts` (preview) | **33 passed / 0 failed** (the history and catalog specs the review touches) |
| `bunx playwright test` (full root suite, preview) | **327 passed / 16 skipped / 0 failed**, exit 0 |
| `bun run build:pages` | **235 pages**, exit 0 |
| `PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages' … bunx playwright test tests/e2e/pages-base.spec.ts tests/e2e/artifact-delivery.spec.ts tests/e2e/nav-current.spec.ts` (Pages mount) | **27 passed / 0 failed** (25 before this slice; +2 R11 journeys) |
| `git diff --check` | clean |

**Build-order trap observed and recorded:** a root run started directly after `bun run build:pages` fails wholesale (232 failures, every page 404) because `build:pages` overwrites `dist` with the prefixed artifact. The recorded root numbers come from a **root `bun run build` immediately before** the root suite; run the two artifacts strictly in that order (root build → root suite → Pages build → Pages suite).

The 16 root skips are the existing `PAGES_ORIGIN`/`DEPLOYED_ORIGIN`-gated specs, unchanged by this slice.

Test-side failures observed and fixed during the slice (not product issues, recorded for honesty): a delayed `route.continue()` raced `unroute` ("Route is already handled") — replaced with an explicit gate promise; the catalog dataset link was looked up by DAG-style label before the `client:visible` table had hydrated — now scrolled into view, hydration awaited and located by href; the `tabUntil` predicate used `:has-text()`, which is not a CSS selector for `element.matches` — replaced with `th button`; the empty-history fixture initially failed verification for two real reasons (the client cross-checks `identity.roles[role]` against the asset hash, and the payload must declare a consistent `geographies.areaCount`) — the fixture now recomputes the generation identity it changes and keeps the payload self-consistent; and the Pages round-trip assertion read the pre-hydration return link — it now waits for the hydrated `from=explore` href like the R09 round trip.

## Root/Pages/browser evidence

- Manual browser sessions used the repository Playwright skill's isolated `pi-browser` session against the built artifact (`node scripts/serve-dist.mjs`, port 4321) and were closed; the server was stopped (`ss -lnt` shows 4321/4402 free).
- Measured there and encoded as tests: explorer tab-order walk (skip link → nav → period radios → kind radio → advanced summary → reset → List tab → sort → direction → search → sample rule → results group → row links); tab pattern; row → fieldnote focus reset + skip link; map shape Enter + return; history success/failure/retry/refresh focus and announcements; narrow tool select; leaderboard row 3; segment row 3; dialog Shift+Tab wrap + Escape restore + no closed-overlay focus; article disclosure Enter/Space open-close with focus on `summary`; widths 320/390/640/768; rendered-text and focus-ring contrast.
- Local temporary screenshots (not durable release evidence, not committed): `/tmp/r11-catalog.png`, `/tmp/r11-catalog-desktop.png`, `/tmp/r11-catalog-graph.png`, `/tmp/r11-home320.png`. Playwright `test-results/` holds only the two transient failures above; both re-ran green.
- **Interception disclosed:** intentional fixtures only — the history payload gate (`**/area-monthly-hdb.json.gz`), the history payload abort (same glob, then unrouted), and `**/data/dashboard-release-v2.json` → 503. Every explorer/map/fieldnote/tools/leaderboard/segment/catalog/article navigation and payload is fetched as real bytes from the built artifact; nothing else is intercepted. No live host or production origin was contacted.

## Review disposition

**Mandatory review returned 2026-12-04: one critical, one should-fix; both fixed here, re-review required.**

| Review finding | Disposition |
| --- | --- |
| **Critical** — `AreaHistoryPanel.tsx` (`HistoryTable` empty branch): a valid response with no rows rendered only a paragraph, so the initial-load hand-off (`:298–303` before the fix) had no target and focus fell to the body. | **Fixed.** The empty branch is now a focusable, named region (`role="region"`, `aria-label="Monthly history for <area>: no monthly series published"`, `tabIndex=0`, focus-visible ring, `data-history-empty` + `data-history-region`); the success hand-off targets one `resultRegionRef` set by both verified branches. New E2E `a verified empty history response lands focus on its own named region` builds a **verifiable** fixture (payload with one series removed, re-pinned in the manifest asset entry *and* the generation identity's role hash, generation recomputed with the same canonical form, `geographies.areaCount` kept consistent) and asserts the region is visible, focused, in the tab order, with no table and no error. No R05 identity/state/retention semantics changed. |
| **Should-fix** — `a11y-journeys.spec.ts` catalog test called `.focus()` on the sort control and the dataset link, which proves nothing about tab reachability; the 640px check was labelled as browser zoom. | **Fixed.** Both controls are now reached by walking the tab order (`tabUntil(page, "th button", …)` from the schema search field; Tab from the dataset search field to the `unified_dataset` link) and the assertion is that the walked-to element is focused — no `.focus()` fallback remains in that test. The 640px case is now described as a **viewport proxy** for a 200% zoomed 1280px window (not an actual zoom change) in both the spec comment and this report. |

Post-fix re-verification (all exit 0): `bun run test:unit` **669 pass / 0 fail**; `bun run astro check` **0 errors / 0 warnings / 18 hints**; `bun run build` **235 pages**; `bunx playwright test tests/e2e/a11y-journeys.spec.ts` **18 passed**; `bunx playwright test tests/e2e/areas.spec.ts tests/e2e/catalog.spec.ts` **33 passed**; full root suite **327 passed / 16 skipped / 0 failed**; `bun run build:pages` **235 pages**; Pages E2E **27 passed**. Ports 4321/4402 are free afterwards; no server was left running.

> **Follow-up (2026-12-04):** Findings 1 and 2 below were fixed under R13 open approval #4 — light-theme catalog palette and 320 px reflow. Before/after measurements, changed files and limitations are in [the R11 follow-ups report](2026-12-04-r11-followups-report.md). This historical report keeps its original measurements as history.

## Findings (pre-existing; measured, not fixed by this slice)

1. **Catalog contrast below AA — `/catalog`, layer and dataset routes.** Measured with the same relative-luminance formula the spec now uses:
   - layer-card headings `text-amber-300` / `text-slate-300` / `text-yellow-300` / `text-purple-300` on their translucent tints: **1.31:1, 1.25:1, 1.41:1, 1.10:1** (`src/pages/catalog/index.astro` layer cards);
   - artifact-status badges `bg-green-900/20 text-green-400 border-green-700` ("available"): **1.57:1** (`src/components/catalog/DatasetTable.tsx:111`, duplicated in `src/components/catalog/DatasetHeader.astro:13`; the `Pydantic` badge at `DatasetTable.tsx:99` uses the same palette);
   - lineage-graph node labels: inline `color: "#e2e8f0"` on a `${color}25` tint → **1.01:1** (`src/components/catalog/DagGraph.tsx` `CatalogNode`), i.e. effectively invisible on the light theme, and the graph's edge density makes the labels illegible even where the ratio is acceptable.
   These are dark-theme leftovers on a light-only site (`cross-page.spec.ts` pins light-only). The fix is a palette decision across three components (including a new gold/amber text token that reaches 4.5:1), so it is **not** made here; it needs a design decision and a bounded follow-up.
2. **320px reflow — `/` (+31px) and `/research/map` (+49px).** WCAG 1.4.10 reflow width. Offenders measured in the browser: on `/` the Overview composition controls (`flex space-x-1` segmented groups, ~262px wide in a 320px column) and donut labels (`<g>`/`<text>` extending to x≈387); on `/research/map` the metric/period/type control rows (`flex flex-wrap items-center gap-4`, 336px), the area `<select class="max-w-[16rem] …">` (252px + label gap) and the Spatial `<details>` (324px). Not fixed: the research-map controls are R01's surface and any layout change there needs its own reviewed slice; `/` is unowned by this programme.
3. **Fieldnote history (fixed here).** Initial load success/failure removed the focused control and fell back to `<body>`, and the initial failure was not announced. Fixed and regression-covered as described in **Decisions**; listed here so the pre-existing state is on the record.

## Manual contrast / keyboard findings summary

- Passing at AA with the measured algorithm: all visible text on `/`, `/explore` (list, map, table), `/areas/punggol`, `/research/tools`, `/research/map`, `/dashboard/leaderboard`, `/analytics/findings`; focus rings are 2px `hsl(--ring)` (#006B65) at ≥3:1 on the page background, and the focused map shape thickens its stroke to 3.
- Failing at AA: the catalog surfaces in Finding 1 (detail with file:line above).
- Keyboard contract verified end to end: skip link first, roving explorer tabs, native `<details>`/`<summary>` disclosures, the shared `useModalDialog` stack (focus in, Tab and Shift+Tab trap, Escape closes the top dialog, focus restored to the trigger, nothing left focused in the closed overlay), closed mobile drawer `inert`, 320/390/640/768 reflow except Finding 2.

## Limitations (explicit)

1. **This is not a WCAG certification.** It is regression evidence for the journeys F19 names, measured in Chromium at the listed viewports with real key presses and computed styles. No screen-reader (NVDA/JAWS/VoiceOver/TalkBack), no forced-colors/high-contrast mode, no reduced-motion, no Firefox/WebKit, no PDF or print pass, and no automated accessibility engine was run.
2. **No new dependency, by design.** An axe-style engine would broaden the rule set; adding one needs §6 approval. Manual contrast covers rendered text, not every non-text indicator (map legend swatch boundaries, chart series colours are only partly covered).
3. **Findings 1 and 2 remain open** with the file:line evidence above; the catalog and the two 320px routes are excluded from the automated matrices by name so the exclusion is visible.
3a. **The verified-empty history journey uses an intentional fixture.** The shipped release publishes a series for every area route, so the empty branch is unreachable with the published assets alone; the test serves a manifest that genuinely verifies but publishes one fewer series. That fixture is disclosed here and in the spec comment, and it exercises the real verify → render path (no component mocking).
4. **Nested dialog stack is not exercised through the UI.** No reachable path opens two dialogs at once (the mobile filter sheet's Tab trap prevents reaching the metric guide), so the stack's top-only Escape/restore behaviour is covered by the hook's implementation and the single-dialog journeys, not by a two-dialog E2E. `app/tests/unit` has no React/DOM harness.
5. **Focus after a full document navigation is the browser default** (`<body>`), asserted as such with the skip link as the first stop; in-page state changes keep focus on the invoked control. No SPA-style focus restoration was invented.
6. **Dev-mode (`bun run test:e2e`) was not run**; all browser evidence is against the built root and Pages artifacts, which is what publication serves. R03's pre-existing dev-mode failures stay outside this slice.
7. **Python/pipeline gates were not re-run** (no Python source, schema, workflow or serving script changed); `ruff`/`mypy`/`pyright` and the evidence checks (`verify_reporting_baseline.py --assets`, `check_ledger_citations.py`) do not apply to a test-only plus one-component change with no asset, ledger or hash impact.

## Next pickup

1. Re-review the follow-up diff (the only changes since the first review are the empty-state region in `AreaHistoryPanel.tsx`, the empty-history E2E case, the Tab-walk correction in the catalog test and the hydration wait in the Pages round trip). Confirm R05 semantics are intact and the two pre-existing findings are accepted as documented, not R11 regressions.
2. Then update the specification tracker row R11 only (orchestrator), leaving R12/R13 pending.
3. Two bounded follow-ups are now evidenced and ready to be authorised as their own slices: (a) a light-theme catalog palette for `DatasetTable`/`DatasetHeader`/`DagGraph` reaching 4.5:1 (and a legibility fix for the lineage graph); (b) 320px reflow for `/research/map` controls (R01 surface) and the Overview composition controls. Neither may be folded into R11 silently.
