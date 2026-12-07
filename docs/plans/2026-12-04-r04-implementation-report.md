# R04 — Manifest-validation parity — 2026-12-04

- **Slice / F IDs:** R04 (F04, F05, F06) · **Status:** complete locally; pending required project review of the diff
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a`. The working tree already carried completed R01 (PriceMap/`metric-support`/`map-archive`/leaderboard + tests), completed R02 (workflows, `scripts/tools/check_publication_gates.py`, `tests/test_publication_gates.py`), completed R03 (`serve-dist.mjs`, `vite-raw-bytes.mjs`, `scripts/lib/`, `artifact-delivery.spec.ts`, `deployed-smoke.spec.ts`, package/astro/playwright config, de-intercepted E2E, `R03` report) and the planning documents (`docs/plans/2026-12-04-application-reliability-*`, `prompts/application-reliability-handoff.md`). R01–R03 files were not reverted, overwritten or extended; `app/tests/e2e/areas.spec.ts` and `app/tests/unit/bun-test.d.ts` already carried R03 edits and received additive R04 edits only.
- **Reproduction:** three defects reproduced on the baseline code before any edit — see §1.
- **Decisions:** §2 · **Changed files:** §3 · **Invariants preserved:** §4
- **Tests:** §5 (commands, exit statuses, counts) · **Root/Pages/browser evidence:** §6
- **Asset/ledger/hash impacts:** none. No published asset, catalog, generation dir, ledger or signed evidence was written; `bun run build` left `app/public/data/catalog.jsonl.gz` and `app/bun.lock` unmodified (checked with `git status --porcelain`).
- **Review:** final verdict **approve with notes**. No critical findings. The reviewer’s should-fix note about CR-byte rejection is handled as an explicit published-format constraint in `app/public/data/README.md`; no payload change is authorised. See §8 for remaining limitations.
- **Next pickup:** required review of this diff, then R05 (F07, same component owner).

## 1. Reproduction (before the fix)

All commands local; no network, no deploy, no data refresh.

**F04 — build validator accepted a wrong `contentSha256`.** A copy of the published tree (`cp -a app/public/data /tmp/r04-baseline/public/data`) with `dashboard_overview.json.gz`'s recorded `contentSha256` replaced by 64 zeros and the generation re-derived from the edited content (so the decoded hash is the *only* defect), run through the then-current `scripts/validate-data.mjs`:

```
Validated 19 app data assets
Verified dashboard release 4e5951d7a650 (7 assets)
Verified v2 observed pack 2c30e2aa836c (cutoff 2026-10, 10 periods, 1840 observations)
Verified v2 monthly history (4 property payloads, 47104 month cells)
EXIT=0
```

The browser-side adapter rejects the same bytes (`app/src/utils/release-manifest.ts:350` compares the decoded digest; a Bun client run over the same files returned `status: "mismatch"`, `payloads: {}`). Build gate and client gate disagreed → F04.

**F05 — a missing legacy manifest only warned.** Deleting `dashboard-release.json` from the same copy:

```
Validated 19 app data assets
Warning: dashboard-release.json is missing; dashboard assets have no verified single-generation identity (run scripts/export_app_data.py to publish one)
Verified v2 observed pack 2c30e2aa836c (...)
EXIT=0
```

A production build (`bun run build` → `build:base` → `validate-data`) therefore shipped dashboard payloads with no publication identity → F05.

**F06 — the fieldnote history path parsed the manifest but never recomputed its identity.** Using the published `app/public/data/dashboard-release-v2.json` with only `generation` replaced by `"0".repeat(64)`, and the then-current `AreaHistoryPanel` steps (`parseV2Manifest` → `loadObservedHistory`, `app/src/components/areas/AreaHistoryPanel.tsx:91–106`):

```
parse ok? true
history state after tampered generation: ready
rows: 442
```

The panel rendered 442 monthly cells under a manifest whose identity was never checked, while the core pack loader (`loadObservedPack`) does recompute it → F06.

**Red test evidence for the new regression suite.** With `app/scripts/validate-data.mjs` restored to `HEAD` (and the new source/tests in place), `bun test tests/unit/manifest-parity.test.ts` reported `3 pass / 13 fail`: the pre-fix script has no `--data-dir`, so it silently validated the repository tree instead of each fixture case. That is the reason the substantive pre-fix evidence above uses copies of the real tree. For F06 the panel-boundary red run is direct browser evidence: reverting only `AreaHistoryPanel.tsx` and running the new E2E case failed (`1 failed` — the table rendered under the edited generation); with the fix it passes (`1 passed`).

## 2. Decisions

1. **Decoded-hash domain, not a round trip.** `validate-data.mjs` now hashes the inflated UTF-8 payload bytes (`gunzip` → SHA-256), the same domain the browser hashes for the body it received and the exporter hashes for text-mode `gzip.open`. Parameters are never parsed and re-serialised, which would change whitespace, key order and number formatting. A payload whose decoded text contains CR bytes is rejected explicitly, because the exporter's text-mode read folds CRLF while a browser hashes the inflated bytes verbatim — such a payload has no single verifiable decoded digest.
2. **`contentSha256` is required on a published legacy manifest.** The exporter always writes it; without it a browser on a host that decompresses `.gz` responses cannot verify content. The client adapter still tolerates its absence on an older input (raw-byte match only) — the stricter build gate is recorded in `app/public/data/README.md` rather than silently mirrored into the browser.
3. **The legacy sidecar is required; one explicit development mode survives.** `dashboard-release.json` missing is a hard failure. The only compatibility mode is the documented CLI flag `--allow-missing-release`, which prints a warning when used and is refused whenever any CI marker (`CI`, `GITHUB_ACTIONS`, `GITLAB_CI`, `CIRCLECI`, `BUILDKITE`, `TF_BUILD`, `JENKINS_URL`) is set. It is never inferred, never an environment variable inherited by a subprocess, and CI/deploy cannot enable it accidentally.
4. **`--data-dir <path>`** points the same checks at another tree. It exists so the shared corpus executes the real script; the production invocation is unchanged (default `public/data/`).
5. **One verified-manifest operation.** `loadVerifiedV2Manifest` fetches, schema-parses and recomputes the generation from `identity`, returning `absent | invalid | ready`. `loadObservedPack` (core) and `AreaHistoryPanel` (on-demand history) both call it; the monthly payloads are still fetched only by `loadObservedHistory`, one role at a time.
6. **A decoder seam on `loadReleaseCheck`.** The decoded-content branch keeps the browser's `DecompressionStream` as the default and accepts an optional `decompress` for runtimes without it (Bun). This is what lets the same gzip fixture bytes be verified on both boundaries; it changes no browser behaviour.
7. **The corpus is generated, not stored.** `tests/fixtures/release-parity/corpus.ts` writes each case to a temp dir with real gzip bytes, derives `sha256`/`contentSha256`/`bytes` from those bytes, and derives generation ids through the shipped implementations (`computeReleaseGeneration`, `computeV2Generation`). A static JSON corpus could drift from either contract without notice; a generated one fails the `valid`/`v2-valid` cases loudly if it does. Cases are single-defect: recorded-field mutations recompute the generation so a case cannot pass for the wrong reason.
8. **No release-schema change, no pack regeneration.** Schema, asset names, generation algorithm and published data are untouched.

## 3. Changed files

Modified:

- `app/scripts/validate-data.mjs` — CLI args (`--data-dir`, `--allow-missing-release`, `--help`), CI-marker refusal, required legacy sidecar, and per-asset decoded `contentSha256` verification alongside the existing raw hash/size checks.
- `app/src/utils/observed-pack-loader.ts` — new `loadVerifiedV2Manifest` (fetch → parse → recompute generation); `loadObservedPack` now reuses it; `loadObservedHistory` documents its dependence on a verified manifest.
- `app/src/components/areas/AreaHistoryPanel.tsx` — the fieldnote history path uses `loadVerifiedV2Manifest` before `loadObservedHistory` (F06), with a distinct `absent` message.
- `app/src/utils/release-manifest.ts` — optional `decompress` seam threaded through `verifyAssetsDetailed`/`verifyReleaseAssets`/`loadReleaseCheck`.
- `app/public/data/README.md` — documented the required sidecar, the explicit dev flag and its CI refusal, the three per-asset checks and `--data-dir`.
- `app/tests/unit/bun-test.d.ts` — `toMatch` matcher declaration (additive; R03 had already added `afterAll`).
- `app/tests/e2e/areas.spec.ts` — new history case: an edited generation identity is rejected before any value renders (additive; R03's de-interception preserved).

New:

- `app/tests/fixtures/release-parity/corpus.ts` — shared corpus: legacy cases `valid`, `bad-compressed-hash`, `wrong-size`, `bad-decoded-hash`, `wrong-generation`, `unsupported-schema`, `missing-sidecar`; v2 cases `v2-valid`, `v2-wrong-generation`, `v2-history-property-mismatch`, `v2-history-cutoff-mismatch`.
- `app/tests/unit/manifest-parity.test.ts` — executes the real validator per case and drives the real client loaders over the same bytes; plus the compatibility-mode tests.

Key symbols: `loadVerifiedV2Manifest` (`observed-pack-loader.ts`), `loadReleaseCheck({…, decompress})` (`release-manifest.ts`), `buildCorpus`/`readCorpusFiles` (`corpus.ts`), `parseArgs`/`continuousIntegrationMarker` (`validate-data.mjs`).

## 4. Invariants preserved

- Raw compressed-byte hashing and R03's raw-byte serving contract: the legacy gate hashes the `.gz` file exactly as published, and the client still rejects a body whose bytes are not the pinned ones.
- R02 publication gates: no workflow, job set or gate was edited.
- R01 map/metric-support code: untouched.
- Frozen data, generations, cutoffs, signed editions, ledgers: untouched. No asset was regenerated; the v2 pack is still lazy per property type.
- Hash verification is still described as internal content consistency, not publisher authenticity.

## 5. Tests

Focused first, then shared gates. All from `app/` unless noted; Bun `1.2.23` via `~/.bun/bin`.

| Command | Result |
| --- | --- |
| `bun install --frozen-lockfile` | exit 0, "no changes"; `app/bun.lock` unmodified |
| `bun test tests/unit/manifest-parity.test.ts` | **16 pass, 0 fail** (7 legacy cases, valid-release cross-check, 5 v2 cases, 3 compatibility-mode cases) |
| `bun test tests/unit/{manifest-parity,release-manifest,observed-pack-loader,observed-monthly,area-history}.test.ts` | **81 pass, 0 fail** |
| `bun run test:unit` | **609 pass, 0 fail** (baseline before R04: 593 pass; +16 new) |
| `bun run astro check` | 0 errors / 0 warnings / **18 hints** (unchanged from the R01–R03 tree; the R04 files add none) |
| `bun run validate-data` | exit 0 — 19 assets, legacy release `0e1013ee485f` (7 assets), v2 pack `2c30e2aa836c`, 47,104 month cells |
| `bun run build` (x3: root, Pages, root) | exit 0, 235 pages each; `catalog.jsonl.gz` and `bun.lock` unmodified |
| `uv run pytest tests/test_export_app_data.py --no-cov -q` | **44 passed** |
| `uv run ruff check` / `uv run ruff format --check` | all checks passed / 141 files already formatted |
| `git diff --check` | clean |

Acceptance mapping (all negative cases assert the exact boundary, and that a failing client call exposes no `payloads`/`evidence`):

| Accept criterion | Build validator (`validate-data.mjs --data-dir`) | Client (`loadReleaseCheck` / `loadVerifiedV2Manifest` + `loadObservedHistory`) |
| --- | --- | --- |
| bad compressed hash | exit 1, `hash … != recorded` | `mismatch`, no payloads |
| wrong size (hash correct) | exit 1, `… bytes, recorded …` | `mismatch`, no payloads |
| bad decoded hash (raw hash correct) | exit 1, `decoded hash … != recorded` | `mismatch`, no payloads |
| wrong generation (valid payload) | exit 1, `does not match its content` | `mismatch`, no payloads |
| missing sidecar | exit 1, `dashboard-release.json is missing` | `absent`, no payloads (no verified claim) |
| unsupported schema | exit 1, `schemaVersion 2.0.0 != 1.0.0` | `unverified`, no payloads |
| v2 generation mismatch (valid payloads) | exit 1, `does not match its identity` | `invalid`, `generation mismatch` |
| history property mismatch | exit 1, `declares propertyType` | `invalid`, `declares … expected hdb` |
| history cutoff mismatch | exit 1, `cutoffMonth disagrees with the manifest` | `invalid`, `cutoff disagrees with the manifest` |
| valid legacy + v2, one history payload | exit 0 | `verified` / `ready`; exactly one monthly asset fetched |
| dev compatibility mode | exit 0 + warning locally; exit 1 under `CI=true` | n/a |

## 6. Root/Pages/browser evidence

Built serially, each suite against the R03 artifact server; no request interception except the new case's deliberate manifest edit, which is its subject.

| Command | Result |
| --- | --- |
| `PLAYWRIGHT_SERVER_COMMAND='bun run preview' PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' bunx playwright test tests/e2e/areas.spec.ts` | **17 passed** (includes the new "an edited generation identity is rejected before any value renders") |
| same, `test tests/e2e/explore.spec.ts` (v2 core pack through `loadObservedPack`) | **15 passed** |
| `bun run build:pages` + `serve:pages` + `PAGES_ORIGIN=http://127.0.0.1:4402` `bunx playwright test tests/e2e/pages-base.spec.ts` | **10 passed** |
| pre-fix panel red check (panel reverted, rebuilt, single test) | `1 failed` (values rendered under the edited generation) |

