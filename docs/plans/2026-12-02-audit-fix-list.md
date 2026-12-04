# Fix list — 2026-12-02 audit (validated)

- **Baseline:** `565bb89`, clean tree. This list is a specification only: no code changes, commits, data refresh or R2 sync are authorised by it.
- **Provenance:** [2026-12-02-audit-findings.md](./2026-12-02-audit-findings.md) (full register), re-validated by five `openai-codex/gpt-6-luna` reviewer agents. 21 open items — 8 MEDIUM, 13 LOW; no CRITICAL/HIGH. 8 earlier candidates were refuted and are excluded below.
- **Caveats:** SEC-1 is a real sink but the attacker-controlled upstream response is unproven (needs PoC). PERF-2 is MEDIUM on current evidence; it becomes HIGH if a concrete cache/quota limit is demonstrated.
- **Boundary rules:** before changing Hamilton nodes, persistence, bronze/cache or adapters, read `.agents/skills/change-hamilton-pipeline/SKILL.md` and `.agents/skills/change-data-ingestion/SKILL.md`. Keep `LayerWriter` ownership and `STAGE_VARS` in sync.

## Explicit assumptions and project constraints

- **Scale:** all `10×` figures are linear projections from the measured baseline (5.05 GiB cache / 2.45 GiB duplicate → ~50 GiB / ~25 GiB), assuming row count and retained versions each grow 10×; they are not measurements. See the full assumptions list in [2026-12-02-audit-findings.md](./2026-12-02-audit-findings.md).
- **Safety:** SEC-1 assumes a compromised upstream response (exploit unproven); PERF-2 duplication is logical, not byte-identical; sampled addresses are public street/building values.
- **Environment:** Python 3.12 via `uv run`; Bun 1.2.23 from `~/.bun/bin` with `bun install` before frontend work; `bun run build` rewrites `app/public/data/catalog.jsonl.gz` (revert unless authorised); Astro-check baseline 0/0/22.
- **Process:** no commits, data refresh, R2 sync or generated-data changes without explicit owner approval; one worker owns one file set per wave to avoid concurrent writes; uncommitted diffs require the mandatory `reviewer` (gpt-6-luna) pass; implementation uses `hy4-implementer` (hy4-flash), findings validation uses `luna-validator` (gpt-6-luna xhigh).
- **Gate for HIGH:** a finding is promoted to HIGH only with demonstrated capacity/quota failure, broken results or a reachable exploit.
- **Step 1 state:** CONC-3, CORR-2, A11Y-1 and A11Y-2 have uncommitted code changes in the working tree. The mandatory `reviewer` pass returned **no Critical** findings; all reported gates passed. One non-blocking Warning remains: CORR-2 has no root-unmount unit assertion because `app/tests/unit` has no React/DOM harness (no jsdom/testing-library); the cleanup code was reviewed directly and Playwright covers article navigation.
- **Step 3 state:** SEC-1, SEC-2 and CONC-1 are also implemented and reviewed: datagovsg pagination links are parser-validated against an exact-origin allowlist, URA token cache writes are 0o600 with a 0o700 directory, and datagovsg uses thread-local sessions. The reviewer's three Warnings (URL normalization, UUID in cache temp names, directory chmod for pre-existing dirs) were fixed and re-reviewed: all RESOLVED, no new Critical or Warning. The register describes the pre-fix state; a validator reading current source will see the fixes, not the original defects.
- **Baseline diagnostics triage:** 25 findings in untouched `components/ingestion/macro.py` and `geojson.py` (pyright pandas-stub inference + ast-grep source-boundary patterns) were dispositioned as accepted baseline debt so they stop blocking turn checks; they are **hidden, not fixed**. `uv run python scripts/tools/pyright_ratchet.py` still reports 237 recorded errors / 25 files with no growth. A separate authorised change with ledger re-pins is required to remove them.

## Owner decisions (2026-12-02)

- **PERF-2 — option A:** keep published node outputs unchanged; stop embedding the full frame in `validate_*` cache payloads (store metadata/reference) and add retention for superseded `data_version`s. No data refresh in this change.
- **Baseline pyright debt:** owner authorised a work order to fix the 25 triaged findings in `components/ingestion/macro.py` and `geojson.py`, including the evidence-ledger re-pins and edition registry hash updates that source edits require. Publication/sign-off follows the repository edition workflow; no published-data refresh was authorised.
- **No forced refresh now:** do not wipe `data/cache/hamilton`, run a data refresh, or sync to R2. Retention pruning must not be exercised against live data without a separate instruction.

## Wave 1 — correctness, keyboard, reachable cost (start here)

