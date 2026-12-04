# Findings Register — 2026-12-02 audit

- **Baseline:** `565bb89`, clean tree. Read-only audit; no code or data changed.
- **Provenance:** 8 read-only `hy4-scout` agents gathered 28 candidates; 8 `hy4-worker` agents re-opened exact lines; 5 `openai-codex/gpt-6-luna` reviewer agents re-validated all 20 surviving findings plus the 8 refutations and ran a coverage-gap scan.
- **Result:** 21 open findings (20 validated + PERF-2 restored after content-level inspection): **0 CRITICAL / 0 HIGH / 8 MEDIUM / 13 LOW**. Confidence: 12 CONFIRMED / 7 LIKELY / 1 UNCONFIRMED (needs PoC), plus PERF-2 CONFIRMED. 8 candidates refuted.
- **Fix list:** [2026-12-02-audit-fix-list.md](./2026-12-02-audit-fix-list.md).
- **Implementation status:** this register describes the audited (pre-fix) state. Step 1 fixes for CONC-3, CORR-2, A11Y-1 and A11Y-2 are present as uncommitted working-tree changes and are pending mandatory review; later validators will see the fixed code, not the state described here.
- **Scale figures:** all `10×` numbers in this document are **linear projections from the measured baseline, not measurements**. Current measured state is stated first in every finding.

## Assumptions and project constraints

1. **Baseline/state:** every measurement was taken at `565bb89` with a clean tree. `data/cache/` and `data/pipeline/` are gitignored local artifacts; the audit itself changed no code or data.
2. **Scale projection:** the `10×` figures assume both row counts and retained Hamilton cache versions grow 10× while per-row serialization cost stays constant. They are extrapolations, not observations. The observed values are **5.05 GiB total / 2.45 GiB redundant**; ~50 GiB / ~25 GiB are conditional projections.
3. **SEC-1 threat model:** assumes a compromised or spoofed upstream data.gov.sg pagination response. No attacker-controlled external input to `_links.next` was proven, and no credentials are attached to the session; exploitability is therefore UNCONFIRMED.
4. **PERF-2 equivalence:** duplication was verified by pandas `.equals()` and `hash_pandas_object`, not by byte-identical files. The Hamilton cache is local-only and outside `scripts/00_sync_data.py`'s sync scope; no wrong results are assumed.
5. **Privacy:** sampled address strings are public street/building values; no person-level identifier or external log-shipping path was observed. Absolute claims that every possible input is non-personal are not made.
6. **Toolchain:** Python 3.12 via `uv run`; Bun 1.2.23 from `~/.bun/bin` with `bun install` before frontend work; `bun run build` rewrites `app/public/data/catalog.jsonl.gz` and must be reverted unless a data refresh is authorised; Astro-check baseline is 0 errors / 0 warnings / 22 hints.
7. **Process:** no commits, data refresh, R2 sync or generated-data changes without explicit approval. Hamilton/persistence/ingestion changes must follow both `.agents/skills/change-hamilton-pipeline/SKILL.md` and `.agents/skills/change-data-ingestion/SKILL.md`. Uncommitted diffs receive a mandatory `reviewer` (gpt-6-luna) pass; findings are validated adversarially with `luna-validator` (gpt-6-luna xhigh).
8. **Severity rubric:** HIGH is reserved for demonstrated impact (capacity/quota breach, broken results, reachable exploit). Unproven exploitability is labelled UNCONFIRMED and is never promoted to a confirmed vulnerability.

## Architecture lens (measurements first)

14 evidence scripts / 27,465 tracked lines with 13 copies of the same 5 helpers; 24 hardcoded bronze ingest names vs 12 published registry outputs; 1,456-line edition registry holding 30 editions; 5.05 GiB Hamilton cache with 2.45 GiB of logically duplicated frames. Maintainability: safe change is blocked by duplicated semantics and two sources of truth, not by runtime defects. Scale: 10× team → merge/review bottleneck in edition registry and evidence scripts; 10× sources → unchecked ingest list; 10× data → ~50 GiB cache projection, ~25 GiB of it redundant. No circular imports found; dependency direction (adapters → components → pipeline) holds.

## Findings

### Architecture / design

