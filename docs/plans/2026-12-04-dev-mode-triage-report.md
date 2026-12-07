# Dev-mode E2E triage — R13 approval #6 / shortfall #1 — 2026-12-04

- **Slice / F IDs:** R13 approval #6 (triage of the dev-mode failures first recorded under R03/F03); resolves R13 acceptance-matrix shortfall #1 · **Status:** complete locally — dev suite green, no product change
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a`; working tree carries all R01–R13 work plus approved R08/R10d/R11 follow-ups/R12 batches. Pre-existing at pickup: 68 tracked files modified (7,032 insertions) including `app/public/data/README.md`, plus untracked R01–R13 sources, tests and reports. None reverted or overwritten; `app/public/data/catalog.jsonl.gz` and `app/bun.lock` are unmodified before and after.
- **Reproduction:** `bun run test:e2e` (exact npm script, `astro dev` web server) — **322 passed / 7 failed / 16 skipped** on the first run, **322 / 8 / 16** on the second and on a serial `--workers=1` re-run. Membership rotated between runs (see §2).
- **Decisions:** two bounded **test-only** fixes; no product, workflow, asset or dependency change. No interception added; no assertion relaxed.
- **Changed files:** 1 new helper + 9 spec files (listed in §4).
- **Tests:** dev suite **329 passed / 0 failed / 16 skipped**; built-artifact root suite 329 passed; Pages suite 27 passed; unit 669 passed; astro check 0/0/18; `git diff --check` and docs layout clean.
- **Root/Pages/browser evidence:** §6. **Asset/ledger/hash impacts:** none. **Review:** approved — required review obtained and recorded as R13 approval #6 in the [acceptance matrix](2026-12-04-r13-acceptance-matrix.md).
- **Next pickup:** none under approval #6; R13 records dev mode as green-with-caveats.

## 1. What was reproduced

Command (from `app/`, Bun 1.2.23 via `PATH="$HOME/.bun/bin:$PATH"`), i.e. the advertised script with its default `npm run dev -- --host 127.0.0.1` web server:

```bash
PLAYWRIGHT_HTML_OPEN=never bun run test:e2e
```

| Run                              | Passed  | Failed | Skipped | Exit  |
| -------------------------------- | ------- | ------ | ------- | ----- |
| 1 (cold server, default workers) | 322     | **7**  | 16      | 1     |
| 2 (cold server, default workers) | 322     | **8**  | 16      | 1     |
| 3 (cold server, `--workers=1`)   | 322     | **8**  | 16      | 1     |
| after fixes (default workers)    | **329** | **0**  | 16      | **0** |

Nine distinct tests failed across the three baseline runs; which seven or eight failed in any single run varied (`analytics/archive.spec.ts:16` failed only in run 1; `analytics/index.spec.ts:63` and `integration.spec.ts:88` failed in runs 2–3). That rotation is itself diagnostic: the failures are not deterministic product defects.

The seven tests that failed in run 1 **all pass against the built artifact** before any fix:

```bash
PLAYWRIGHT_SERVER_COMMAND='bun run preview' PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' \
  bunx playwright test <the seven run-1 locations> --workers=1     # 7 passed, exit 0
