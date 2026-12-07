# Pipeline Development Guide

**Status**: Active

This guide defines the supported Hamilton pipeline contract. Production runs
start at `main.py` and use `build_pipeline()` and `run_pipeline()` from
`src/egg_n_bacon_housing/pipeline.py`.

## Stages and ownership

| CLI stage  | Component                 | Responsibility                                   | Output boundary                                         |
| ---------- | ------------------------- | ------------------------------------------------ | ------------------------------------------------------- |
| `ingest`   | `components/ingestion/`   | Acquire source data and normalize it into bronze | `data/pipeline/01_bronze/`                              |
| `clean`    | `components/cleaning.py`  | Clean, validate, and quarantine invalid records  | `data/pipeline/02_silver/`                              |
| `features` | `components/feature_*.py` | Build reusable entities and derived features     | `data/pipeline/03_gold/`                                |
| `export`   | `components/export.py`    | Produce stable and app-facing datasets           | `data/pipeline/04_platinum/` and configured app outputs |
| `metrics`  | `components/metrics.py`   | Produce analytical metrics and summaries         | `data/pipeline/04_platinum/metrics/`                    |

The published contract is declared once in `utils/output_registry.py` via
`PublishedOutputSpec`. The registry drives stage selection, layer ownership,
materializer names, and terminal-result selection. The `all` stage materializes
all 12 registered outputs and returns only the six terminal frames. Use
`--final-var` for a deliberate narrower execution.

## Layer invariants

- Bronze is source-owned and reproducible. Do not apply business rules or
  silently overwrite a valid cache with an empty response.
- Silver is the primary validation boundary.
  `pipeline.large_table_validation_policy` (default `sample`) selects the
  behavior: `sample` runs the vectorized pre-check over **every** row
  (numeric bounds, datetime bounds, string `min_length` — all constraints
  derived from the pydantic models) plus a 10k-row pydantic spot-check;
  sampled rejects are quarantined and **dropped from the published frame**;
  `full` validates every row in deterministic chunks and quarantines
  schema failures, including rows failing required-field checks (they are
  quarantined with a per-row reason, never silently dropped); `fail` runs the
  same full validation and raises instead of persisting when any row is
  invalid. Quarantine files are written once per run under
  `<layer>/_quarantine/<dataset>/<UTC-timestamp>_<uuid>.parquet` with
  `track_quality=False`, keeping their timestamped names out of the quality
  baselines. `scripts/99_cleanup.py` removes only files older than
  `pipeline.quarantine_retention_days` (90 days by default).
- Coordinate coverage is a production quality gate applied per property-type
  segment: `geocoding.min_coordinate_coverage_hdb` (0.7) for HDB,
  `geocoding.min_coordinate_coverage_condo` (0.3) for condo, and the legacy
  `geocoding.min_coordinate_coverage` for any other segment. Under the default
  `fail` policy a run raises naming each failing segment and its coverage;
  the explicit `warn` policy (`geocoding.coordinate_coverage_policy`) warns
  per segment instead.
- Gold transactions require a valid `transaction_date` and canonical `month`
  (`YYYY-MM`) that agree. Production also rejects outputs whose latest
  transaction exceeds `pipeline.max_transaction_age_days` (120 by default).
  Freshness is evaluated against the explicitly injected Singapore
  `pipeline_as_of_date`, which callers can provide to `run_pipeline()` for
  deterministic reruns.
- Transaction grain is one source transaction. HDB and URA have different
  composite business keys and neither exposes a universal transaction ID, so
  coincident sales are not rejected by a speculative cross-source uniqueness
  key; source-specific deduplication is performed during ingestion.
- Gold contains reusable entities and features, not app-specific presentation
  artifacts.
- Platinum contains stable exports, app-facing data, and analytical metrics,
  all validated against pydantic contracts (`HUnifiedRecord`,
  `PaMonthlyMetric`, `AppreciationHotspot`) under the same large-table
  policy. Rejected rows are written by run-specific quarantine materializers
  under each layer's `_quarantine/<dataset>/<run_id>.parquet` path.
- Tracking is opt-in. Install `uv sync --extra tracking` before enabling it;
  enabled tracking without the extra fails immediately with an actionable
  installation message.
