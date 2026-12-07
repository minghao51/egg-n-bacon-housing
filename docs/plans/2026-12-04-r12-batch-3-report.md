# R12 — type-debt work packages (batch 3, owner-approved `src/` + re-pin round) — 2026-12-04

- **Slice / F IDs:** R12 (F13) · **Status:** complete locally — the approved `src/` batch and ledger/edition re-pin round are verified (**Pyright 158 → 83 errors, 17 → 12 files; the five pinned files 75 → 0**). Required review passed after one duplicate-conversion warning was fixed and evidence re-pinned a second time. One approved item remains deliberately **deferred** (`utils/geocoding.py` NA annotation, see *Decisions*); independent scientific re-attestation of re-pinned artefacts is not claimed. No commit, deploy, data refresh, R2 sync or cache deletion.
- **Approval basis:** owner-approved 2026-12-04 instruction (recorded verbatim as such; no signatory identity is invented anywhere in this change set). Specification §6 "evidence hash changes from source edits" stop condition is lifted for this batch only.
- **Baseline SHA / pre-existing changes:** `git rev-parse HEAD` = `dc987d9f1f41b6beaf237af8401fdb13ba714b7a` (unchanged; no commits). `git diff --stat` at pickup = **72 files changed, 7087 insertions(+), 1097 deletions(-)** (R01–R13 work plus approved R08/R10d/R11 follow-ups). `pyright-baseline.json` at pickup = **158 errors / 17 files / 144 analysed**. Nothing pre-existing was reverted or overwritten.

## Fresh inventory (active diagnostics, before any edit)

```
uv run pyright --outputjson   -> 144 analysed, 158 errors, 17 files, 1 warning
```

| File | before | after |
| --- | ---: | ---: |
| `src/egg_n_bacon_housing/utils/data_loader.py` | **63** | **0** |
| `src/egg_n_bacon_housing/components/metrics.py` | **6** | **0** |
| `src/egg_n_bacon_housing/utils/validation.py` | **3** | **0** |
| `src/egg_n_bacon_housing/utils/validation_gateway.py` | **2** | **0** |
| `src/egg_n_bacon_housing/utils/time_index.py` | **1** | **0** |
| `tests/test_features.py` | 32 | 32 |
| `tests/test_proximity.py` | 16 | 16 |
| `tests/test_feature_transactions.py` | 9 | 9 |
| `tests/test_metrics.py` | 8 | 8 |
| `tests/test_school_features.py` | 6 | 6 |
| `tests/test_hdb_lookups.py` | 3 | 3 |
| `tests/test_cleaning_validation.py` | 2 | 2 |
| `tests/test_export.py` | 2 | 2 |
| `tests/test_property_based.py` | 2 | 2 |
| `tests/test_contracts.py` | 1 | 1 |
| `tests/test_dag_smoke.py` | 1 | 1 |
| `tests/test_validation_gateway.py` | 1 | 1 |
| **total** | **158 / 17** | **83 / 12** |

No file grew. Per-file delta computed from the two `pyright --outputjson` payloads, not the aggregate.

## Source changes (all five approved files)

> **Review follow-up (dedupe fix, applied after the first re-pin round).** Required review found one should-fix warning: the first version of the `data_loader.py` change left the original `pts_lat = pd.to_numeric(pd.Series(lat), …)` / `pts_lon = …` assignments in place and repeated the same conversion inside the new `pd.Series(...)` re-wrap, doubling full-column conversion work in a large-data path. Both duplicate assignments were removed; only the re-wrapped assignments remain, which are the ones that state the Series result type. No behaviour, test or typing-semantics change (`pyright src/…/data_loader.py` → 0 errors, ratchet unchanged at 83/12/144, 239 focused tests pass). Because this edited an evidence-pinned `src/` file again under the owner-approved re-pin round, the affected producers were re-run and the registry/citation pins refreshed from the new bytes — see *Second re-pin round* below.

