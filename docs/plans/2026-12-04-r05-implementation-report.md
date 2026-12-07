# R05 — Last-verified history state — 2026-12-04

- **Slice / F IDs:** R05 (F07) · **Status:** complete locally after the required review follow-up; one critical review finding was fixed and re-verified (see §2a); re-review pending
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a`. The working tree already carried completed R01 (PriceMap/`metric-support`/`map-archive`/leaderboard), R02 (publication gates), R03 (artifact delivery/serving) and R04 (manifest parity: `validate-data.mjs`, `release-manifest.ts`, `observed-pack-loader.ts`, corpus + `manifest-parity.test.ts`), plus the planning documents. None of those were reverted or overwritten. `AreaHistoryPanel.tsx` and `tests/e2e/areas.spec.ts` already carried R04 edits (and R03's de-interception); R05 changes are additive on top of them.
- **Reproduction:** §1 — reproduced on the R04 build before writing the fix. The review follow-up issue is recorded in §2a.
- **Decisions:** §2 (review follow-up in §2a) · **Changed files:** §3 · **Invariants preserved:** §4
- **Tests:** §5 (commands, exit statuses, counts) · **Root/Pages/browser evidence:** §6
- **Asset/ledger/hash impacts:** none. No asset, catalog, generation directory, ledger or signed evidence was written; `git status --porcelain app/public/data/` shows only the R04 README edit, and `app/bun.lock` is unmodified across four builds.
- **Review:** final verdict **approve**. The initial critical stuck-loading issue and the scope-change coverage concern were fixed and confirmed by re-review; no critical or should-fix findings remain. Open limitations are recorded in §8.
- **Next pickup:** re-review of the follow-up diff, then R06 (F08/F15; avoid shared files with R09) or await instruction.

## 1. Reproduction (before the fix)

Read first, as required: full `AreaHistoryPanel.tsx`, `area-history.ts`, the existing refresh patterns (`app/src/hooks/useGzipJson.ts:79–190`, `useVerifiedRelease` at `:400–455`, `app/src/utils/request-state.ts`) and the history journeys in `app/tests/e2e/areas.spec.ts`.

**Code path at baseline.** `AreaHistoryPanel` had one transition for every attempt:

- `AreaHistoryPanel.tsx` (pre-R05) `load`: `setPanel((current) => current.state === "ready" ? current : { state: "loading" })`, then `setPanel(result.ok ? { state: "ready", view } : { state: "error", message })`.
- So a failed **refresh** replaced the verified `ready` state with `error`. The table unmounted, every row disappeared, and the reader was left with “Monthly history unavailable” plus a blocking Retry — for data the browser had already verified and displayed.
- The `ready` state also carried no identity or release id, so nothing prevented a view from being rendered after a scope change, and a refresh had no way to say what release the retained rows belonged to.

**Browser reproduction (no live network, local artifact server only).** Three new Playwright cases were written first and run against the existing R04 `dist` build:

```
PATH="$HOME/.bun/bin:$PATH" PLAYWRIGHT_SERVER_COMMAND='bun run preview' \
PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' \
bunx playwright test tests/e2e/areas.spec.ts -g "last verified rows|second re-verification" --reporter=list
```

Result: **3 failed**. After a successful load, intercepting the manifest with a 503 and pressing “Re-verify this payload” produced (from the failure snapshot `test-results/areas-…-cannot-read-the-manifest-chromium/error-context.md`):

```
- paragraph: Monthly history unavailable
- paragraph: "The published manifest did not verify: HTTP 503 for /data/dashboard-release-v2.json."
```

and no table: the previously verified rows were gone. The refresh-status region (`data-history-refresh-status`) and the retained-values notice (`data-history-refresh-error`) did not exist at all, and a second click during an in-flight refresh started a second request. That is F07.

## 2. Decisions

1. **Two transitions, modelled purely and unit-tested.** `app/src/utils/area-history.ts` now owns the panel state (`idle | loading | ready | error`), where `ready` carries the verified view **and** its identity plus the release `generation`/`cutoffMonth`. `beginHistoryLoad` blocks only when nothing is verified; `applyHistorySuccess` replaces the view wholesale and clears any warning; `applyHistoryFailure` keeps the verified view and records the failure beside it. The component contains no state logic beyond calling these.
2. **Identity, not just area.** `historyIdentity({base, property, areaId})` is the key of a committed view. `visibleHistoryView` withholds a view whose identity does not match the current request, so after a scope change the reader sees an unloaded panel instead of another area's or property type's numbers under the new heading. A failure reported for a different identity is dropped rather than replacing the rows the panel does represent.
3. **Last-verified is labelled.** The retained-values notice names the release generation (12 hex chars) and cutoff of the payload that verified, and says the table “has not been re-verified against a newer release”, so last-verified values cannot read as a newly verified release. A subsequent success clears the notice and shows the new release.
4. **One attempt per request at a time.** A second click while an attempt for the same identity is in flight is ignored (no duplicate concurrent refresh, and therefore no second response racing the table). The control stays enabled and in place so focus is never invalidated. Superseded/unmounted attempts are dropped with the existing `createRequestTracker` from `request-state.ts`, and the request/props are held in refs so a late response cannot be committed against a newer prop value.
5. **Accessibility.** `role="status"` announces “Re-verifying the published payload…” and the section carries `aria-busy`; the failure uses `role="alert"`; the “Retry verification” button is *added* beside the table, while the “Re-verify this payload” control the reader activated is neither removed nor disabled — verified by the E2E focus assertion.
6. **No schema, loader or serving change.** R04's verified-manifest precondition (`loadVerifiedV2Manifest` before `loadObservedHistory`) and R03's raw-byte serving contract are untouched; the only new loader data consumed is `manifest.generation`, which is already part of the verified result.

### 2a. Review follow-up — loading is identity-aware (critical fix)

The review found that `{ kind: "loading" }` carried no request identity, so a late **initial** response dropped after a prop change (the `isActive()` guard in `load`) left the panel stuck in `loading` for a request it no longer represented. The old `showLoadButton` expression (`view === null && panel.kind !== "loading" && initialError === null`) was then false, so the new identity had no load control at all.

Fix, kept deliberately small:

1. **Every non-idle state carries its identity.** `HistoryPanelState` is now `idle | { kind: "loading"; identity } | ready(verified.identity) | { kind: "error"; identity; message }`, and `beginHistoryLoad(state, identity)` takes the requested identity explicitly (a refresh keeps the view only when the identity matches; otherwise it starts a loading state for the new request).
2. **One resolved render state.** New `historyDisplay(state, identity)` turns any state belonging to another request into `{ kind: "idle" }` (never its loading, error or rows), and the component renders only from that. A scope change therefore always yields an explicit idle/loadable panel, even before any effect runs.
3. **Explicit reset on identity change.** New `resetHistoryForIdentity(state, identity)` replaces a previous request's state with `idle`; an effect keyed on `identity` applies it, so stored state never lingers as another request's attempt or verified rows. `historyStateIdentity(state)` exposes the identity for tests and callers.
4. **Explicit tracker invalidation on unmount.** The mount effect's cleanup now also calls `trackerRef.current.next()` and clears `inFlightRef`, so a late resolution is inert for an island that no longer exists (in addition to the existing `mountedRef` check).
5. **Preserved guarantees.** Rows are still replaced wholesale on success and never merged; last-verified rows and their release identity are still retained on later failures with a retry beside them; a duplicate refresh while one is in flight is still ignored; the controls the reader used are still never removed or disabled, so focus is preserved. The initial loading paragraph gained a stable `data-history-loading` hook for the new journeys.

A loading state can no longer be constructed without an identity (the previous model is not expressible), so the reviewed defect is prevented at the type level and pinned by the new state tests below.

## 3. Changed files

Modified:

- `app/src/utils/area-history.ts` — pure panel state: `HistoryRequest`, `historyIdentity`, `VerifiedHistory`, `HistoryPanelState`, `historyStateIdentity`, `historyDisplay`, `resetHistoryForIdentity`, `beginHistoryLoad(state, identity)`, `applyHistorySuccess`, `applyHistoryFailure`, `visibleHistoryView`.
- `app/src/components/areas/AreaHistoryPanel.tsx` — initial load modelled separately from refresh; request tracker + mounted/in-flight refs with tracker invalidation on unmount; identity-aware display via `historyDisplay` and reset via `resetHistoryForIdentity`; retained-values notice (`data-history-refresh-error`, `data-history-refresh-retry`), in-progress status (`data-history-refresh-status`), initial loading hook (`data-history-loading`), `aria-busy`; `fetchHistory` now returns the verified generation/cutoff.
- `app/tests/unit/area-history.test.ts` — seven state tests (identity key, blocking only when nothing is verified, idle-not-another-request's-progress after a scope change, reset on identity change, retention on failure, warning cleared on success with wholesale replacement, no relabelling across identities).
- `app/tests/e2e/areas.spec.ts` — four browser cases: manifest 503 on refresh, payload verification failure on refresh, ignored duplicate refresh (with focus retention), and a scope change mid-load (navigating between area routes while a monthly payload is stalled) leaving the destination panel idle, clean and loadable.

Key symbols: `historyDisplay` / `resetHistoryForIdentity` / `historyStateIdentity` / `applyHistoryFailure` / `applyHistorySuccess` / `beginHistoryLoad` / `visibleHistoryView` / `historyIdentity` (`area-history.ts`), `RefreshFailureNotice` and `AreaHistoryPanel.load` (`AreaHistoryPanel.tsx`).

## 4. Invariants preserved

- R04: the panel still resolves the manifest through `loadVerifiedV2Manifest` (generation recomputed before any payload is used) and still verifies the one requested monthly payload; the R04 E2E case for an edited generation still passes.
- R03: raw compressed-byte hashing and unintercepted default journeys unchanged; interception remains only for the deliberate failure/tamper fixtures.
- Monthly history stays lazy — one property payload per load, nothing fetched on page load.
- Verified zero vs missing source semantics (`area-history.ts` view model) untouched.
- No assets, data, ledgers, hashes, schemas or other slices edited.

## 5. Tests

From `app/`; Bun `1.2.23` via `~/.bun/bin`.

| Command | Result |
| --- | --- |
| `bun install --frozen-lockfile` | exit 0, no changes; `app/bun.lock` unmodified |
| `bun test tests/unit/area-history.test.ts` | **14 pass, 0 fail** (7 pre-existing + 7 R05 state cases, 2 of them added by the review follow-up) |
| `bun run test:unit` | **616 pass, 0 fail** (R04 baseline 609; +7) |
| `bun run astro check` | 0 errors / 0 warnings / **18 hints** (unchanged from the R01–R04 tree; touched files add none) |
| `bun run validate-data` | exit 0 — 19 assets, legacy release `0e1013ee485f`, v2 pack `2c30e2aa836c`, 47,104 cells |
| `bun run build` (root, ×3) and `bun run build:pages` | exit 0, 235 pages each; `catalog.jsonl.gz` and `bun.lock` unmodified |
| `git diff --check` | clean |

Review follow-up re-verification (after §2a): `bun test tests/unit/area-history.test.ts` exit 0 (14 pass); `bun run test:unit` exit 0 (616 pass); `bun run astro check` exit 0 (0/0/18); `bun run build` exit 0 (235 pages); `bunx playwright test tests/e2e/areas.spec.ts` exit 0 (**21 passed**, including the new scope-change journey); `git diff --check` clean; `app/public/data/` and `app/bun.lock` unchanged.

Accept criterion → evidence:

| Accept criterion | Where proven |
| --- | --- |
| initial failure → retry → success | `areas.spec.ts` "a failed payload load reports the error and can be retried" (kept, still passes) + unit test “shows a blocking state only when nothing is verified yet” |
| success → manifest 503 → rows retained with warning | `areas.spec.ts` "keeps the last verified rows when a refresh cannot read the manifest" — asserts identical row text, notice naming release and cutoff, no blocking error |
| success → payload verification failure → rows retained | `areas.spec.ts` "keeps the last verified rows when the refreshed payload fails verification" — tampered gzip rejected by the size/hash gate, rows unchanged |
| subsequent success clears warning | both E2E cases unroute and press “Retry verification”, then assert `data-history-refresh-error` count 0 and the table/rows intact; unit test “clears the warning on the next success and replaces rows wholesale” |
| rapid refresh / selection changes cannot commit stale results | `areas.spec.ts` "a second re-verification while one is in flight is ignored" (exactly one manifest request, rows kept, refresh control still focused); unit tests “identifies a request by base, property type and area” and “never relabels a view committed for another request” |
| scope change cannot leave a stuck or stale panel (review follow-up) | unit tests “renders idle, not another request's progress, after a scope change” (loading/error for another identity resolve to `idle`, and the new identity then starts its own loading state) and “resets a previous request's state when the identity changes”; browser journey "a scope change mid-load leaves the new panel loadable" — navigate from `/areas/punggol` to `/areas/tampines` while the monthly payload is stalled, then assert the destination shows the load control, no loading region, no table, no error, and loads its own verified rows |
| announce accessibly, no focus theft | `role="status"` / `role="alert"` / `aria-busy` plus the `toBeFocused()` assertion in the duplicate-refresh case |

## 6. Root/Pages/browser evidence

Serial builds, each suite against the R03 artifact server; interception used only for the deliberate failure fixtures and disclosed above.

| Command | Result |
| --- | --- |
| pre-fix: `bunx playwright test tests/e2e/areas.spec.ts -g "last verified rows\|second re-verification"` against the R04 `dist` | **3 failed** (rows removed; no retained-values notice or status region) |
| post-fix: same selection | **3 passed** |
| `PLAYWRIGHT_SERVER_COMMAND='bun run preview' bunx playwright test tests/e2e/areas.spec.ts` | **20 passed** (17 from R04 + 3 new) |
| `bun run build:pages` + `serve:pages` + `PAGES_ORIGIN=http://127.0.0.1:4402 bunx playwright test tests/e2e/pages-base.spec.ts` | **10 passed** |
| review follow-up: `bun run build` + `bunx playwright test tests/e2e/areas.spec.ts` | build exit 0; **21 passed** (adds the scope-change-mid-load journey) |
| final `bun run build` (root) | exit 0 |