Servers were Playwright-managed webServer processes; nothing was left running.

## 7. Asset / ledger / hash impacts

None. No exporter run, no pack regeneration, no ledger or edition touched, no `catalog.jsonl.gz`, `bun.lock` or published `.gz` modification. The stricter gate validates the *existing* published release unchanged (`0e1013ee485f`), so no recorded hash moved.

## 8. Open limitations

- `contentSha256` verification in Bun unit tests uses an injected `gunzip` because Bun 1.2.23 has no `DecompressionStream`; the browser path itself is unchanged and is exercised end-to-end by the E2E suites, but a browser without `DecompressionStream` still cannot verify a gzip-decoded response (pre-existing behaviour, not introduced here).
- The build gate requires `contentSha256` while the client tolerates its absence; that asymmetry is intentional (documented in `app/public/data/README.md`) and is not covered by an accept criterion.
- The `--allow-missing-release` refusal depends on a CI marker being present. A hypothetical publishing host that sets none of the seven markers could still pass it to `validate-data` deliberately; the workflows themselves never pass it.
- The corpus's v2 payloads are synthetic; the Python exporter boundary is unchanged and still covered by the existing 44 `tests/test_export_app_data.py` cases.
- Required project review of this diff is still outstanding; no specification-tracker status was changed by this slice.