- **ARCH-1 — LOW — Architecture** — `scripts/tools/amenity_impact_evidence.py:137`
  - Evidence: 14 tracked `*_evidence.py` files, 27,465 lines; 13 files each define `sha256_of`, `canonical_bytes`, `legacy_claims`, `check`, `_r` with byte-identical bodies; no shared evidence-helper module. (A 15th file and 28,281 lines appear only if `.venv` is counted.)
  - Impact: evidence hashing/claim-check semantics have no single owner; a policy change needs up to 13 coordinated edits. Evidence tooling only.
  - Confidence: CONFIRMED.

- **ARCH-2 — LOW — Architecture** — `src/egg_n_bacon_housing/pipeline.py:102-127`
  - Evidence: `utils/output_registry.py:23-52` declares 12 published outputs (no bronze); `pipeline.py` hardcodes 24 ingest names, used at `:140` and `:206`. Registry scope is *published* outputs, so exclusion is by design.
  - Impact: renaming/adding a bronze source must be done in `pipeline.py` plus ingestion nodes with no registry check; 10× sources grows the cache-disable tuple unchecked.
  - Confidence: LIKELY.

- **ARCH-3 — LOW — Architecture** — `src/egg_n_bacon_housing/utils/validation_gateway.py:58`
  - Evidence: 183-line module; `vectorized_precheck` re-parses `Field` metadata; docstring `:64-67` says constraints must be `Field` constraints; 7 src importers plus tests. No current model uses a non-`Field` constraint.
  - Impact: dual representation of the schema contract; a future validator-expressed bound becomes invisible to the sample-mode precheck.
  - Confidence: LIKELY.

### Correctness / code health

- **CORR-1 — LOW — Correctness** — `app/src/utils/gzip.ts:60-66,89`
  - Evidence: 1 empty catch on `DecompressionStream` failure then unconditional `TextDecoder().decode(buffer)`; `JSON.parse(text) as T` unchecked; reachable from `useGzipJson.ts:132`.
  - Impact: corrupt gzip surfaces as an unlabelled `SyntaxError` (gzip magic cannot form JSON) — degraded diagnostics, not silent corruption.
  - Confidence: CONFIRMED.

- **CORR-2 — MEDIUM — Correctness (resource lifetime)** — `app/src/components/charts/InlineChartRenderer.tsx:104,121`
  - Evidence: 2 `createRoot` + 2 `requestAnimationFrame` renders; 0 `root.unmount()`, 0 `cancelAnimationFrame`, 0 cleanup return from the effect ending at `:146`; mounted on `analytics/[slug].astro:226` and archive pages.
  - Impact: island teardown during navigation leaves imperative roots, ResizeObservers and late rAF renders bound to detached DOM; repeated mounts accumulate fibers and DOM references.
  - Confidence: CONFIRMED.

- **CORR-3 — LOW — Type safety** — `app/src/hooks/useGzipJson.ts:33-35,104-105`
  - Evidence: cache `data` typed `unknown`; 2 unchecked `as T` casts on every cache hit; 0 runtime checks.
  - Impact: shape-wrong or stale cache entries reach typed consumers unchecked; the fetch path already has the same assertion.
  - Confidence: CONFIRMED.

### Concurrency / state

- **CONC-1 — MEDIUM — Concurrency** — `src/egg_n_bacon_housing/adapters/datagovsg.py:112`
  - Evidence: 1 process-wide `requests.Session` used at `:130,174,194,288`; comment `:110-111` claims single-threading; `macro.py:205,341` runs 4 workers; `onemap.py:43-53` isolates per-thread sessions.
  - Impact: workers share cookie jar, headers and connection pool; intermittent connection/response anomalies. Plain GETs cap severity.
  - Confidence: CONFIRMED.

- **CONC-2 — LOW — Concurrency** — `src/egg_n_bacon_housing/utils/cache.py:192-201`
  - Evidence: unlocked `get → func() → set`; `geocoding.py:460` runs 5 workers; duplicate addresses share `onemap_search:{address}`; writes use pid+tid-unique temp files and `os.replace` (`:177-190`), so no torn files.
  - Impact: cache stampede — redundant OneMap calls burn quota; last writer wins. No corruption.
  - Confidence: LIKELY.

