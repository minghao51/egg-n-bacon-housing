# Agent Notes

## Behavior

- **Analyze first** — Understand code, imports, patterns before changes.
- **Minimal scope** — Only what's needed. No scope-creep refactors.
- **Check skills** — Before any task, check + follow the matching repository skill in `.agents/skills/`.
- **Verify** — Lint + type-check after changes (`uv run mypy` is the gate; `uv run python scripts/tools/pyright_ratchet.py` must report no growth). Frontend: `cd app && bun run test:unit && bun run astro check` (astro-check baseline is 0 errors / 0 warnings / 22 hints; touched files must add none). Data boundary: `uv run pytest tests/test_export_app_data.py --no-cov -q` and `uv run ruff check`.
- **Delete before adding** — When a test is brittle or redundant, fix or remove it rather than adding another alongside.
- **Restore generated data** — `cd app && bun run build` rewrites `app/public/data/catalog.jsonl.gz`; revert it with `git checkout -- app/public/data/catalog.jsonl.gz` unless a data refresh is authorised.
- **No commits** — Never commit unless explicitly asked.

## Stack

- **Package mgr:** `uv`
- **Execution:** `uv run <cmd>` (never `python` directly)
- **Install:** `uv add <pkg>`
- **Sync:** `uv sync`

### Frontend toolchain

- **Runtime:** `bun` **1.2.23**, standalone at `~/.bun/bin`, pinned by `/.bun-version` (matches
  `app/package.json:engines` and the `oven-sh/setup-bun` pin in `ci.yml`/`deploy.yml`). A newer bun
  rewrites `app/bun.lock`; if that happens, `git checkout -- app/bun.lock`.
- **Never** `npm i -g bun`: that copy is bound to one nvm node version and vanishes on `nvm use`.
- **Deps:** `cd app && bun install` before any frontend work (`app/node_modules` is not committed).
- **`bunx`** is the same binary as `bun x` (shim in `~/.bun/bin`); scripts such as Playwright use it.
- Non-interactive shells do not read rc files: use `~/.bun/bin/bun` or prefix
  `PATH="$HOME/.bun/bin:$PATH"`.

## Output

- Concise. Bulletpoints > paragraphs.
- File:line references.
- No preamble/postamble. Answer directly.

## File Ops

- Read before edit. Edit > Write for surgical changes. Edit existing > new files.

## Project Structure

Source code lives in `src/egg_n_bacon_housing/`:

- `config.py` — pydantic-settings configuration
- `pipeline.py` — Hamilton DAG driver
- `components/` — Hamilton DAG nodes (ingestion → cleaning → features → export → metrics)
- `schemas/` — Pydantic models (clean, feature)
- `adapters/` — External API clients (onemap, datagovsg, geocoding)
- `utils/` — Utilities (cache, layer_writer, metrics, etc.)

**Manual data**: ~100MB of CSV/GeoJSON source files in `data/manual/` are stored in **Cloudflare R2** (gitignored). Fetch with `uv run python scripts/00_sync_data.py`; credentials are loaded from the local ignored `.env` or the process environment. See `docs/guides/r2-sync-guide.md`.

**Maintenance scripts**: `scripts/generate_catalog.py` regenerates the data catalog (drives `check_catalog.py` in CI). `scripts/99_cleanup.py` logs cache stats + clears the pipeline cache (`uv run python scripts/99_cleanup.py`).

**Env vars**: Copy `.env.example` to the local, git-ignored `.env`. Pydantic Settings loads it automatically; exported environment variables override values in the file. Never commit or print `.env` or other secret files.

**Implementation ledger**: frontend slices, invariants and commands live in `docs/implementation/` (start with `README.md`). Production now includes `/explore`, `/research/trends` and `/areas/[slug]` alongside the legacy dashboard routes.

**Pipeline vs Analytics**: The Hamilton DAG (`components/`) runs the core automated pipeline from bronze to platinum. Published analytics are maintained in `docs/analytics/` and served with precomputed assets from `app/public/data/`; the retired standalone Python analytics package is not a supported surface.

Data lives in `data/pipeline/` with medallion layers:

- `01_bronze/` — raw immutable data
- `02_silver/` — validated, cleaned data
- `03_gold/` — feature-enriched data
- `04_platinum/` — predictions, exports, metrics

## Tests

Add a test only if you can name the bug it catches. Prefer extending a parametrized
test over adding a new one. Never edit an assertion just to make it pass.

- **Assert public inputs and outputs only.** Private helpers, call order and log text are
  implementation, not behaviour. If a rename of a log message or a facade signature breaks a
  test, that test is wrong.
- **Real objects by default.** Fake only network, clock and vendor APIs. Mocking our own modules
  produces a test that restates the implementation.
- **Never guard an assertion away.** `if not result.empty:` / `assert x is not None` / "nothing
  raised" / passing an unused `tmp_path` makes a test that cannot fail. If it cannot fail for a
  real bug, it is not a test.
- **Invariants beat examples.** e.g. changing future prices must not change past features
  (see `tests/test_property_based.py`).
- **Tolerances, not equalities.** `pytest.approx` / `assert_frame_equal(rtol=...)`; no exact
  float equality and no large snapshots without a stated reason.
- **Levels.** Unit = return and feature maths, calendars, time zones, corporate actions, no
  look-ahead leakage. Integration = ingest → storage → read back on `tmp_path`, schema
  contracts, DAG on a small fixture, source-failure fallback. E2E = ~3–5 CLI runs on a frozen
  dataset checking exit code and output schema. Mark slow and live tests `@pytest.mark.slow` /
  `@pytest.mark.live` so PRs run only the fast set.
- **Coverage is a floor, not a target.** A high threshold buys filler tests. Prefer a modest
  floor plus a stricter check on changed lines.

## Repository Agent Skills

Before changing the Hamilton DAG or its persistence and validation boundaries, read
`.agents/skills/change-hamilton-pipeline/SKILL.md`. Before changing external or
manual-file ingestion, adapters, caching, geocoding, or bronze nodes, read
`.agents/skills/change-data-ingestion/SKILL.md`. If a change spans both areas,
read both skills and apply both checklists.

Pipeline changes must use the supported `main.py` entrypoint, `build_pipeline()`,
`run_pipeline()`, and dependency injection. Use `LayerWriter` for new
silver/gold/platinum outputs; bronze source caches and the validation gateway
retain their existing persistence paths until a dedicated migration. Do not add
a parallel production runner or an ad-hoc persistence path. Changes must keep
`STAGE_VARS`, medallion ownership, schemas, docs, and focused tests aligned.

## Analytics Doc Charting

Analytics tables in `docs/analytics/` render into `app/`, but charts are opt-in only.

Use this marker immediately before a markdown table when a chart should appear in the app:

```html
<div
  data-chart-metadata="true"
  data-chart="comparison"
  data-chart-title="Descriptive chart title"
  data-chart-columns="Column A,Column B"
></div>
```

Rules:

- Leave tables unmarked unless a chart clearly improves comprehension.
- `data-chart` may be `comparison`, `time-series`, or both separated by commas.
- Prefer `data-chart-columns` to limit charts to the few numeric series that matter.
- Do not opt in descriptive tables such as data dictionaries, methodology summaries, file inventories, or risk/mitigation matrices.
- Keep the marker directly adjacent to the target table so the renderer can bind it reliably.