| File:line | Diagnostic before | Change | Class |
| --- | --- | --- | --- |
| `utils/data_loader.py:106-113` | 63 errors (`notna`/`index`/`to_numpy`/`__getitem__` on `ArrowExtensionArray`, `NAType`, `float`, `ndarray`, …) | a single `pd.Series(pd.to_numeric(...))` re-wrap per column states the Series result once; row selection uses `.loc[mask]` into `valid_lat`/`valid_lon` instead of `pts_lat[mask]` | typing only — same mask, same join inputs, same order |
| `components/metrics.py:136-142` | `reportReturnType` | the test-seam branch maps the bypassed frame into the boundary's extracted-field dict (`{"pa_monthly_metrics": …, "pa_monthly_metrics_quarantine": …}`) instead of returning a bare frame from a `dict[str, pd.DataFrame]` function | **contract conformance** (see below) |
| `components/metrics.py:191` | `reportArgumentType`, 2 × `reportCallIssue` | `df = df.loc[eligible]` | typing only |
| `components/metrics.py:216-220` | `"int" is not iterable`, `to_numpy` on `NDArray` | `kept_months = reindexed.index.to_numpy()[keep.to_numpy()]`; value series use `.loc[keep].to_numpy()` | typing only |
| `utils/validation.py:54-56, 90` | `any`/`sum`/`all` on `bool` | row mask via `df[cols].isna().to_numpy().any(axis=1)`; whole-frame check via `notna_mask.to_numpy().all()` | typing only — same rows/cells, same quarantine records |
| `utils/validation_gateway.py:74` | `reportArgumentType` (DataFrame \| Series → Series) | `series = df.loc[:, field_name]` | typing only |
| `utils/validation_gateway.py:180` | `reportReturnType` | `valid = df.loc[~df.index.isin(...)]` | typing only |
| `utils/time_index.py:26` | `reportReturnType` | `return df.loc[keep]` | typing only |

