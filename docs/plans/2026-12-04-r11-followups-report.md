# R11 follow-ups — catalog contrast and 320 px reflow — 2026-12-04

- **Slice / F IDs:** R11 follow-up (F19) · **Status:** complete locally; required review approved.
- **Owner approval:** R13 acceptance matrix **open approval #4** ("a light-theme catalog palette reaching 4.5:1 (and DAG label legibility), and 320 px reflow for `/research/map` controls and the Overview composition controls"). This report implements exactly those two bounded items and nothing else.
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a` (HEAD unchanged; no commits). `git diff --stat` before any edit: **59 files changed, 6869 insertions(+), 996 deletions(-)** — the completed R01–R13 work including the approved R08 strict gate and R10d policy — plus the untracked reports/planning documents (101 porcelain entries). None of it was reverted, overwritten or extended beyond the files listed under **Changed files**.
- **Scope boundary:** **no** R01–R10 source beyond the components named below, **no** assets/data/ledgers/hashes/workflows, **no** dependency added, **no** commit/deploy/data refresh, **no** specification-tracker edit (the orchestrator owns the tracker).
- **Companion documents:** [R11 implementation report](2026-12-04-r11-implementation-report.md) (Findings 1–2, which this report resolves) · [R13 acceptance matrix](2026-12-04-r13-acceptance-matrix.md) (approval #4) · [specification](2026-12-04-application-reliability-specification.md) §5 R11 / §6 / §7.

## Reproduction

Both shortfalls were reproduced at this baseline with the built artifact (`bun run build` + `node scripts/serve-dist.mjs`), measured in Chromium with the same WCAG relative-luminance formula the R11 spec uses, and screenshotted before the change (`/tmp/r11-before/catalog-index.png`, `/tmp/r11-before/catalog-platinum.png`; local temporary evidence, not durable release evidence).

**A. Catalog contrast (before).**

| Surface | Element | Before | Cause |
| --- | --- | --- | --- |
| Layer cards | `Bronze (Raw)` heading | **1.31:1** | `text-amber-300` on `bg-amber-950/30` |
| | `Silver (Cleaned)` heading | **1.25:1** | `text-slate-300` on `bg-slate-800/30` |
| | `Gold (Features)` heading | **1.41:1** | `text-yellow-300` on `bg-yellow-950/30` |
| | `Platinum (Unified)` heading | **1.10:1** | `text-purple-300` on `bg-purple-950/30` |
| | layer description (muted ink) | 3.24:1–3.40:1 | `--muted-foreground` on the dark tint |
| Status badges | `Pydantic` | **1.24:1** | `text-green-400` on `bg-green-900/20` |
| | `missing` | **1.18:1** | `text-amber-400` on `bg-amber-900/20` |
| | `available` | **1.57:1** | `text-green-400` on `bg-green-900/20` |
| DAG graph | node label | **1.01:1** | inline `color: "#e2e8f0"` on a `${color}25` tint; edges also crossed the translucent label |
| Whole routes | all visible text on 6 catalog routes | many failures | dark-theme leftovers on a light-only site |

**B. 320 px reflow (before).** `document.scrollWidth − clientWidth`:

| Width | `/` | `/research/map` |
| --- | --- | --- |
| 320 | **+31 px** | **+49 px** |
| 360 | 0 | **+9 px** |
| 390 / 768 / 1440 | 0 | 0 |

Offenders measured at 320 px: on `/` the Market Snapshot segmented groups (`flex space-x-1`, 262 px and 245 px wide inside a 314 px row) and the donut's outside labels (`<text>` reaching x≈387); on `/research/map` the area row (290 px), the native `#map-area-select` (252 px), the Period/Type groups (336 px / 284 px) and the Spatial `<details>` (324 px, widened by an unbreakable `status.asset` id).

## Decisions