Servers were Playwright-managed webServer processes; ports 4321/4402 are free and no owned server or browser session was left running.

## 7. Asset / ledger / hash impacts

None. No exporter run, pack regeneration, ledger/edition edit or `catalog.jsonl.gz`/`bun.lock` change; the published release still validates unchanged (`0e1013ee485f`).

## 8. Open limitations

- The `property` prop is fixed per page at build time and section switching is a full navigation, so no in-page control changes the panel's identity today. The same-instance props-change path is therefore covered by the pure `historyDisplay`/`resetHistoryForIdentity` tests rather than by a browser journey, and the closest real UI path (navigating between area routes while a load is in flight) is covered in `areas.spec.ts`. A true component-level render test with changed props would need a DOM test environment the project does not have; adding one is a dependency decision outside this slice.
- The scope-change journey asserts the destination page is idle, clean and loadable; it cannot observe the abandoned island's own last render (the document is replaced), so the visual absence of the stuck state on the *same* instance rests on the state tests.
- A failed refresh keeps the rows for the life of the mounted island; it does not re-verify automatically on a timer or on reconnect, and the retained view is not persisted across navigation (a new load re-verifies from scratch).
- The duplicate-refresh case relies on a 1.5 s intercepted delay to keep both clicks inside one request; a very slow test runner could still make the second click land after completion, though each click is then a legitimate single attempt.
- `AreaHistoryPanel` remains a large single component (cyclomatic complexity 21 by the local analyser); R05 added a component rather than decomposing the whole panel, and further splitting belongs to a dedicated frontend cleanup, not this slice.
- Required project re-review of the follow-up diff is outstanding; no specification-tracker status was changed.