```

The remaining two (`analytics/index.spec.ts:63`, `integration.spec.ts:88`) passed in dev run 1 and failed only in runs 2–3; after the fixes the complete built-artifact root suite is 0-failed (§5), which covers them.

## 2. Classification

| #   | Test                                | Observed error (dev)                                                                     | Class                      | Product defect? |
| --- | ----------------------------------- | ---------------------------------------------------------------------------------------- | -------------------------- | --------------- |
| 1   | `analytics/archive.spec.ts:16`      | `locator('h1')` count **4**, expected 1                                                  | A — dev-toolbar shadow DOM | No              |
| 2   | `explore.spec.ts:329`               | `getByText(/map_metrics\./)` count **1**, expected 0                                     | A — dev-toolbar shadow DOM | No              |
| 3   | `explore.spec.ts:1006` (R09)        | same `map_metrics.` match                                                                | A — dev-toolbar shadow DOM | No              |
| 4   | `research/map.spec.ts:53`           | `input[type=checkbox]` count **11**, expected 9                                          | A — dev-toolbar shadow DOM | No              |
| 5   | `research/map.spec.ts:525` (narrow) | same checkbox count 11                                                                   | A — dev-toolbar shadow DOM | No              |
| 6   | `dashboard-overview.spec.ts:167`    | scope note stays `All history …` after clicking "2025"                                   | B — hydration race         | No              |
| 7   | `analytics/index.spec.ts:63`        | `1 of 15 studies match` never appears after typing                                       | B — hydration race         | No              |
| 8   | `a11y-journeys.spec.ts:635` (R11)   | `getByRole("dialog", {name: /Metric Definitions/})` not found after Enter on the trigger | B — hydration race         | No              |
| 9   | `integration.spec.ts:88`            | same missing dialog                                                                      | B — hydration race         | No              |

All nine are **test-assumption / dev-server characteristics**, not product defects and not caused by R01–R13 source changes (they reproduce against those changes and vanish against the built artifact produced from the same source).

### Class A — Playwright CSS locators pierce the Astro dev toolbar's open shadow root

Evidence (`/research/map`, 1440×1000, after hydration), measured with a throwaway diagnostic spec that was deleted before the fix run:

| Route                                                  | `page.locator("h1")` | `document.querySelectorAll("h1")` | `page.locator('input[type=checkbox]')` | DOM checkboxes |
| ------------------------------------------------------ | -------------------- | --------------------------------- | -------------------------------------- | -------------- |
| `/`                                                    | 4                    | 1                                 | 2                                      | 0              |
| `/areas/tampines`                                      | 4                    | 1                                 | 2                                      | 0              |
| `/analytics/archive/2026/legacy-2026-11-12/mrt-impact` | 4                    | 1                                 | 2                                      | 0              |
| `/dashboard/`                                          | 1                    | 1                                 | 2                                      | 0              |
| `/dashboard/leaderboard`                               | 4                    | 1                                 | 7                                      | 5              |
| `/explore`                                             | 4                    | 1                                 | 2                                      | 0              |
| `/research/map`                                        | 4                    | 1                                 | **11**                                 | **9**          |

The page itself is correct in every case (`main h1` = 1, archive checkboxes = 9). The extras live in the toolbar: `document.querySelector("astro-dev-toolbar")` exists under `astro dev` only, and the offending text match resolved to a `<code>` element inside **`ASTRO-DEV-TOOLBAR-TOOLTIP`** holding the inspector JSON `{"mapMetricsUrl": "/data/map_metrics.json.gz", …}` — while `document.body.innerText.includes("map_metrics.")` was **false**. Playwright's CSS/text engines inherit into open shadow roots; `document.querySelectorAll` and the accessibility tree (which showed exactly nine checkboxes and one heading in the failure artifacts' `error-context.md`) do not.

Classification: **test assumption** (global locators standing in for "the page's" content), exposed by a **dev-server-only UI element**. The built artifact has no toolbar, which is why all five pass there.

### Class B — dev-mode island hydration races

`astro dev` serves an unbundled module graph, so islands attach far later than in the built bundle. Two direct measurements, both from the deleted diagnostic spec:

- **Dialog:** `View metric definitions` is server-rendered, so `toBeVisible()` passes immediately. Pressing Enter at that moment opens nothing (`{"exists": false}`); repeating the same sequence after hydration settles opens the dialog with `aria-labelledby="metric-help-title"` → `"Metric Definitions"`.
- **Overview:** clicking `2025` before hydration leaves `Scope: All history · All property types · 1,234,854 transactions`; after hydration the same click yields `Scope: 2025 complete year · … 78,799 transactions`.

The Astro island marker confirms the mechanism: `astro-island[ssr]` is present at document load and absent once hydration completes.

Classification: **dev-server limitation** (cold/unbundled hydration) surfaced as a **test-assumption** race. No product behaviour is wrong — the built artifact hydrates before the assertions matter.

## 3. Fix / defer decisions

Both classes were fixed, because both fixes are test-only, bounded, and make the assertions _more_ precise rather than weaker. Nothing needed a product change, so nothing was deferred on that ground.

**Class A — scope the five assertions to the page content (5 edits, 3 files).**

- `map.spec.ts:72` and `:531`: `page.locator('input[type="checkbox"]')` → `page.locator('input[id^="archive-layer-"]')`. This states the intended rule ("exactly the nine retained layer IDs") by id rather than by a document-wide count, and is viewport-independent.
- `archive.spec.ts:23` and `areas.spec.ts:30`: `page.locator("h1")` → `page.locator("main h1")` — one heading in the page content, which is what the assertion is about.
- `cross-page.spec.ts:175`: same scoping. This one passed in all three runs but measured 4 `h1`s on the same routes, so it was latently unstable; fixed with the same one-line change.
- `explore.spec.ts:352` and `:1029`: `page.getByText(/map_metrics\./)` → `page.locator("main").getByText(/map_metrics\./)` — the footer/legacy-citation rule applies to the page, not to the dev toolbar's inspector echo of data URLs.

**Class B — wait for hydration before interacting (new helper + 4 edits).**

- New `app/tests/e2e/utils/hydration.ts`: `waitForIslandsHydrated(page)` waits for `astro-island[ssr]:not([client="visible"])` to reach zero. `client:visible` islands are excluded deliberately — `/catalog/` mixes `client:load` and `client:visible`, and an all-islands wait hangs there (measured: the wait never resolved on `/catalog/`).
- Applied once per affected test, immediately after `page.goto(...)` and before the first interaction: `dashboard-overview.spec.ts:167`, `analytics/index.spec.ts` (`beforeEach`, covering the whole describe), `a11y-journeys.spec.ts:635`, `integration.spec.ts:88`.
- No assertion, timeout expectation or data expectation was changed. In the built artifact the wait resolves immediately.

Rejected alternatives: disabling the Astro dev toolbar via `devToolbar: { enabled: false }` (hides a real developer tool to satisfy global locators, and leaves the fragile locators in place); adding `waitForTimeout` sleeps (slow, and still racy); changing the product to expose readiness flags on every page (broad product change for a test-only problem — the leaderboard's existing `[data-interactive-ready="true"]` marker was noted as precedent but not needed).

## 4. Changed files

- `app/tests/e2e/utils/hydration.ts` — **new**; `waitForIslandsHydrated`.
- `app/tests/e2e/research/map.spec.ts` — checkbox counts scoped by `archive-layer-` id (2 sites).
- `app/tests/e2e/analytics/archive.spec.ts` — `h1` scoped to `main`.
- `app/tests/e2e/areas.spec.ts` — `h1` scoped to `main`.
- `app/tests/e2e/cross-page.spec.ts` — `h1` scoped to `main`.
- `app/tests/e2e/explore.spec.ts` — `map_metrics.` text scoped to `main` (2 sites).
- `app/tests/e2e/dashboard-overview.spec.ts` — hydration wait.
- `app/tests/e2e/analytics/index.spec.ts` — hydration wait in `beforeEach`.
- `app/tests/e2e/a11y-journeys.spec.ts` — hydration wait.
- `app/tests/e2e/integration.spec.ts` — hydration wait.

No product source, workflow, asset, data, ledger, hash or dependency was touched. The temporary diagnostic spec (`tests/e2e/tmp-diag.spec.ts`) used for the measurements was deleted; `git status` confirms it is not present.

## 5. Verification (exact commands, all from `app/` unless noted)

| Command                                                                                                                 | Result                                                                               |
| ----------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `bun run test:e2e` (before)                                                                                             | **exit 1 — 322 passed / 7 failed / 16 skipped**; second and serial runs 322 / 8 / 16 |
| `bun run test:e2e` (after)                                                                                              | **exit 0 — 329 passed / 0 failed / 16 skipped** (1.4 m)                              |
| `bun run build`                                                                                                         | exit 0 — 235 pages; no catalog drift                                                 |
| `PLAYWRIGHT_SERVER_COMMAND='bun run preview' … bunx playwright test`                                                    | **exit 0 — 329 passed / 16 skipped / 0 failed** (root, built artifact)               |
| `bun run build:pages`                                                                                                   | exit 0; `git status --porcelain app/public/data/catalog.jsonl.gz app/bun.lock` empty |
| Pages: `pages-base.spec.ts` + `artifact-delivery.spec.ts` + `nav-current.spec.ts` against `bun run serve:pages` on 4402 | **exit 0 — 27 passed**                                                               |
| `bun run test:unit`                                                                                                     | **exit 0 — 669 pass / 0 fail** (43 files)                                            |
| `bun run astro check`                                                                                                   | **exit 0 — 0 errors / 0 warnings / 18 hints** (unchanged)                            |
| `git diff --check` (repo root)                                                                                          | exit 0                                                                               |
| `uv run python scripts/tools/validate_docs_layout.py`                                                                   | exit 0 — "Validation passed with no findings"                                        |

Dev and built-artifact suites now report the **same** 329/0/16 counts, which is the check that the fixes removed a race rather than a real behaviour difference.

Servers/sessions: every dev/preview/Pages server was owned by a Playwright run or started by this worker and stopped; ports **4321 and 4402 are free** and no browser session was left open. All diagnostics ran in Playwright-owned headless sessions; no personal browser or credentials were used.

## 6. Root / Pages / browser evidence

Covered by the table above: dev 329 passed, built-artifact root 329 passed, Pages 27 passed. Interception: **none added** by this slice; the suite's existing intentional tamper/failure routes are unchanged. The browser-level measurements in §2 (shadow-root hit, `innerText` false, dialog before/after hydration, scope note before/after click, `astro-island[ssr]` lifecycle) came from Playwright diagnostics against `astro dev` on 127.0.0.1 only.

## 7. Limitations and what this does _not_ claim

1. **Dev mode is green but is still not release evidence.** The release-facing evidence remains the built-artifact root suite and the Pages suite; `bun run test:e2e` is a developer convenience that now passes honestly.
2. **Root cause is upstream, not fixed upstream.** Astro's dev toolbar existing in an open shadow root and `astro dev` hydrating late are both framework behaviours. The fixes scope locators and wait for hydration; they do not stop a _future_ global locator from being written. A lint/rule against document-wide `h1`/checkbox counts does not exist.
3. **The `client:visible` exclusion is a deliberate simplification.** If an island switches from `client:load` to `client:visible`, `waitForIslandsHydrated` will stop covering it and a new race could appear on that page.
4. **Failure-set instability across baseline runs was observed, not fully explained for every member.** The rotation is consistent with both mechanisms (toolbar apps register lazily; hydration timing varies), and all nine disappear under the fixes and were clean on the built artifact, but no per-run instrumentation was added to predict which seven or eight would fail on an arbitrary cold start.
5. **Not the R13 acceptance decision.** This report does not update the specification §8 tracker or the R13 acceptance matrix; that follows review.

## 8. Next pickup

Required review of this diff (10 files, test-only) was obtained and **approved**; it is recorded as R13 approval #6 in the [acceptance matrix](2026-12-04-r13-acceptance-matrix.md). R13 therefore records R03/F03's dev-mode caveat as **resolved-by-triage** — `bun run test:e2e` is green at 329/0/16 — while keeping the standing statement that the release evidence is the built-artifact and Pages suites. No further work is required under approval #6.