1. **Light-theme palette, same hues, dark ink.** The site is light-only (`cross-page.spec.ts` pins that and there is no dark toggle), so the dark-theme `*-300`/`*-400` text and the `*-950/20` tints were replaced with pale `*-50` tints + `*-900` ink: layer cards (per layer hue), status badges (`green/amber/red`), and the `Pydantic` badge. Values are shared between `DatasetTable.tsx` and `DatasetHeader.astro` so a dataset's badge reads identically on the list and its own page. No token/global CSS change, no new dependency.
2. **DAG labels: opaque, darker, larger.** `#e2e8f0` → per-layer `*-900`-equivalent ink on an **opaque** pale tint (so an edge can no longer show through a label), 11 px → 12 px, weight 600, `box-shadow` for separation, hairline border still the layer colour. The layer colour (`LAYER_COLORS`) still carries layer identity in border/handles/minimap.
3. **Reflow by letting the controls wrap and shrink, never by hiding overflow.** Segmented control groups (`zone`-style pill groups) became `flex flex-wrap gap-1` (identical spacing when there is room, wraps at 320/360); the research-map metric/area selects became `min-w-0 flex-1 max-w-[…]` inside `min-w-0` rows so a native `<select>` can shrink below its intrinsic width; the archive-asset id uses the existing `.wrap-token` rule (wraps, never truncates). No `overflow-hidden` on a container, no clipped control, no hidden provenance.
4. **Donut labels are omitted below a 420 px chart column instead of being clipped.** Measured after the control fixes, the ring fitted but its outside labels were cut mid-word by the column. The chart now receives the measured column width from `ClientChart` and renders the ring at `55%` with no outside labels when the column is narrower than 420 px; the identical counts stay in the always-present "View as a table" disclosure directly below (the chart is decorative by its own comment). This is a responsive disclosure choice, recorded here rather than silently clipping text.
5. **The Overview segmented controls gained `role="group"` + `aria-label`** matching the research map's groups. This is the one semantic change: it gives the two filter groups an accessible name (they previously had only the visible "Period:"/"Type:" text) and gives the regression test a stable handle. The visible text is unchanged.
6. **Tests assert, they no longer exclude.** `app/tests/e2e/a11y-journeys.spec.ts` had excluded `/catalog*` from the contrast matrix and `/` + `/research/map` from the 320 px matrix *by name*. Both exclusions are removed; the catalog routes joined the generic contrast scan, and two new positive tests state what each fixed surface must measure.
7. **Rejected:** a global `.overflow-x-hidden` (hides provenance and reflow failures), abbreviating "Condominium" to fit labels, adding an axe-class dependency (§6 approval not requested), and re-theming the rest of the site (out of scope).

## Changed files

- `app/src/components/catalog/LayerCard.tsx` — light-theme layer palette (pale tint, dark heading, ≥3:1 dot); rationale + measured ratios in a doc comment.
- `app/src/components/catalog/DatasetTable.tsx` — `Pydantic` and artifact-status badges on the light palette.
- `app/src/components/catalog/DatasetHeader.astro` — the same status palette on the dataset page.
- `app/src/components/catalog/DagGraph.tsx` — per-layer dark node ink on an opaque tint, 12 px/600, shadow (`NODE_STYLES`), legibility rationale.
- `app/src/components/dashboard/MarketOverviewDashboard.tsx` — wrapping segmented groups with `role="group"`/`aria-label`, `min-w-0` wrappers, and the width-aware donut (radius/labels).
- `app/src/components/dashboard/PriceMap.tsx` — wrapping Period/Type groups, `min-w-0` metric/area rows, shrinkable selects.
- `app/src/components/dashboard/map/ArchiveLayerControl.tsx` — `.wrap-token` on the archive asset id.
- `app/tests/e2e/a11y-journeys.spec.ts` — removals of both name-based exclusions; new "the two formerly overflowing surfaces fit 320px control by control" and "the catalog palette meets AA on every fixed surface" cases; catalog routes added to the generic contrast matrix. No assertion was weakened; every existing case still runs at full strength.

**Invariants preserved:** R01 metric-support guards and withheld quantities (no data or scope logic touched); R06 mobile explorer layout and provenance wrapping (untouched; its 320px/390px cases still pass); R09 URL contract and per-family loaders (untouched); all prior gates (root 329 passed, Pages 27 passed). No asset, generation, edition, ledger, hash, workflow or lockfile changed.

## Measurements after the change

**A. Contrast (after), same method and elements.**