| ID | Sev | path:line | Fix | Done when / gate |
| --- | --- | --- | --- | --- |
| CONC-3 | MED | `src/egg_n_bacon_housing/utils/bronze.py:127,289,291` | Give bronze manifest/parquet temp files pid+tid+uuid-unique names (as in `utils/cache.py:184` / `utils/layer_writer.py:35`) or add a cross-process lock; keep atomic `os.replace`. | Focused test for two writers to the same bronze key; `tests/test_pipeline.py`, `tests/test_pipeline_integration.py`. |
| CORR-2 | MED | `app/src/components/charts/InlineChartRenderer.tsx:104,121` | Return a cleanup from the `useEffect`: `cancelAnimationFrame` for both callbacks and `root.unmount()` for every created root; tolerate StrictMode double-invoke. | Unmount/navigation test asserting no roots or rAF callbacks survive; `bun run test:unit`. |
| A11Y-1 | MED | `app/src/components/dashboard/leaderboard/LeaderboardTable.tsx:125-127` | Make area selection keyboard-operable: focusable control in the first cell or `tabIndex=0` + `role="button"` + Enter/Space handler on the row; retain hover behaviour. | E2E Tab/Enter selects an area and reveals the handoff links; check `LeaderboardDashboard.tsx:614-620`. |
| A11Y-2 | MED | `app/src/components/dashboard/segments/investigate/SegmentAreaTable.tsx:97-99` | Same keyboard path in the Investigate table; remove the `rows[0]`-only keyboard dead end. | E2E keyboard selects a non-first row and updates `activeArea`. |
| SEC-1 | MED | `src/egg_n_bacon_housing/adapters/datagovsg.py:325-332,352,288` | Treat `_links.next` as relative only, or allowlist `https://data.gov.sg` host before `_SESSION.get`; reject absolute URLs from response bodies. | Unit test with a malicious `next` URL asserting no external request; `tests/test_datagovsg.py`. |
| PERF-1 | MED | `app/src/constants/data-urls.ts:19` | Point `planningAreas` at the published `.gz` asset and route both `PriceMap.tsx:273` and `ExplorerMap.tsx:257` through the existing gzip loader; remove the duplicate fetch. | Network assertion: one ~378 KB compressed fetch per map mount; `bun run test:unit`. |
| PERF-2 | MED | `data/cache/hamilton/*`; `src/egg_n_bacon_housing/pipeline.py:143-145,192-208` | Stop embedding the full 1.24M-row frame inside `validate_<node>` cache payloads when the same frame is already cached standalone; store validation metadata/reference instead. Add retention/pruning for superseded `data_version` entries (currently only `scripts/99_cleanup.py:17-26` wipes). | Measure `du -sb data/cache/hamilton` before/after; assert no duplicate DataFrame content hash across cache entries. **Owner decision required** before changing cache semantics or refreshing data. |

## Wave 2 — state, secrets, data handling

| ID | Sev | path:line | Fix | Done when / gate |
| --- | --- | --- | --- | --- |
| CONC-1 | MED | `src/egg_n_bacon_housing/adapters/datagovsg.py:112` | Replace the module-global `requests.Session` with per-thread sessions (`threading.local()`, as in `adapters/onemap.py:43-53`) or per-request use; close sessions on completion. | Test that 4 macro workers do not share a session object. |
| CONC-2 | LOW | `src/egg_n_bacon_housing/utils/cache.py:192-201` | Add single-flight locking per cache key (or accept stampede explicitly and document it); keep the unique temp-file atomic write. | Test two concurrent misses for the same key produce one producer call. |
| CONC-4 | LOW | `src/egg_n_bacon_housing/utils/data_quality.py:74-79,230-257` | Wrap `sqlite3.connect` in `try/finally`/context manager; lock or scope the `_collector` rebind; make parquet publication and quality recording one ordered, recoverable transaction (or record quality first). | Fault-injection test: `_update_baseline` raises → connection closed, no orphan published parquet. |
| SEC-2 | LOW | `src/egg_n_bacon_housing/adapters/ura.py:134`; `src/egg_n_bacon_housing/utils/cache.py:167-168,187` | Write secret-bearing cache entries with mode `0o600` and a `0o700` directory; never persist the derived token in plaintext where avoidable. | Test asserts `stat.S_IMODE(path.stat().st_mode) == 0o600`. |
| PRIV-1 | LOW | `src/egg_n_bacon_housing/utils/geocoding.py:341,437,441`; `adapters/onemap.py:215,228,229`; `utils/cache.py:122,138,172,217` | Redact or hash the address/identifier at all 10 log sites; add a logging filter as a backstop. | Test with a known address asserts no substring appears in captured logs. |
| PRIV-2 | LOW | `scripts/00_sync_data.py:199-208,289-296` | Make the geocache sync set opt-in or age-filtered; replace size-only skip with checksum/manifest comparison for content changes. | Test that a same-size changed cache file is re-uploaded. Do **not** run a real R2 sync. |
| PRIV-3 | LOW | `src/egg_n_bacon_housing/utils/validation.py:114-117`; `components/materialization.py:80-100` | Store only rejected keys + redacted reason in quarantine, or apply a retention deadline to the 7 existing quarantine parquet files. | Test asserts no full row/`input_value` in `_rejection_reason`. |
| PRIV-4 | LOW | `src/egg_n_bacon_housing/utils/cache.py:43,84-94,121-125` | Add a TTL sweep for address-bearing cache entries (or a scheduled cleanup job) instead of read-only expiry; exclude expired files from `00_sync_data.py:173-187`. | Test with an expired file asserts removal by the sweep, not only on read. |