- **CONC-3 — MEDIUM — Resource lifetime** — `src/egg_n_bacon_housing/utils/bronze.py:127,289,291`
  - Evidence: fixed `.tmp` names (manifest `:127`, parquet `:289`); `_MANIFEST_LOCK` at `:68` is process-local and covers only `record_bronze_fetch`; parquet write/replace unlocked; `main.py:102` and `scripts/40_refresh_rolling.py:290` are separate processes.
  - Impact: overlapping runs can interleave writes to the same `<name>.parquet.tmp`, publishing a truncated bronze parquet or failing the second `os.replace`.
  - Confidence: CONFIRMED.

- **CONC-4 — LOW — State / cleanup** — `src/egg_n_bacon_housing/utils/data_quality.py:74-79,230-257`
  - Evidence: module-global `_collector` rebound without a lock; 3 `sqlite3.connect` sites with no `try/finally`; baseline read-modify-write; `utils/layer_writer.py:149` publishes parquet before `:161` records quality.
  - Impact: on `_update_baseline` failure the connection leaks and the published parquet has no quality row. Hamilton is single-threaded, so the race matters mainly across overlapping processes/test isolation.
  - Confidence: LIKELY.

### Security

- **SEC-1 — MEDIUM — SSRF (OWASP A10)** — `src/egg_n_bacon_housing/adapters/datagovsg.py:325-332,352,288`
  - Evidence: response `_links.next` followed verbatim when it starts with `http`; no host/scheme allowlist; offset check only applies when an offset is present. Chain: `main.py → datagov.py:110/181, macro.py:231, geojson.py:407 → _SESSION.get`.
  - Impact: a compromised upstream response can redirect the runner to an internal/metadata URL. No direct external input reaches the field; no credentials attached.
  - Confidence: **UNCONFIRMED — requires PoC** (sink and caller chain CONFIRMED; attacker control unproven).

- **SEC-2 — LOW — Secret handling** — `src/egg_n_bacon_housing/adapters/ura.py:134`
  - Evidence: refreshed bearer token persisted as plain JSON via `CacheManager.set`; `utils/cache.py:167-168` uses `open(path,'w')` and `os.replace` at `:187`; no `chmod`/`umask`/`0o600` in `src`.
  - Impact: under umask 022 on a multi-user host, a live token is mode 0644 in a 0755 cache dir. Requires local filesystem access and configured credentials.
  - Confidence: LIKELY.

### Privacy / data protection

- **PRIV-1 — LOW — PII in logs** — `src/egg_n_bacon_housing/utils/geocoding.py:341,437,441`
  - Evidence: 10 unredacted sites log raw addresses or address-bearing URLs/identifiers (`onemap.py:215,228,229`; `cache.py:122,138,172,217`); `logging_config.py:74-85` sinks.
  - Impact: street/building strings reach operator stdout, CI logs and cron-redirected files, including retry paths. No person-level identifiers were found in the sampled data.
  - Confidence: CONFIRMED (code sites); LIKELY (blanket non-personal characterization).

- **PRIV-2 — LOW — Data flow across trust boundary** — `scripts/00_sync_data.py:199-208,289-296`
  - Evidence: 2 of 3 sync sets enabled by default (manual + geocache); 17,353 flat cache files; contents include OneMap `ADDRESS`/`SEARCHVAL`/`POSTAL`; size-only skip. TLS concern refuted (HTTPS endpoint, botocore default verification).
  - Impact: address-bearing cache is backed up to credential-protected project R2 by default; same-size content changes are missed.
  - Confidence: LIKELY.

- **PRIV-3 — LOW — Retention of rejected records** — `src/egg_n_bacon_housing/utils/validation.py:114-117`
  - Evidence: quarantine appends the full source row plus `str(ValidationError)`, which embeds `input_value`; `components/materialization.py:80-100` persists it to `_quarantine` parquet; 7 such files exist locally; `99_cleanup.py:28-38` provides retention cleanup.
  - Impact: a second local copy of block/street/price data in gitignored artifacts; no external publication path found.
  - Confidence: CONFIRMED.

- **PRIV-4 — LOW — Retention policy** — `src/egg_n_bacon_housing/utils/cache.py:43,84-94,121-125`
  - Evidence: 24h default TTL; expired entries are unlinked only when that key is read; no scheduled TTL sweep; 17,353 flat cache files remain on disk and are eligible for `00_sync_data.py:173-187` upload; manual full wipes exist.
  - Impact: expired address-bearing cache accumulates and is eligible for routine sync. Reads fail closed on expiry.
  - Confidence: CONFIRMED.

### Performance / operating cost

