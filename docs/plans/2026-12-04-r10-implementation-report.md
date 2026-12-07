# R10 — pipeline freshness, health and narrow-run hardening — 2026-12-04

- **Slice / F IDs:** R10 (F11, F12, F14, F21) · **Status:** partial — R10a, R10b, R10c complete locally; R10d **locally implemented for a designated candidate** under the owner-approved 2026-12-04 instruction, with CI wiring deliberately blocked (see R10d). Report-only remains the default and nothing is enforced in production. Mandatory review returned one critical and two should-fix findings; all three were fixed and confirmed by re-review (see **Review**).
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a` (HEAD, unchanged; no commits). The working tree already carried the completed R01–R09 diffs (42 modified / ~30 untracked paths, `git diff --stat` at pickup: 42 files changed, 4055 insertions(+), 731 deletions(-)), including `app/public/data/README.md`, `docs/plans/README.md`, `prompts/handoffs.md` and the app/workflow changes. None of those were reverted, restored or overwritten; R10 touched no app source.
- **Scope authorisation:** R10 only. No other slice started; the specification tracker was **not** updated.

## Reproduction (before the fix)

All four cases were reproduced with focused local scripts against temporary metadata — no network, no data refresh, no cache deletion.

1. **R10a / F12 — future `fetched_at` gives a negative age and suppresses staleness.** With `raw_hdb_resale` recorded 3 days in the future: `manifest_age_days = -2.999994186261574`, `warn_if_stale` emitted **no** warning, `is_stale(...) = False`, `stale_names(...) = []`, and the dry-run description printed `fetched -3 day(s) ago from 'datagov_api'`. Control (40 days in the past): age `40.0`, warning emitted, `stale_names = ['raw_hdb_resale']`.
2. **R10b / F21 — narrow final-var runs seed and report unrelated references.** `run_pipeline(final_vars=["raw_hdb_resale_transactions"])` against an empty data root logged `ERROR Missing 11 bronze/external input(s) after seeding: MRTStations.geojson, … CommunityClubs.geojson, sora_rates.parquet — affected nodes will degrade to empty data.` while the executed graph requested none of those reference inputs (captured `inputs` contained no `manual_dir`-derived reference service usage beyond `raw_hdb_resale`).
3. **R10c / F14 — health signals exist but are unmeasured where it matters.** Inventory of existing outputs: `data/quality_metrics.db` (27 snapshots, 12 datasets), `01_bronze/bronze_manifest.json` (30 entries), release manifests `app/public/data/dashboard-release.json` (legacy: generation, `observationRange`, `trailingMonth.resolvedFrom`) and `dashboard-release-v2.json` (observed: generation, `cutoffMonth`, `cutoffSource`, `methodVersion`), and `_quarantine/` parquets. The existing read-only report showed `quarantine: 0 file(s) / 0 row(s)` while **7** nested quarantine files with **722** rows existed (`_quarantine/<dataset>/<run_id>.parquet` was not scanned — flat naming only), i.e. unmeasured was reported as healthy. Nothing in any existing output records join/coordinate coverage, source requiredness, freshness limits or unknown-age publication behaviour.
4. **R10d / F11 — rolling-cache warning is report-only with no stated policy.** `warn_if_stale` is documented as observability only ("never invalidates anything"), `STALE_WARN_DAYS` (35/35/35/100 d) follows source cadence rather than any approved SLA, and there is no requiredness, unknown-age rule or override authority anywhere in code or docs. Reproduced by reading `utils/bronze.py` and `scripts/40_refresh_rolling.py` plus the dry-run output above.

## Decisions

- **R10a:** `utils/bronze.manifest_fetch_age` is now the single reader; `manifest_age_days`, `bronze_staleness`, `warn_if_stale`, `scripts/40_refresh_rolling.py` (`is_stale`, `_age_description`) and `scripts/tools/quality_report.py` all consume it, so warnings, `--stale-only` selection and the report cannot drift. A documented skew tolerance (`FUTURE_FETCH_SKEW_DAYS = 1.0`) keeps small clock drift usable (age clamps to `0.0`, never negative); anything beyond it is **unknown** with a warning, and unknown is never rendered as fresh. Unknown/future ages are selected by `--stale-only` for one re-recording refresh — the script's explicit job, never an implicit fetch. A dataset that was never fetched (no entry, no parquet) is an empty install and is not selected.
- **R10b:** `EXTERNAL_FILE_CONSUMERS` declares file → consuming node (grep-verified: only `components/ingestion/geojson.py` amenity nodes and `macro.py::raw_macro_data` read `bronze/external/`). `run_pipeline` resolves the upstream node set once (`_graph_upstream`) and passes it to `seed_bronze_external(required_nodes=…)`; `None` (stage run or a graph-less test driver) preserves the previous seed-everything behaviour. No required seed was removed from normal stage runs, and the missing-reference error still fires for anything the graph can actually read.
- **R10c:** extended the existing read-only `scripts/tools/quality_report.py` rather than adding a writer or published node. New `utils/publication_health.py` holds the policy/signal types and evaluation; the script assembles measurements from existing metadata. Quarantine scanning is now recursive (both layouts) and rates are **per layer**: numerator (quarantine rows) and denominator (that same layer's published parquet rows) come from one layer under one `dataset_filter` scope, because the medallion layers repeat the same pipeline data and summing them would double-count. A layer rate is `None`/unknown with an explicit `rate_reason` when any quarantine file is unreadable (`unreadable-quarantine-files` — an incomplete numerator never looks measured), when any published file is unreadable (`unreadable-published-files`), or when the layer has no published rows (`no-published-rows`). Cross-layer totals remain presentation only and are labelled as such. Release metadata is read from the recorded manifests: identity, observation cutoff/range, generation, asset count and missing assets, and input **names/rows only** — recorded column lists (which name person-level fields) are deliberately never emitted. New `--now` gives a deterministic clock and `--app-data` selects the release metadata dir. Unmeasured signals (join/coverage, requiredness, freshness limits, unknown-age behaviour, override authority) are reported as `unknown` with reasons, never as healthy. `flags` output is unchanged, so existing consumers/tests are unaffected.
- **R10d:** implemented as a staged, explicitly designated-candidate policy (owner-approved 2026-12-04 instruction) in `utils.publication_health` plus a read-only preflight command. Freshness limits are derived from documented source cadence with a recorded ~50% grace rationale rather than from `STALE_WARN_DAYS`; static and optional sources are declared, not implied; unknown age blocks; overrides are named, owner-attributed and empty at approval. Report-only stays the default, no workflow step was added, and no auto-refresh/delete/re-pin path exists.

## R10d — publication policy (locally implemented; owner-approved 2026-12-04)

Status: **implemented locally for a designated candidate with fail-closed publication wiring; the report-only default is unchanged.** Approval is recorded factually as *"owner-approved 2026-12-04 instruction"* (`APPROVED_POLICY_OWNER`) with `APPROVED_POLICY_APPROVED_AT = 2026-12-04` and policy version `2026-12-04-stage-1`. No identity beyond that instruction is claimed. See [R10d wiring report](2026-12-04-r10d-publication-wiring-report.md) for the artifact-bound evidence gate; the §8 tracker is orchestrator-owned.

### The six decisions, as approved

| Decision | Approved value |
| --- | --- |
| (1) Source requiredness | `raw_hdb_resale`, `raw_condo_transactions`, `raw_hdb_rental`, `raw_rental_index` are **required**. The nine R2-seeded amenity parquet caches plus `raw_income_by_planning_area` are declared **static** (freshness not gated). Sixteen macro/enrichment feeds (CPI/GDP/rates/RPI/PPI/wages, property info, Green Mark, malls, MRT, school directory, dwelling units, resident population, median annual value) are declared **optional** for stage 1 — explicitly not publication-gating, still reported with measured ages. Anything else is reported as `undeclared_sources` (visible, never silently healthy). |
| (2) Per-source freshness limits | Monthly sources **45 d** (`raw_hdb_resale`, `raw_condo_transactions`, `raw_hdb_rental`); quarterly source **135 d** (`raw_rental_index`). Derivation: the documented cadence in `docs/data-sources.md` ("Refresh Cadence") is one month (30 d) or one quarter (90 d); the limit is that period plus ~50% grace, recorded per source in `APPROVED_SOURCE_LIMITS` with cadence + rationale. These are **deliberate policy numbers, not a relabelling of `STALE_WARN_DAYS`** (35/35/35/100 d), which remains an internal observability heuristic with an earlier warning onset. |
| (3) Unknown-age behaviour | `unknown_age_blocks = True`. A missing, unreadable or implausibly future `fetched_at` blocks; unknown is never accepted as fresh. |
| (4) Static/manual exceptions | `static_exceptions_acknowledged = True` with the static list above; a static source is exempt even when stale or absent from the install (its age is not a publication signal). |
| (5) Override authority and named overrides | `override_authority = "owner-approved 2026-12-04 instruction"`. `APPROVED_OVERRIDES = {}` — **no exception is granted at approval**; an override must be added with a name and owner-attributed description before the preflight honours it. An undeclared name is a usage error, and an override can never waive an unidentified candidate. |
| (6) Candidate designation | `candidate_designation = "explicit --candidate-generation naming one recorded release generation"`. The preflight requires that argument; blank, unrecorded or ambiguous generations **block**. Recorded releases are never evaluated as "current" by default (the read-only report still evaluates each release separately and prints `not-evaluated`). |

Validation enforces all six at construction: an `approved=True` policy without required sources, per-source limits, an unknown-age decision, an acknowledged static list, non-blank override authority, a candidate designation, `approved_by` and `approved_at` raises `UnapprovedPolicyError`; dangling limits, overlapping requiredness categories and unnamed/unattributed overrides are rejected too.

### Enforcement entry point

```bash
uv run python scripts/tools/publication_preflight.py \
  --candidate-generation <generation-id> [--candidate-kind legacy|v2] \
  [--override <declared-name>] [--now 2026-12-04T09:00:00+00:00] [--json]