| Surface | Before | After |
| --- | --- | --- |
| `Bronze (Raw)` heading | 1.31:1 | **8.75:1** |
| `Silver (Cleaned)` heading | 1.25:1 | **13.98:1** |
| `Gold (Features)` heading | 1.41:1 | **8.38:1** |
| `Platinum (Unified)` heading | 1.10:1 | **10.14:1** |
| layer descriptions (muted ink) | 3.24:1–3.40:1 | **5.85:1–6.07:1** |
| `Pydantic` badge | 1.24:1 | **8.70:1** |
| `available` badge | 1.57:1 | **8.70:1** |
| `missing` badge | 1.18:1 | **8.75:1** |
| `error` badge | same failing palette | **9.16:1** (same palette, computed) |
| DAG node label | 1.01:1, translucent | **8.75:1**, opaque tint, 12 px/600 |
| Generic scan, 6 catalog routes | many failures | **0 failures; lowest sample 4.53:1** |

Screenshots after: `/tmp/r11-after-shots/catalog-index-1440.png`, `catalog-dag-1440.png`, `catalog-platinum-1440.png`.

**B. Reflow (after).** `document.scrollWidth − clientWidth`, both routes:

| Width | `/` | `/research/map` |
| --- | --- | --- |
| 320 | **0** | **0** |
| 360 | 0 | **0** |
| 390 | 0 | 0 |
| 768 | 0 | 0 |
| 1440 | 0 | 0 |

Controls at 320 px now: `/` Period and Type groups fit (right edge ≤ 320), the donut ring fits the column (labels omitted below 420 px, table below); `/research/map` metric select 208 px, area select 216 px, Period/Type groups 254 px, Spatial `<details>` inside the column — all right edges at 287 px in a 320 px viewport. Screenshots: `/tmp/r11-after-shots/--320.png`, `home-donut-320.png`, `-research-map-320.png`.

## Tests

All commands from `app/` with `PATH="$HOME/.bun/bin:$PATH"` (bun **1.2.23**), root artifact = `bun run build` + `bun run preview`, Pages artifact = `bun run build:pages` + `bun run serve:pages`. **Every command exited 0.**

| Command | Result |
| --- | --- |
| `bun install --frozen-lockfile` | 643 installs / 682 packages, **no changes**; `app/bun.lock` unchanged |
| `bunx playwright test tests/e2e/a11y-journeys.spec.ts` (focused, preview) | **20 passed / 0 failed** (18 before this follow-up; +2 positive tests, each extended by the review follow-up below) |
| `bunx playwright test tests/e2e/catalog.spec.ts tests/e2e/research/map.spec.ts tests/e2e/home.spec.ts tests/e2e/dashboard-overview.spec.ts tests/e2e/cross-page.spec.ts` (focused) | **54 passed / 0 failed** |
| `bun run test:unit` | **669 pass / 0 fail**, 43 files |
| `bun run astro check` | **0 errors / 0 warnings / 18 hints** (251 files; no new hint in a touched file) |
| `bun run build` (root) | **235 pages**, exit 0 |
| `bunx playwright test` (full root suite, preview) | **329 passed / 16 skipped / 0 failed** (327 before; +2) |
| `bun run build:pages` | **235 pages**, exit 0 |
| `PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages' … bunx playwright test tests/e2e/pages-base.spec.ts tests/e2e/artifact-delivery.spec.ts tests/e2e/nav-current.spec.ts` (Pages mount) | **27 passed / 0 failed** |
| `uv run python scripts/tools/validate_docs_layout.py` | Validation passed with no findings |
| `git diff --check` | clean |

The 16 root skips are the existing `PAGES_ORIGIN`/`DEPLOYED_ORIGIN`-gated specs, unchanged.

**Build-order trap (re-observed, worth recording again):** a root Playwright run started after `bun run build:pages` runs against the prefixed artifact in `dist` and fails wholesale (unstyled 404 pages). The recorded root numbers come from a root `bun run build` immediately before the root suite. The same trap produced one invalid intermediate measurement during this slice; it was discarded and re-measured after a root rebuild.

## Root/Pages/browser evidence

- Manual browser checks used the repository Playwright skill's isolated `pi-browser` session and a scripted Chromium measurement pass against the built artifact; both were closed and the owned server (`node scripts/serve-dist.mjs`, port 4321) was stopped (`ss -lnt` shows 4321/4402 free).
- Screenshots (local, temporary, not committed): before in `/tmp/r11-before/`, after in `/tmp/r11-after-shots/`. The Playwright `test-results/` folder holds only the intermediate failure described above; it re-ran green.
- **Interception disclosed:** none. Every measurement and every new assertion fetches real bytes from the built artifact; no route interception is used by the new tests.