- Nodes receive settings, paths, geocoders, and writers through dependency
  injection. Published outputs are persisted in exactly one place:
  `components/materialization.py` expands two `@parameterize` families from
  `utils/output_registry.PUBLISHED_OUTPUTS` — one `materialize_<node>` node
  per registry entry plus one `materialize_<boundary>_quarantine` companion
  per validation boundary — and both write each registry entry through
  `LayerWriter`, so every layer output gets
  the same compression and quality tracking. Computing nodes are
  side-effect-free — validation-gateway calls run with `persist=False` — and
  are therefore safely cacheable; the companion materializers are excluded
  from the Hamilton cache so a cache hit can never skip a write. Bronze source
  caches retain their established self-managed paths through the shared
  `utils/bronze` cache helpers (`read_bronze_cache` / `write_bronze_cache`):
  cache-first, atomic, and empty-guarded so an empty or partial source
  response never replaces a valid cache. Ingestion nodes receive `manual_dir`
  as an injected input and never derive source paths from `bronze_dir`
  traversal.
- Missing published files are recreated by cache-disabled materializers from
  cached computation; the pipeline does not clear the entire Hamilton cache.
  Legitimately empty outputs persist as 0-row parquets, so they never read as
  "missing".
- Runtime reference data and API caching are isolated per execution. `run_pipeline()`
  constructs only the runtime services required by the selected dependency
  graph. Cache and reference services are explicit inputs; no module-global
  configuration is used.
- `RuntimePaths` is the authoritative per-run root contract. It derives the
  configured bronze/external path and the manual/API-cache roots from the
  resolved `data_path`, including nested or absolute layer overrides.
- Bronze static reference files (amenity GeoJSONs, MRT config JSONs, school
  tiers, SORA parquet) are seeded into `01_bronze/external/` at startup from
  `data/manual/` and `data/raw/` by `utils/bronze.seed_bronze_external`.
  Missing files are logged loudly; affected nodes degrade to empty data. When
  the driver exposes its graph, `run_pipeline()` seeds only the files the
  executed graph can read (`EXTERNAL_FILE_CONSUMERS` intersected with the
  upstream node set), so a narrow `--final-var` run no longer reports amenity
  GeoJSONs it never reads (F21). Stage runs and graph-less drivers keep the
  full seed set, so normal runs are unchanged.
- Every bronze fetch-and-write upserts `01_bronze/bronze_manifest.json`
  (`fetched_at`, `source`, row count), and the rolling-window datasets
  (`utils.bronze.STALE_WARN_DAYS`) log a stale warning on cache hits.
  `utils.bronze.manifest_fetch_age` is the single age reader shared by those
  warnings, `bronze_staleness`, `scripts/40_refresh_rolling.py --stale-only`
  and the quality report: a missing entry, an unreadable `fetched_at`, or a
  `fetched_at` more than `FUTURE_FETCH_SKEW_DAYS` (1 day) ahead of the clock
  yields an **unknown** age — never a negative one and never "fresh".
  Freshness metadata is observability only; `--refresh` remains the only
  invalidation, and no warning or report fetches a source.
- Bronze transforms embed documented conventions: income medians use
  grouped-median interpolation inside the median bracket (the open top
  bracket assumes the previous bracket's width, with a per-run log line
  reporting how many planning areas needed that assumption), so
  `median_monthly_income` values intentionally differ from older
  midpoint-based runs.
- Month derivation (`utils.time_index.ensure_month_column`) warns with
  dropped/kept counts when unparseable dates shrink a frame; a frame with
  neither a month nor a date column raises `ValueError` (a schema break, not
  data sparsity).
- `appreciation_hotspots` applies a volume floor
  (`metrics.min_transactions_for_hotspot`, default 5, env
  `METRICS__MIN_TRANSACTIONS_FOR_HOTSPOT`) before ranking: months below the
  floor can neither rank nor distort another month's appreciation baseline.
- Bronze parquets never expire on their own. Use `main.py --refresh` (all
  caches) or `main.py --refresh <glob>` (specific bronze outputs) to force
  re-fetching. Rolling sources can also be refreshed on a schedule — see
  `docs/guides/ops-scheduling.md`.