**The one non-typing change** is `validate_pa_monthly_metrics`: its declared return is `dict[str, pd.DataFrame]` (it is decorated with `@extract_fields({"pa_monthly_metrics": …, "pa_monthly_metrics_quarantine": …})`), but a test seam returns a monkeypatched DataFrame straight through it. `tests/test_metrics.py::…::test_nan_ratio_falls_through_to_default_band` exercises exactly that path, so the branch is real, not dead. The branch now maps the frame into the same two keys, which keeps the declared contract true, keeps the seam working (the node's own `isinstance(result, pd.DataFrame)` guard still handles the extracted mapping), and changes no production path (production always receives a `ValidationResult`). Covered by that named test plus the whole `tests/test_metrics.py` file.

**Invariants preserved:** no change to `main.py → build_pipeline() → run_pipeline() → Hamilton Driver`, to dependency injection, to `LayerWriter`, to medallion ownership, to `STAGE_VARS`, to any schema, or to any persistence path. No parallel runner, no new output. No `Any`, no `typing.cast`, no `# type: ignore`, no `pyright: ignore`, no `pyrightconfig.json` change was introduced (`grep -n "cast(\|type: ignore\|pyright: ignore\|: Any\|-> Any"` over the five files shows only pre-existing `Any` in unchanged signatures such as `model_cls: type[Any]`).

## Ledger / edition re-pin round

Every ledger was regenerated with its own producer (`uv run python scripts/tools/<producer>.py`), never edited by hand. Before each regeneration the pre-repair ledger was copied to `docs/implementation/artifacts/superseded/<name>.pre-r12-repin.json` (the programme's documented drift protocol; 10 copies).

**Field-by-field audit before regeneration** (producer run to a temp file, leaf-by-leaf diff against the committed ledger): every change in every ledger was scan bookkeeping — per-file `path`/`bytes`/`sha256`, scan counts (`filesScanned`, `fileCount`, `scannedFilesReadCount`, `pythonFilesScanned`, `filesWalked`), manifest hashes, line pointers inside match records, and the text pins of artefacts earlier slices edited. **No measured value, coefficient, statistic, p-value, sample size, row count, cutoff or claim disposition moved.** Three ledgers (`rs10`, `rs11`, `rs13`) had pre-existing drift unrelated to source edits; it was also bookkeeping (one count and one `pyproject.toml` pin), and it was re-pinned under the same owner approval. `rs06`/`rs07`/`rs08` also absorbed the 25 pre-existing stale pins recorded earlier in `rs06`/`rs07`/`rs08` from the R01–R11 diffs. `rs15` aggregates the other fourteen ledgers and was regenerated **last**.

| Ledger | Canonical hash before | Canonical hash after |
| --- | --- | --- |
| `rs06-lease-decay-evidence` | 185,740 B / `e5071e8bb695…` | 186,504 B / `19717f287175…` |
| `rs07-mrt-impact-evidence` | 197,467 B / `6279fd81d277…` | 198,983 B / `14d66b95462e…` |
| `rs08-school-quality-evidence` | 241,318 B / `db9ee4066a50…` | 242,290 B / `8bd73110428c…` |
| `rs09-macro-sensitivity-evidence` | 96,351 B / `ae403f11db87…` | 96,351 B / `073857533758…` |
| `rs10-market-segments-evidence` | 103,106 B / `163273c4524b…` | 103,106 B / `4af8d9f18c3a…` |
| `rs11-spatial-autocorrelation-evidence` | 92,531 B / `0f2442ce74c2…` | 92,531 B / `48630874f508…` |
| `rs12-spatial-hotspots-evidence` | 170,945 B / `d9a07e520e75…` | 170,945 B / `49e058cc04b4…` |
| `rs13-causal-inference-overview-evidence` | 87,284 B / `d01d9d5f440a…` | 87,284 B / `04e5081a27b7…` |
| `rs14-price-forecasts-evidence` | 190,694 B / `8d309700ff15…` | 190,696 B / `58f52ae3d6c4…` |
| `rs15-findings-evidence` | 138,901 B / `d0cabbf233ef…` | 138,901 B / `cd523d4c7daa…` |

Unchanged: `rs01` (source inventory), `rs02`, `rs03`, `rs04`, `rs05` — their producers already re-measured byte-identically (`--check` green) and nothing in this batch touched their inputs.

### Second re-pin round (after the review dedupe fix)

The dedupe fix rewrites `utils/data_loader.py`, which is pinned in `rs06`/`rs07`/`rs08`'s scan manifests. The immediately previous re-pinned ledgers were preserved as `superseded/<name>.pre-data-loader-dedupe.json` (4 copies — `rs06`, `rs07`, `rs08`, `rs15` — distinct from and alongside the `.pre-r12-repin.json` copies, none overwritten), then the affected producers were re-run and `rs15` regenerated **last**. `rs09`–`rs14` and `rs01`–`rs05` were re-checked and needed no regeneration (all `--check` green at their first-round bytes).

| Ledger | First-round canonical hash | Second-round canonical hash |
| --- | --- | --- |
| `rs06-lease-decay-evidence` | 186,504 B / `19717f287175…` | 186,504 B / `4c5a19187020…` |
| `rs07-mrt-impact-evidence` | 198,983 B / `14d66b95462e…` | 198,983 B / `e1fc95fa083a…` |
| `rs08-school-quality-evidence` | 242,290 B / `8bd73110428c…` | 242,290 B / `6a1c469bad46…` |
| `rs15-findings-evidence` | 138,901 B / `cd523d4c7daa…` | 138,901 B / `691ba2caa665…` |

Byte counts are unchanged in this round; only the pinned `data_loader.py` bytes/sha (and therefore each ledger's canonical hash) moved. Registry pins refreshed from the new bytes: `artifactSha256` for `lease-decay` (`4c5a19187020…`), `mrt-impact` (`e1fc95fa083a…`), `school-quality` (`6a1c469bad46…`) and `findings` (`691ba2caa665…`) — 12 values, three per edition; `editionSha256` re-recorded for the three texts the citation refresh changed (`lease-decay` `ce8721d0eb31…`, `mrt-impact` `5df280042721…`, `findings` `c024352aeb2b…`); `school-quality`'s text was unchanged. `refresh_ledger_citation.py` rewrote the hash/byte-count citation in four pack headers (`rs06`, `rs07`, `rs08`, `rs15`) and three edition texts (`lease-decay`, `mrt-impact`, `findings`). No attestation metadata was touched in this round either.

**Editions affected (10 of 14 approved):** `lease-decay`, `mrt-impact`, `school-quality`, `macro-sensitivity`, `market-segments`, `spatial-autocorrelation`, `spatial-hotspots`, `causal-inference-overview`, `price-forecasts`, `findings`. Each had its three `artifactSha256` values in `app/src/components/studies/lib/edition-registry.ts` refreshed to the new canonical ledger hash (three identical values per edition, 30 replacements).

**Published text pins:** the repository's supported tool `scripts/tools/refresh_ledger_citation.py --series <slug>` rewrote the ledger citation (hash and byte count) in the seven edition texts and seven evidence-pack headers that carry it — `lease-decay`, `mrt-impact`, `school-quality`, `spatial-autocorrelation`, `spatial-hotspots`, `price-forecasts` edition texts + packs, `mrt-impact`, plus `rs06`/`rs07`/`rs08`/`rs11`/`rs12`/`rs14`/`rs15` packs. Each rewrite is the tool's printed one-line diff: the hash and byte count only, no prose change. The seven affected `editionSha256` values were then re-recorded from the files on disk.

**Attestation handling (reviewer-critical):** only the *pinned hashes* moved. No `name`, `role`, `date`, `statement`, `automated`, `evidencePath` or `preparedBy` field was invented, edited or re-dated. A fresh scientific attestation on the re-pinned artefacts is **not** claimed by this batch; the recorded automated scientific review of the R12 diff is the required project review that follows this report, and the orchestrator records it. `rs15`'s own warning that a "signature is stale" disappears once the register is updated, which is why the register was updated before the final `rs15` regeneration — the ledger is not allowed to bless a stale pin.

**Residual, not fixed:** `docs/implementation/2026-11-20-rs13-causal-inference-overview-evidence.md` carries a citation hash (`d65c…`) that is neither the current nor the previous `rs13` canonical hash; `refresh_ledger_citation.py` refuses it as `NEEDS REVIEW` rather than rewriting it. Recorded here rather than force-fixed, because the truthful correction needs the hash that pack actually meant, which is pre-existing prose history.

## Decisions

1. **`utils/geocoding.py` annotation widening — deferred with evidence (approved item, not implemented).** The removed `pd.NA` assertion in `tests/test_condo_ingestion.py` needs `plausible_project_match(project_name: str, …)` to accept a pandas `NA`. Pandas exposes **no public `NAType`** (`pd.NAType` raises `AttributeError` in the installed version), so the honest options are: `from pandas._libs.missing import NAType` (a private module — an unsupported coupling I will not introduce), widening to `object` (loses the caller contract for a test-only case), or an implicit `Any`/cast (already rejected in batch-1 review). No route is both truthful and non-concealing, so the coverage gap documented in the batch-1 report stands and the NA-input case remains untested.
2. **No ledger hand-editing.** Even the `filesScanned` counts were taken from producer output, not adjusted.
3. **`rs13` pack citation left as `NEEDS REVIEW`** (above) rather than guessing.
4. **`tests/*` pyright debt left untouched** — this batch was authorised for `src/` only; the residual test-file errors are the next tests-only batch.

## Evidence checks

| Check | Result |
| --- | --- |
| All 13 evidence producers `--check` | **13/13 exit 0** (before this batch: 10 failed, including the three in scope) |
| Registry ↔ ledger canonical hashes (all 14 editions) | **0 mismatches** |
| Registry ↔ edition text raw hashes (all 14 editions) | **0 mismatches** |
| `app` unit test `tests/unit/edition-registry.test.ts` | 39 pass / 0 fail, including "the shipped register's evidence pins match the files on disk" |
| `verify_reporting_baseline.py --assets` | exit 0 — 15 frozen sources, 72 pinned assets, "baseline bytes match" |
| `check_ledger_citations.py` | exit 0 — every cited ledger path resolves (9 series) |
| Superseded copies created | 10 (`artifacts/superseded/*.pre-r12-repin.json`) — no prior evidence destroyed |
| Frozen data / v1 assets / cutoffs / model parameters | untouched (`git status` shows no change under `data/`, `app/public/data/`) |

## Verification (exact commands and exit statuses)

| Command | Exit | Result |
| --- | ---: | --- |
| `uv run pytest tests/test_data_loader.py tests/test_time_index.py tests/test_validation.py tests/test_validation_gateway.py tests/test_metrics.py --no-cov -q` | 0 | 97 passed |
| `uv run pytest tests/test_cache_fingerprints.py tests/test_materialization.py --no-cov -q` | 0 | 100 passed |
| `uv run pytest tests/test_features.py tests/test_cleaning_validation.py --no-cov -q` | 0 | 113 passed |
| `uv run pytest tests/test_pipeline.py tests/test_pipeline_integration.py --no-cov -q` | 0 | 35 passed |
| `uv run pytest tests/test_ingestion.py tests/test_datagovsg.py tests/test_onemap.py --no-cov -q` | 0 | 155 passed |
| `uv run pytest tests/test_bronze.py tests/test_export_app_data.py tests/test_export.py --no-cov -q` | 0 | 125 passed |
| `uv run pytest tests/test_data_loader.py tests/test_time_index.py tests/test_validation.py tests/test_validation_gateway.py tests/test_metrics.py tests/test_cleaning_validation.py tests/test_materialization.py --no-cov -q` (final re-run) | 0 | 203 passed, 2 warnings |
| `uv run ruff check .` | 0 | "All checks passed!" |
| `uv run ruff format --check .` | 0 | 147 files already formatted |
| `uv run mypy` | 0 | "Success: no issues found in 46 source files" |
| `uv run python scripts/tools/pyright_ratchet.py --write` | 0 | "Recorded 144 files analysed / 83 errors in 12" |
| `uv run python scripts/tools/pyright_ratchet.py` | 0 | "83 recorded error(s) across 12 file(s), no growth." |
| `uv run python scripts/tools/verify_reporting_baseline.py --assets` | 0 | 72 pinned assets verified |
| `uv run python scripts/tools/check_ledger_citations.py` | 0 | every cited path resolves |
| 13 × `uv run python scripts/tools/<series>_evidence.py --check` | 0 (13/13) | every ledger re-measures byte-identically |
| `uv run python scripts/tools/validate_docs_layout.py` | 0 | "Validation passed with no findings." |
| `uv run python scripts/tools/validate_agent_skills.py` | 0 | "Validated 2 required agent skills." |
| `git diff --check` | 0 | no whitespace errors |
| `cd app && bun test tests/unit/edition-registry.test.ts` | 0 | 39 pass / 0 fail, including "the shipped register's evidence pins match the files on disk" |

**Review-follow-up (dedupe) re-runs — all re-executed after the fix:**

| Command | Exit | Result |
| --- | ---: | --- |
| `uv run pyright src/egg_n_bacon_housing/utils/data_loader.py` | 0 | 0 errors, 0 warnings |
| `uv run pytest tests/test_data_loader.py tests/test_time_index.py tests/test_validation.py tests/test_validation_gateway.py tests/test_metrics.py tests/test_cleaning_validation.py tests/test_materialization.py tests/test_cache_fingerprints.py --no-cov -q` | 0 | **239 passed**, 2 warnings |
| `uv run python scripts/tools/pyright_ratchet.py` | 0 | "83 recorded error(s) across 12 file(s), no growth." (baseline unchanged at 83/12/144 — no `--write` needed) |
| `uv run mypy` | 0 | "Success: no issues found in 46 source files" |
| `uv run ruff check .` / `uv run ruff format --check .` | 0 / 0 | "All checks passed!" / 147 files already formatted |
| 13 × `<series>_evidence.py --check` | 0 (13/13) | every ledger re-measures byte-identically, including the four re-pinned ones |
| registry ↔ ledger and registry ↔ text consistency (15 register rows) | 0 mismatches | canonical ledger hash and `editionSha256` both match disk |
| `uv run python scripts/tools/verify_reporting_baseline.py --assets` | 0 | 72 pinned assets, "baseline bytes match" |
| `uv run python scripts/tools/check_ledger_citations.py` | 0 | 9 series resolve, incl. `findings cited=24 ok` |
| `validate_docs_layout.py` / `validate_agent_skills.py` / `git diff --check` | 0 / 0 / 0 | no findings |
| `cd app && bun test tests/unit/edition-registry.test.ts` | 0 | 39 pass / 0 fail |

No full frontend build, artifact server, Playwright run, deploy, data refresh or network access was performed. The one `bun` invocation is a single unit file, run because the registry is app source.

## Changed files

- `src/egg_n_bacon_housing/utils/data_loader.py`, `src/egg_n_bacon_housing/components/metrics.py`, `src/egg_n_bacon_housing/utils/validation.py`, `src/egg_n_bacon_housing/utils/validation_gateway.py`, `src/egg_n_bacon_housing/utils/time_index.py` — the typed fixes tabulated above.
- `docs/implementation/artifacts/rs06…rs15` (10 ledgers) + 10 `artifacts/superseded/*.pre-r12-repin.json` copies.
- `docs/analytics/editions/{lease-decay,mrt-impact,price-forecasts,market-segments,spatial-autocorrelation,spatial-hotspots,findings}/…/*.md` — citation hash/byte-count refresh only.
- `docs/implementation/2026-11-20-rs{06,07,08,11,12,14,15}-*-evidence.md` — same citation refresh in the pack headers.
- `app/src/components/studies/lib/edition-registry.ts` — 30 `artifactSha256` values (10 editions × 3 sign-offs) and 7 `editionSha256` values re-recorded from disk; no attestation text touched.
- `pyright-baseline.json` — 158/17/144 → **83/12/144** in the same change set; no count raised, no file added.

## Remaining debt and next batch

Residual **83 errors / 12 files**, all in `tests/`: `test_features.py` 32, `test_proximity.py` 16, `test_feature_transactions.py` 9, `test_metrics.py` 8, `test_school_features.py` 6, `test_hdb_lookups.py` 3, `test_cleaning_validation.py` 2, `test_export.py` 2, `test_property_based.py` 2, `test_contracts.py` 1, `test_dag_smoke.py` 1, `test_validation_gateway.py` 1. No `src/` debt remains: Pyright's `src/` tree is clean bar the four pre-existing `pyrightconfig.json` `ignore` entries, which this batch neither added to nor removed.

**Next batch R12-4 (tests only, no sign-off needed, est. 83 → ~30):** `test_proximity.py` and `test_feature_transactions.py`/`test_metrics.py` first (conditional-operand and `Series`-row-to-Pydantic classes, same shapes already fixed in tests), then the single-error residuals; `test_features.py` last as its own batch (32 assertions each needing an individual decision).

## Next pickup

Final review verdict: **approve**. The dedupe fix and second re-pin were confirmed; no implementation step remains. Independent scientific re-attestation of the re-pinned artefacts is not claimed by this programme and remains an owner/scientific-governance action if required.