## Asset/ledger/hash impacts

**None.** `app/public/data/catalog.jsonl.gz` and `app/bun.lock` are byte-identical to the pre-slice tree; `git status --porcelain app/public/data` lists only the pre-existing R01–R09 `README.md` diff. No generation, cutoff, edition, manifest, ledger or baseline record was touched, so no evidence re-pin or sign-off applies.

## Review disposition

Mandatory review returned one critical and one suggested coverage improvement; both were fixed and confirmed by re-review. **Final verdict: approve.**

| Review finding | Disposition |
| --- | --- |
| **Critical** — `LayerCard.tsx:10–11` claimed the layer dot reaches 4.55:1–6.51:1, but the catalog test only measured headings and descriptions, so the numeric claim was unproven. | **Fixed by asserting it** (preferred option: the approved scope includes non-text contrast where claimed). The catalog test now has a `measureShape` helper that compares each dot's own opaque background against its card tint and asserts **≥3:1** plus a ≥12×12px shape, for all four layers — a different measurement from the text cases above, because the dot's background is the foreground being compared. Measured dots: bronze 4.84:1, silver 4.55:1, gold 4.76:1, platinum 6.51:1. The source comment now names the assertion, so a future palette edit fails the suite instead of silently contradicting the comment. |
| **Suggested** — the 320px case checked overflow and control bounds but not the documented donut behaviour. | **Fixed.** The 320px case now asserts (a) **zero** `.recharts-pie-label-text` nodes while the ring fits the column, (b) the adjacent "View as a table" disclosure opens and publishes all three counts (**HDB, Condominium, EC**, each > 0) — an omitted label is only acceptable because the numbers stay — and (c) the omission is **width-scoped**: at 768px the same chart renders its outside labels again. |

Post-fix re-verification (all exit 0): `bunx playwright test tests/e2e/a11y-journeys.spec.ts` **20 passed**; `bun run test:unit` **669 pass / 0 fail**; `bun run astro check` **0 errors / 0 warnings / 18 hints**; `bun run build` **235 pages**; `uv run python scripts/tools/validate_docs_layout.py` passed; `git diff --check` clean. `catalog.jsonl.gz` and `bun.lock` unchanged; the owned preview server was stopped (ports free). Only `app/tests/e2e/a11y-journeys.spec.ts` and the `LayerCard.tsx` doc comment changed since the first review — no product behaviour changed.

## Limitations

1. **Not a WCAG certification.** Contrast is measured on rendered text in Chromium via computed styles; no screen reader, forced-colors/high-contrast mode, Firefox/WebKit, PDF/print pass, or automated accessibility engine ran. No a11y dependency was added (none approved).
2. **The donut's outside labels are omitted below a ~420 px chart column** (decorative chart; the same counts are in the adjacent table). The ring never clips, the omission is asserted together with the table's counts, and the labels reappear at a wide column. This is a responsive disclosure, not a contrast or reflow claim.
3. **DAG legibility is improved, not solved.** Opaque labels, 12 px semibold and a shadow make a tag readable where edges cross, but 103 nodes / 2 333 edges remain a dense graph; a layout/topology change is a separate design decision.
4. **Layer-card borders are decorative hairlines** (~1.3–1.8:1 against their tint). The card's accessible name is its heading, and the focus ring is the 2px teal `--ring`; a 3:1 container boundary is not claimed.
5. **640 px is a viewport proxy for 200% zoom**, not an actual zoom change (unchanged from R11; restated in the spec comment).
6. **Chromium-only measurements**, and the 320/360/390/768/1440 widths are the only viewports exercised.
7. **Dev-mode `bun run test:e2e` was not run**; all evidence is against the built root and Pages artifacts. R13's pre-existing dev-mode failures stay outside this slice.

## Next pickup

1. Required review of this diff against approval #4 (catalog palette + 320 px reflow) and the R11 acceptance criteria.
2. Then the orchestrator updates R13 approval #4 and the specification tracker row for R11's follow-up; this report must not be treated as closing those records by itself.
3. Approvals #1, #2 and #4 are now approved and implemented locally; remaining items are evidence-hash re-pins (#3), live/deploy verification (#5), dev-mode E2E triage (#6) and optional dependency tooling (#7).