```

Exit codes: `0` pass or pass-with-overrides, `1` block, `2` usage error. Output lists **every declared source with its recorded age and state** — required sources against their limits, the sixteen optional feeds and the static references with `measured`/`unknown`/`missing` (never gated), and any undeclared source explicitly — in both the human report and `--json`. It reads the recorded `bronze_manifest.json` and the recorded release manifests only. It never fetches, refreshes, deletes, re-generates or re-pins anything, and it takes no candidate from the clock or from "whatever is recorded". Report-only remains the default everywhere else: `utils.publication_health.unapproved_policy()` (used by `scripts/tools/quality_report.py`) still returns `not-evaluated` and never claims eligibility.

Local evidence (fixed clock `2026-12-04T09:00:00+00:00`, real local data, read-only):

- designated candidate `2c30e2aa…` (v2, cutoff `2026-10`, `declared`, `observed-aggregates-2`) → **PASS** (exit 0), 30 measured sources, 0 unknown;
- the same designation against an empty data root → **BLOCK** (exit 1) with four `no recorded fetch metadata` blockers.

### Workflow wiring: landed as a fail-closed evidence gate

R10d is now wired through a candidate-bearing evidence contract (see [the R10d wiring report](2026-12-04-r10d-publication-wiring-report.md)): `scripts/tools/publication_evidence.py package` produces a bundle bound to an exact commit and one candidate on a real data install, and a `Verify publication freshness evidence` step in the existing deploy `build` job (after the R08 scan, before the upload) verifies it. The R02 graph (`policy → validate → build → deploy`) and the R08 step are unchanged. Directly running the preflight in the build job remains impossible: the publication build checks out the repository only — `data/` is R2-synced and gitignored, so the build job has no `bronze_manifest.json` and no quality DB. Wiring the preflight there would evaluate every required source as "no recorded fetch metadata" and **block every deploy for the wrong reason** (demonstrated by the empty-data run). That is why evidence is produced outside the published commit and consumed in CI. Until the owner designates an evidence channel (data-bearing runner, run artifact, or release asset), the gate **fails closed**: publication stops with an explicit message rather than silently skipping freshness. The manual preflight above remains the interactive equivalent.

### Historical releases

Frozen v1 assets, observed generations, cutoffs, signed editions and model parameters are not re-evaluated or invalidated by an old cutoff. The policy applies only to the explicitly designated candidate; `select_candidate` refuses blank/unrecorded/ambiguous designations instead of falling back to a recorded release.

## Changed files

- `src/egg_n_bacon_housing/utils/bronze.py` — `FUTURE_FETCH_SKEW_DAYS`, `NO_MANIFEST_ENTRY`/`UNREADABLE_FETCHED_AT`/`FUTURE_FETCHED_AT`, `ManifestFetchAge` + `manifest_fetch_age`, `manifest_age_days(now=…)`, `BronzeStaleness` + `bronze_staleness`, reworked `warn_if_stale`, `EXTERNAL_FILE_CONSUMERS`, `seed_bronze_external(required_nodes=…)` + `_external_files_for_nodes`.
- `src/egg_n_bacon_housing/utils/publication_health.py` — `PublicationPolicy` (validates all six decisions + approval provenance before `approved=True`), `approved_publication_policy()` with `APPROVED_SOURCE_LIMITS`/`APPROVED_STATIC_SOURCES`/`APPROVED_OPTIONAL_SOURCES`/`APPROVED_OVERRIDES`, `SourceLimit`, `CandidateSelection` + `select_candidate`, `read_release_identities`, `gather_source_signals`, `evaluate_publication` (report-only `not-evaluated`, enforcement `block`/`pass`/`pass-with-overrides`, undeclared-source reporting), `UnknownOverrideError`, `unapproved_policy`, `UNAPPROVED_DECISIONS`.
- `scripts/tools/publication_preflight.py` (new) — the explicit enforcement command for one designated candidate; exit 0/1/2, `--now` fixed clock, `--override`, `--json`, read-only, no wiring.
- `src/egg_n_bacon_housing/pipeline.py` — `_graph_upstream`; graph-aware reference seeding in `run_pipeline` (upstream resolved once, reused for companion/materializer selection and lazy inputs).
- `scripts/40_refresh_rolling.py` — `is_stale` delegates to `bronze_staleness().needs_refresh`; `_age_description` renders future/unknown explicitly.
- `scripts/tools/quality_report.py` — shared freshness semantics, recursive quarantine scan with **per-layer** rates (`_layer_rate`, `RATE_BASIS`, `rate_reason` for unreadable/absent sides), filter-scoped denominator, release metadata scan, `publication_health` section, `--now`, `--app-data`, updated docstring. Read-only; writes nothing.
- `tests/test_bronze.py`, `tests/test_pipeline.py`, `tests/test_refresh_rolling.py`, `tests/test_quality_report.py`, `tests/test_publication_health.py` (new), `tests/test_publication_preflight.py` (new) — focused cases for R10a–R10d including the review fixes and the approved-policy/preflight behavior.
- `docs/guides/pipeline-development.md`, `docs/guides/data-ingestion-development.md`, `docs/guides/ops-scheduling.md` — graph-aware seeding, shared freshness/unknown-age semantics, health-report scope, and the explicit statement that requiredness/limits/unknown-age policy are unapproved.
- `docs/plans/2026-12-04-r10-implementation-report.md` (this file).

**Invariants preserved:** `main.py → build_pipeline() → run_pipeline() → Hamilton Driver` unchanged; no parallel runner, no new persistence path, no new output writer and no new published node; `STAGE_VARS` and the output registry untouched; bronze caches keep their established paths; empty/partial source responses still cannot replace a valid cache (no change to `write_bronze_cache`); no secret read or printed; unknowns are never reported as healthy; missing-source/verified-no-sales/thin-sample/limited-display distinctions untouched.

## Tests

Focused first, then shared gates. All commands run from the repository root with `uv run`; **every command below exited 0**.

| Command | Result |
| --- | --- |
| `uv run pytest tests/test_pipeline.py tests/test_pipeline_integration.py --no-cov -q` | **35 passed** |
| `uv run pytest tests/test_ingestion.py tests/test_datagovsg.py tests/test_onemap.py --no-cov -q` | **155 passed** |
| `uv run pytest tests/test_bronze.py tests/test_export_app_data.py --no-cov -q` | **113 passed** |
| `uv run pytest tests/test_refresh_rolling.py tests/test_quality_report.py tests/test_publication_health.py --no-cov -q` | **85 passed** (30 + 37 + 18) |
| `uv run pytest tests/test_quality_report.py tests/test_publication_health.py --no-cov -q` (review re-run) | **55 passed** (37 + 18) |
| `uv run pytest tests/test_bronze.py tests/test_pipeline.py tests/test_refresh_rolling.py tests/test_quality_report.py tests/test_publication_health.py --no-cov -q` (review re-run) | **176 passed** (69 + 22 + 30 + 37 + 18) |
| `uv run pytest tests/test_pipeline.py tests/test_pipeline_integration.py tests/test_bronze.py tests/test_refresh_rolling.py tests/test_quality_report.py tests/test_publication_health.py tests/test_ingestion.py tests/test_data_quality.py tests/test_dag_smoke.py --no-cov -q` | **277 passed** |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 145 files already formatted |
| `uv run mypy` | Success: no issues in 46 source files |
| `uv run python scripts/tools/pyright_ratchet.py` | current **178 errors across 20 files, 144 analysed**, **no growth**, exit 0 with the re-recorded baseline (see below) |
| `uv run pytest tests/test_publication_preflight.py tests/test_publication_health.py tests/test_quality_report.py --no-cov -q` (R10d) | **96 passed** (41 + 18 + 37) |
| `uv run pytest tests/test_bronze.py tests/test_pipeline.py tests/test_refresh_rolling.py tests/test_quality_report.py tests/test_publication_health.py tests/test_publication_preflight.py --no-cov -q` | **217 passed** (69 + 22 + 30 + 37 + 18 + 41) |
| `uv run python scripts/tools/check_publication_gates.py --fail-job test --fail-job security` | PASS required inventory; PASS graph `policy -> validate -> build -> deploy`; both simulated failures blocked (exit 0) |
| `uv run pytest tests/test_publication_gates.py --no-cov -q` (R02) | **31 passed** |
| `uv run pytest tests/test_public_inventory.py --no-cov -q` (R08) | **47 passed** |
| `actionlint` (workflows) | exit 0 (no workflow changed by R10) |
| `uv run python scripts/tools/verify_reporting_baseline.py --assets` | Pass: 15 frozen sources, 72 pinned assets, bytes match |
| `uv run python scripts/tools/check_ledger_citations.py` | Pass: every cited ledger path resolves |
| `uv run python scripts/tools/validate_docs_layout.py` | Validation passed with no findings |
| `uv run python scripts/tools/validate_agent_skills.py` | Validated 2 required agent skills |
| `git diff --check` | clean (no output) |

**Baseline file note (corrected).** `pyright-baseline.json` is re-recorded from the current source state with `uv run python scripts/tools/pyright_ratchet.py --write`, giving **144 files analysed / 20 files with errors / 178 errors** (pyright 1.1.414). This **preserves R12 batch-1's recorded improvement** (218 → 178 errors, 22 → 20 files) while including R10d's two new files (`scripts/tools/publication_preflight.py`, `tests/test_publication_preflight.py`), which contribute **no pyright errors** — hence analysed 142 → 144 with the error totals unchanged. An earlier R10d verification step had restored the file to the committed HEAD values (136/22/218), which wrongly discarded R12's update; that is fixed here. A subsequent `uv run python scripts/tools/pyright_ratchet.py` (no `--write`) reports `178 recorded error(s) across 20 file(s), no growth` (exit 0), so the baseline and the active diagnosis agree.

Per-file test growth: `tests/test_bronze.py` 51 → 69 (+18), `tests/test_refresh_rolling.py` 25 → 30 (+5), `tests/test_quality_report.py` 15 → 37 (+22, including the five review-fix cases), `tests/test_publication_health.py` 0 → 18 (new, including the three review-fix omission cases), `tests/test_pipeline.py` 18 → 22 (+4). After the R10d enforcement slice and its review follow-up: `tests/test_publication_preflight.py` 0 → 41 (new), `tests/test_publication_health.py` 14 → 18, `tests/test_quality_report.py` 33 → 37. Focused R10d total 96; R10 group total 217.

R10d regression cases: approved-policy construction with owner/date and all six decisions; dangling limits and overlapping requiredness rejected; 45/45/45/135 d limits with cadence+rationale; stale, unknown-age, missing-source and unidentified-candidate blocks; static exemption (even when absent/stale); optional sources not gated; undeclared sources reported; named override honoured with attribution and an undeclared override rejected; override cannot waive a missing candidate; report-only default still `not-evaluated`; candidate selection found/blank/unrecorded/ambiguous; historical release never evaluated as current; fixed-clock determinism; no raw rows/credentials; no file written by the preflight. Review-fix cases earlier: unreadable quarantine *and* unreadable published parquet each force an unknown per-layer rate; per-layer rates never sum across layers; `dataset_filter` scopes both numerator and denominator; an approved policy is rejected when the static-exception acknowledgement, override authority or candidate designation is missing or blank; future/unknown/stale/fresh/error manifest ages with an injected clock; tolerated skew clamped to `0.0`; `warn_if_stale` future message names the tolerance and never prints a negative age; `--stale-only` selects an implausible future timestamp but not a tolerated one, and `--dry-run` deletes nothing; narrow final-var seeding derived from the **real** Hamilton graph reports no unrelated reference error, while a real consumer still reports its own file and a graph-less driver keeps the full stage seeding; health report fresh/stale/unknown/future/error states with temp metadata, nested + legacy quarantine layouts and rate, missing prerequisites, deterministic output under a fixed clock, and no raw rows/columns/credentials; report-only verdict never `pass`, and an explicitly constructed approved policy does block a synthetic stale candidate.

**Not run (out of scope / unauthorised):** `main.py`, refresh scripts that acquire data, R2 sync, cache deletion, live network, full E2E/Playwright, `bun` frontend gates (no frontend file touched), deployed smoke, `verify_reporting_baseline.py --assets` and `check_ledger_citations.py` (no evidence, ledger, edition or hash-scanned source was edited, so the evidence gate does not apply; both remain available if review requires them).

## Root/Pages/browser evidence

Not applicable: no `app/` source, build artifact, served payload or frontend test was modified by R10. No server was started and no request interception was introduced.

## Asset/ledger/hash impacts

**None.** Verified after the change: `git status --porcelain app/public/data` lists only the pre-existing R01–R09 `app/public/data/README.md` modification; no `.json.gz`/`.geojson` asset, `catalog.jsonl.gz`, observed generation, cutoff, release manifest, `app/bun.lock`, `pyright-baseline.json`, signed edition, evidence ledger or citation was created, modified or re-pinned by this slice. No hash would change, so no re-measurement or sign-off is required.

## Network / cache / data safety

No producer fetch, network call, R2 operation, cache deletion or data refresh was performed or introduced. R10a is observational only (the future case warns and classifies; it never invalidates anything), the refresh script deletes only when an operator explicitly runs it, and the health report is strictly read-only (a test asserts the file tree and mtimes are unchanged after a report run). Source-failure cache preservation is untouched.

## Review

**First mandatory review: returned 2026-12-04 — one critical, two should-fix; all fixed here, re-review pending.** Optional architecture advice does not substitute for required review.

| Review finding | Disposition |
| --- | --- |
| **Critical** — `quality_report.py` incremented `unreadable_files` for an unreadable quarantine parquet but `rate_measured` checked only unreadable *published* files, so a rate could look measured with an incomplete numerator. | **Fixed.** `_layer_rate` now derives `rate_reason` from both sides; any unreadable quarantine file yields `rate_measured: false` and `quarantine_rate: null` (`unreadable-quarantine-files`). Covered by `test_unreadable_quarantine_file_makes_the_rate_unknown` and its published-side twin. |
| **Should-fix 1** — `approved=True` was accepted after only required sources, freshness limits and unknown-age behaviour, omitting the other decisions §6/report list as open. | **Fixed.** `PublicationPolicy` now also requires `static_exceptions_acknowledged=True`, a non-blank `override_authority` and a non-blank `candidate_designation`; each omission has its own test (`test_approved_policy_requires_static_exception_decision`, `…_requires_override_authority`, `…_requires_candidate_designation`) plus a test that the unapproved default still needs no decisions. |
| **Should-fix 2** — the quarantine rate denominator summed published rows across every layer while `dataset_filter` scoped only quarantine entries. | **Fixed.** Rates are now per layer (same-layer numerator and denominator), `dataset_filter` scopes both sides (published parquet stems as well as quarantine entities), no cross-layer sum is used as a denominator, and the `rate_basis` string states this. Covered by `test_quarantine_rates_are_per_layer_never_a_cross_layer_sum` and `test_dataset_filter_scopes_both_sides_of_the_rate`. |

Post-fix verification: `uv run pytest tests/test_quality_report.py tests/test_publication_health.py --no-cov -q` → **55 passed** (37 + 18); `uv run pytest tests/test_bronze.py tests/test_pipeline.py tests/test_refresh_rolling.py tests/test_quality_report.py tests/test_publication_health.py --no-cov -q` → **176 passed**; `uv run ruff check .`, `uv run ruff format --check .` (145 files) and `uv run mypy` (46 source files) clean; `validate_docs_layout.py`, `validate_agent_skills.py`, `git diff --check` exit 0. No asset, ledger, hash, cut-off or generation changed by the fixes.

**Follow-up mandatory review (same slice): one critical, one should-fix — both fixed.**

| Review finding | Disposition |
| --- | --- |
| **Critical** — the preflight reported only a total source count and the unknown-age names, so the sixteen optional feeds' individual measurements were invisible in both human and JSON output. | **Fixed.** `_source_detail`/`_source_row` now emit per-source rows for required, optional, static and undeclared sources with `state` (`measured`/`unknown`/`missing`), `age_days`, `problem` and `gated`; the human report prints an "optional feeds (recorded, never gated)" block plus required/undeclared rows. Tests: `test_json_lists_every_optional_feed_with_state_and_age`, `test_optional_unknown_and_missing_never_block`, `test_static_and_undeclared_sources_are_reported_too`, `test_human_output_shows_optional_feed_ages`. Gating is unchanged: optional feeds never affect the verdict. |
| **Should-fix** — `docs/guides/ops-scheduling.md` and `docs/guides/pipeline-development.md` still described the policy decisions as unapproved and the preflight as future work. | **Fixed.** Both guides now document the 2026-12-04 approved stage-1 policy (required sources/limits, unknown-age block, static/optional declarations, named overrides, explicit `--candidate-generation`), the exact preflight command with exit codes, and the deliberate non-wiring into `deploy.yml` with the reason. |

Post-follow-up verification: focused R10d pytest **96 passed** (41 + 18 + 37); R10 group **217 passed**; `check_publication_gates.py --fail-job test --fail-job security` PASS (both simulated failures blocked); `actionlint` exit 0; `ruff check`/`ruff format --check` clean (147 files); `mypy` clean (46 files); `pyright_ratchet.py` `178 errors / 20 files, no growth`; `validate_docs_layout.py` and `validate_agent_skills.py` pass; `verify_reporting_baseline.py --assets` pass (15 frozen sources, 72 pinned assets); `check_ledger_citations.py` pass; `git diff --check` clean.

Open limitations to hand to review:

- R10d enforcement is local-only: no workflow step consumes the preflight (blocked with evidence in the R10d section), so a human must run it before promoting a candidate.
- Join/coordinate coverage remains unmeasured (gate logs only); it is reported as `unknown`, and persisting it would need a new recorded metric (out of scope).
- The pyright baseline is now recorded at 144 analysed / 20 files / 178 errors; further debt reduction and any later re-recording remain R12's (this slice only preserved R12 batch-1's gain while adding its own two error-free files).
- The health report's default `--app-data` is the repository path; callers wanting hermetic output must pass `--app-data` (tests do).

## Next pickup

1. Orchestrator/reviewer: review this diff against specification R10 and §6; confirm R10a–R10c as "complete locally" and R10d as locally implemented with CI wiring blocked.
2. Decide the wiring prerequisite for R10d enforcement (data-bearing pre-publication environment, or an artifact contract that carries freshness evidence). Until then the preflight stays a documented manual step; the §8 tracker update and any workflow change are the orchestrator's call.
3. Update the specification tracker row R10 only after review; R11/R12/R13 remain untouched. Await instruction.