- **PERF-1 — MEDIUM — Network cost** — `app/src/constants/data-urls.ts:19`
  - Evidence: `planning_areas.geojson` = 2,092,229 bytes vs published `.gz` = 378,569 bytes (5.53×); `PriceMap.tsx:273` fetches uncompressed, `ExplorerMap.tsx:257` fetches the same URL again; other maps use `.gz`.
  - Impact: map mounts transfer 2.09 MB instead of 0.38 MB; views mounting both maps pay twice. HTTP compression by server/proxy may reduce actual wire size.
  - Confidence: CONFIRMED.

- **PERF-2 — MEDIUM — Cache artifact duplication** — `data/cache/hamilton/`; `src/egg_n_bacon_housing/pipeline.py:143-145,192-208`
  - Evidence: `data/cache/hamilton` = 5,420,929,308 bytes / 5.05 GiB; 5 largest artifacts = 4,392,457,947 bytes. The 1,236,411×97 `transactions_enriched` frame is present **3 times** (standalone `L6PlNhQT…` plus inside both `validate_transactions_enriched` dicts `NTclE1fGWZ…` and `cfDCLam_a5pT…`), with identical `.equals()` and `pd.util.hash_pandas_object` hashes; the two validation versions differ only in a 104-row quarantine frame. `unified_dataset` (1,236,310×97) is present twice. Distinct SHA-256 per file, but **~2,635,590,012 bytes / 2.45 GiB of logically duplicated frame content**. Files are pickle protocol 4 (`80 04 95`), not Parquet (`PAR1`). No automatic version pruning — only `scripts/99_cleanup.py:17-26` and `scripts/40_refresh_rolling.py:189-200` under `--all`.
  - Impact: local storage and cache-scan cost. **Measured today:** 5.05 GiB total / 2.45 GiB redundant. **Linear projection only** at 10× data or 10× retained runs: ~50 GiB total / ~25 GiB redundant. No wrong results — reads are content-addressed and fail closed. Escalates to HIGH only with a proven quota/capacity failure or sustained unreclaimed growth.
  - Confidence: CONFIRMED (content hashes); independent gpt-6-luna severity MEDIUM (0.87).

### Accessibility

- **A11Y-1 — MEDIUM — Keyboard operability** — `app/src/components/dashboard/leaderboard/LeaderboardTable.tsx:125-127`
  - Evidence: 1 `<tr>` template with mouse handlers, 0 `tabIndex`/`role`/`onKeyDown`/focusable child; rendered at `LeaderboardDashboard.tsx:614-620`; no alternative area selector.
  - Impact: keyboard users cannot select a planning area, so map sync, detail panel and handoff links are unreachable (WCAG 2.1.1).
  - Confidence: CONFIRMED.

- **A11Y-2 — MEDIUM — Keyboard operability** — `app/src/components/dashboard/segments/investigate/SegmentAreaTable.tsx:97-99`
  - Evidence: same pointer-only `<tr>`; rendered at `InvestigateTab.tsx:236-243`; no keyboard path in the component tree; `rows[0]` is the fallback.
  - Impact: keyboard users are locked to the first area and cannot inspect other areas' evidence or links.
  - Confidence: CONFIRMED.

- **A11Y-3 — MEDIUM — Contrast** — `app/src/components/dashboard/PriceMap.tsx:451,486-490`
  - Evidence: `text-yellow-600` = 2.938:1 and `text-green-600` = 3.296:1 on the white tooltip (`globals.css:333-334`), below WCAG AA 4.5:1; 12px momentum and 14px growth text.
  - Impact: map tooltip movement signals unreadable for low-vision users; compounded by non-focusable polygons.
  - Confidence: LIKELY.

## Refuted candidates (8/28)

Edition-registry counts (`edition-registry.ts:151`: actual 30 editions); unreachable metrics guards (`components/metrics.py:136` — documented test seam); advisory-exception register (`.github/security-audit-exceptions.yml:67-560` — governed triage, no reachable untrusted input); "near-duplicate Hamilton artifacts" as first claimed — **refuted at byte level, superseded by PERF-2 at content level**; empty credential defaults (`config.py:178-191` — guarded consumers); Carto key deploy-only injection (`deploy.yml:48` — keyless fallback); hardcoded release switch (`app/package.json:14,16` — deterministic selector); `.env.example` TTL divergence (`:28` — template not loaded by CI, intentional cache design).