## Wave 3 — maintainability, diagnostics, contrast

| ID | Sev | path:line | Fix | Done when / gate |
| --- | --- | --- | --- | --- |
| ARCH-1 | LOW | `scripts/tools/amenity_impact_evidence.py:137` (+12 siblings) | Extract one shared evidence helper module (`sha256_of`, `canonical_bytes`, `check`, `_r`, `cutoff`, `legacy_claims`) and migrate the 13 copies; keep the 14th divergent script deliberate or converged. | All scripts import the helper; `uv run pytest` evidence tests unchanged. |
| ARCH-2 | LOW | `src/egg_n_bacon_housing/pipeline.py:102-127` | Move the 24 bronze ingest names into the registry as *input* specs or derive the ingest `STAGE_VARS` from one list; add a test that the two cannot drift. | Single source of truth asserted by test. |
| ARCH-3 | LOW | `src/egg_n_bacon_housing/utils/validation_gateway.py:58` | Share bound definitions with the Pydantic schemas (one metadata source) so validators are not re-parsed from `Field` objects; keep the documented limitation only if unavoidable. | Test that a model constraint expressed either way is enforced in sample mode. |
| CORR-1 | LOW | `app/src/utils/gzip.ts:60-66,89` | Fail with a named decompression error instead of decoding raw bytes; validate parsed shape at the boundary (or type-guard in `useGzipJson`). | Test on corrupt gzip asserts a typed error. |
| CORR-3 | LOW | `app/src/hooks/useGzipJson.ts:33-35,104-105` | Runtime-check cache hits against a schema before `as T`; share the check with the fetch path. | Test with wrong-shaped cached value asserts rejection. |
| A11Y-3 | MED | `app/src/components/dashboard/PriceMap.tsx:451,486-490` | Use token colours with ≥4.5:1 on the white tooltip (`globals.css:333-334`), especially 12px momentum text. | Contrast assertion in a unit/e2e check; `bun run astro check` adds no warnings. |

## Not in the fix list — refuted (8)

Edition-registry counts (`edition-registry.ts:151`); unreachable metrics guards (`components/metrics.py:136`); advisory-exception register (`.github/security-audit-exceptions.yml:67-560`); "near-duplicate" Hamilton artifacts as originally claimed — **superseded by PERF-2**, which is content-level, not byte-level; empty credential defaults (`config.py:178-191`); Carto key deploy-only injection (`deploy.yml:48`); hardcoded release switch (`app/package.json:14,16`); `.env.example` TTL divergence (`:28`).

## Verification gates (per AGENTS.md)

- Python/pipeline: `uv run pytest tests/test_pipeline.py tests/test_pipeline_integration.py --no-cov -q`, `uv run pytest tests/test_ingestion.py tests/test_datagovsg.py tests/test_onemap.py --no-cov -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run python scripts/tools/pyright_ratchet.py`, `uv run python scripts/tools/validate_docs_layout.py`, `uv run python scripts/tools/validate_agent_skills.py`, `git diff --check`.
- Frontend: `cd app && bun install` then `bun run test:unit && bun run astro check` (baseline 0 errors / 0 warnings / 22 hints; touched files add none).
- Data boundary: `uv run pytest tests/test_export_app_data.py --no-cov -q`.
- `cd app && bun run build` rewrites `app/public/data/catalog.jsonl.gz`; revert it with `git checkout -- app/public/data/catalog.jsonl.gz` unless a data refresh is explicitly authorised.
- **Known baseline debt, not in this slice:** `components/ingestion/macro.py` and `geojson.py` have 19 pyright errors (pandas-stub inference) plus 6 ast-grep advisories; both files are unchanged in step 1. `uv run python scripts/tools/pyright_ratchet.py` reports 238 recorded errors across 25 files with **no growth**, so these are tracked baseline debt, not regressions from the fix.

## Suggested order of work

1. **Small, independent first slice:** CONC-3, CORR-2, A11Y-1, A11Y-2 — bounded fixes with direct tests, no data or cache semantics changed.
2. **Decide PERF-2 design before coding:** validation payload shape + cache retention policy; it is the only item needing an owner decision and has the largest storage payoff. **Measured today:** 5.05 GiB cache total / 2.45 GiB redundant frame content. The ~50 GiB total / ~25 GiB redundant figures are *linear 10× projections* from the Phase 2 scale lens, not measurements; they assume row count and retained versions each grow 10×.
3. **Network/secret hardening:** SEC-1, SEC-2, CONC-1 — all in `adapters/`, one ingestion-skill pass, one test suite.
4. **Frontend payload path:** PERF-1, then CORR-1/CORR-3 (shared gzip validation boundary).
5. **Data-handling sweep:** PRIV-1 → PRIV-4 → PRIV-3 → PRIV-2, with no live R2 sync and no published-data regeneration.
6. **Low-risk cleanup:** Wave 3 maintainability items, ARCH-1 last (13 coordinated script edits).