- Publication policy (R10d). The owner-approved 2026-12-04 stage-1 policy lives in
  `utils/publication_health.approved_publication_policy()`: the rolling
  transaction/rental sources are required with per-source limits derived from the
  documented cadence (45 d monthly, 135 d quarterly, recorded with rationale in
  `APPROVED_SOURCE_LIMITS`), unknown ages block, static/manual references and
  supplementary feeds are declared rather than implied, and overrides must be
  named and owner-attributed (`APPROVED_OVERRIDES` ships empty). Enforcement runs
  only through `uv run python scripts/tools/publication_preflight.py
  --candidate-generation <generation>`, which reads recorded metadata, never
  fetches or refreshes, and refuses blank/unrecorded/ambiguous designations.
  `scripts/tools/quality_report.py` keeps the unapproved report-only default and
  never treats a recorded release as the current candidate. The preflight is a
  manual step for normal operation. Publication consumes a candidate-bearing
  evidence bundle instead: a build checkout has no bronze manifest (data is
  R2-synced and gitignored), so `deploy.yml` verifies the bundle against the
  exact SHA and the built artifact and fails closed until an approved evidence
  channel supplies one.
- Every layer write records a quality snapshot (`data/quality_metrics.db`);
  `_quarantine/` writes are excluded. `scripts/tools/quality_report.py`
  surfaces snapshot trends, anomaly flags, row-count deltas, quarantine
  summaries (both `_quarantine/<dataset>/<run_id>.parquet` and the legacy flat
  naming, with a rate against published rows), bronze freshness, and a
  publication-health section (source ages **and** observation cutoff, output
  generation, row counts/deltas, missingness, quarantine, join coverage,
  missing prerequisites and the publication-policy verdict). `--json` for
  machine use, `--now` for a deterministic clock. It is read-only and not a
  gate: values it cannot measure (join/coordinate coverage, source
  requiredness, freshness limits) are reported as `unknown` with a reason.
  Its policy section stays **report-only** (every release verdict
  `not-evaluated`); the approved stage-1 policy is enforced only through the
  explicit candidate preflight, `scripts/tools/publication_preflight.py
  --candidate-generation <generation>` (exit 0 pass, 1 block, 2 usage error).
  A build checkout has no bronze manifest or quality DB, so deployment consumes a
  candidate-bearing evidence bundle instead: `scripts/tools/publication_evidence.py
  package` (operator, real data) → `verify` step in the deploy `build` job, bound
  to the exact `GITHUB_SHA` and the release manifest inside `./app/dist/data` (the
  published artifact), with source ages advanced to verification time. It fails closed
  until an approved evidence channel supplies the bundle.

## Adding or changing a node

1. Identify the owning stage and its layer contract.
2. Add the node in the owning component module; gold feature nodes are split by
   rental, spatial/location, transaction enrichment, and profile entity domain.
   For ingestion, place source
   transport in an adapter and DAG assembly in `components/ingestion/`.
3. Trace Hamilton dependencies and confirm the module is included by
   `pipeline.py`.
4. Add the output to the registry when it is a supported published output;
   `PublishedOutputSpec` supplies its stage, layer, terminal status, and
   companion materializer. The materialization module expands both companions
   (`materialize_<name>` and its quarantine writer) from the spec via
   `@parameterize`, so adding a published output means adding one
   `PublishedOutputSpec` entry — no hand-written materializer nodes.
   Computing nodes never write layer files themselves.
5. Update schemas, source/lineage documentation, and downstream readers.
6. Add focused tests for the node contract, failure behavior, and persistence.
7. Run the pipeline, ingestion, docs, lint, formatting, type, and agent-skill
   checks listed below.

Do not add a parallel runner, new ad-hoc persistence, or retired standalone
analytics scripts to execute DAG work.

## Definition of done

A pipeline change is complete when its node is reachable through the supported
runner, its layer and schema contracts are documented, its tests cover the
changed behavior, its stage outputs are registered, and focused plus repository
quality checks pass.

```bash
uv run pytest tests/test_pipeline.py tests/test_pipeline_integration.py --no-cov -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run python scripts/tools/validate_docs_layout.py
uv run python scripts/tools/validate_agent_skills.py
git diff --check
```
