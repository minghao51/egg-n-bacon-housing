# R12 — type-debt work packages (batch 2) — 2026-12-04

- **Slice / F IDs:** R12 (F13) · **Status:** partial — second bounded batch complete locally: **3 test files cleared, 178 → 158 recorded pyright errors, 20 → 17 files**. Still outstanding: required review of this diff, and the `src/` debt remains **blocked** on the specification §6 evidence-pin approval (no sign-off granted, none requested).
- **Baseline SHA / pre-existing changes:** `git rev-parse HEAD` = `dc987d9f1f41b6beaf237af8401fdb13ba714b7a` (unchanged; no commits). The working tree carried all R01–R13 work plus the approved R08/R10d/R11 follow-ups: `git diff --stat` at pickup = **65 files changed, 7002 insertions(+), 1063 deletions(-)**. `pyright-baseline.json` at pickup was **178 errors / 20 files / 144 analysed** (the R10d re-record); it was not reverted, only advanced on top of that value. Nothing pre-existing was restored or overwritten.
- **Scope authorisation:** R12-2, tests only. No `src/`, no app source, no workflow, no asset/data/ledger/edition/hash, no `src/egg_n_bacon_housing/utils/publication_health.py` or its tests. The §8 tracker was **not** updated.

## Reproduction / fresh diagnosis (before any edit)

Active diagnostics were re-measured, not inherited from the batch-1 report:

```
uv run pyright --outputjson          -> 144 files analysed, 178 errors, 20 files, 1 warning
uv run python scripts/tools/pyright_ratchet.py
   pyright ratchet: 178 recorded error(s) across 20 file(s), no growth.      (exit 0)
```

The three authorised targets carried exactly these errors:

| File | before | after |
| --- | ---: | ---: |
| `tests/test_config.py` | **9** | **0** |
| `tests/test_export_app_data.py` | **7** | **0** |
| `tests/test_catalog_generator.py` | **4** | **0** |

Totals: **178 errors / 20 files / 144 analysed → 158 errors / 17 files / 144 analysed**. No other file changed count (per-file diff of the two `pyright --outputjson` payloads, not the aggregate). Against `HEAD`, the recorded baseline moves `218/22/136 → 158/17/144`.

## Decisions

**`tests/test_config.py` (9 → 0).**

- *Six `reportAttributeAccessIssue`* on `settings.parquets_dir` / `l0_dir`…`l5_dir` inside `pytest.raises(AttributeError)`: this is a deliberate negative test ("legacy dirs are gone"), so the attribute names cannot be spelled as attribute accesses. Rather than silence it, the six duplicated blocks became one loop over the six names that **declares the absence to the checker** (`assert legacy not in Settings.model_fields`) and then keeps the original runtime contract (`with pytest.raises(AttributeError): getattr(settings, legacy)`). Coverage is strictly wider than before — the field registry is now asserted as well as attribute access — and nothing typed consumes the `getattr` result.
- *Three `reportArgumentType`* on `layer_dirs={"bronze": …}`: `LayerDirs` is a pydantic `BaseSettings` model, and the tests passed raw dicts whose dict→model coercion pyright cannot see. The dicts became explicit `LayerDirs(...)` construction, which pydantic accepts unchanged (pydantic reuses an instance of the declared field type, so the validated model is identical). **Coverage note:** pydantic's own dict→model coercion is no longer exercised by these three cases; the claims they make (custom nested paths preserved, absolute layer path honoured, custom silver threaded into the writer) are unchanged and still asserted. Rejected alternatives: `Settings.model_validate({...})` and `typing.cast` — the first routes the dict through an `Any` payload that would also swallow a typo'd field name (`Settings` sets `extra="ignore"`), the second is banned by R12.

**`tests/test_export_app_data.py` (7 → 0).**

- *`ModuleSpec | None` (3 errors)*: `spec_from_file_location` can return `None`, and the existing `assert spec.loader is not None` sat *after* `module_from_spec(spec)`. Added `assert spec is not None` and moved the loader assert before use. A missing spec now fails with `AssertionError` at the narrowing assert instead of the old `module_from_spec` error — the same inability-to-load condition, but a deliberately changed exception type and raised earlier/legibly.
- *`Period | NaTType` arithmetic (4 errors)*: the stub types `pd.Period(date, freq=…)` as a union even though a real date always yields a `Period`. Added `assert isinstance(current, pd.Period)` after construction — an explicit, truthful narrowing rather than a cast, and the only behaviour delta is that the impossible NaT case raises `AssertionError` instead of `TypeError` on `- 2`. The test still asserts the real-clock default (`today` not passed).

**`tests/test_catalog_generator.py` (4 → 0).**

- *`ModuleSpec | None` (3 errors)*: the same narrowing as above in `_load_generator`.
- *`x: int = Field(default=None)` (1 error)*: `test_default_none_is_nullable` must model a field declared `int` that carries a `None` default — a real-world sloppy schema, but a class body a type checker must reject. It is now built with `create_model("_M", x=(int, None))`, which produces the **identical** `FieldInfo` (verified: annotation `int`, `default None`, `is_required() False` against the old class body) so the helper's default-`None` branch stays covered with no ill-typed declaration. No `Any` annotation, no cast, no ignore; the local was named `model` so `ruff` N806 stays clean (this was the only lint regression found and it was fixed before verification).

**No residual `Any`/cast/ignore was introduced.** `grep -n "cast(\|type: ignore\|pyright: ignore\|: Any\|-> Any\|\[Any\]"` over the three edited files returns nothing. No `pyrightconfig.json` `ignore` entry was added or removed.

## Evidence / edition / hash impact check

Re-run before and after the edit, using the same method as batch 1.

| Question | Finding |
| --- | --- |
| Are the three files pinned? | **Yes, once each**, in `rs07 absenceScans.universe.scannedFiles` — the snapshot of files whose bytes the producer read. `rs06`, `rs08`, `rs09`, `rs14`, `rs15` contain none of them. |
| Do any `rs07` scan **matches** move? | **No.** None of the three appears in any of the six `rs07` scan blocks' `contentMatches`/`matchedFiles`, the edits add no token those patterns search for (`1.2839`, `103.8513`, `H3 hexagonal`, `resolution 8`, `0.2263`, `0.2341`, `0.4977`, `mrt`), and all three file **names** are unchanged, so the filename scans cannot move either. |
| Do any `rs12` token counts move? | **No.** `rs12 methodRecovery.tokens.hotspot.matchedFiles` records `tests/test_config.py: 6`, `tests/test_export_app_data.py: 13`, `tests/test_catalog_generator.py: 2`; re-measured after the edit: **6 / 13 / 2** (unchanged). |
| Pin delta actually created | `rs07` `tests/test_config.py` 10,482 B / `db410557…` → **10,495 B / `e5e7d837…`**; `tests/test_export_app_data.py` 31,418 B / `de2c3124…` → **31,800 B / `244166a4…`**; `tests/test_catalog_generator.py` 13,329 B / `0e00e791…` → **13,904 B / `ad0098ee…`**. |
| Drift context (not caused by this batch) | Current stale-pin counts against the working tree: `rs06` 25/268, `rs07` **36/452** (3 added here), `rs08` 26/528, `rs14` 1/14, `rs15` 6/16 — all but these three entries pre-date R12. |
| Files/ledgers/assets touched | **None.** No `docs/implementation/artifacts/**`, `docs/analytics/**`, `app/public/**`, `data/**`, hash or attestation was written or regenerated; `git status` shows no change under those paths. |
| Evidence gates | `verify_reporting_baseline.py --assets` exit 0 ("15 frozen sources, 0 live sources, 72 pinned assets… Pass: baseline bytes match") and `check_ledger_citations.py` exit 0 (9 series) — **identical before and after**. |

Re-pinning `rs07` would change its canonical ledger hash and all three MRT-impact edition attestations; that remains an owner-authorised regeneration and was **not** performed.

## Changed files

- `tests/test_config.py` — `test_legacy_dirs_removed` loops over the six legacy names (`Settings.model_fields` absence + `pytest.raises(AttributeError)` on `getattr`); three `Settings(layer_dirs={...})` calls construct `LayerDirs(...)` explicitly.
- `tests/test_export_app_data.py` — `_load_exporter` narrows `spec`/`spec.loader` before use; `test_today_defaults_to_real_clock` narrows `pd.Period` via `isinstance`.
- `tests/test_catalog_generator.py` — `_load_generator` narrows `spec`/`spec.loader`; `test_default_none_is_nullable` builds its model with `create_model`.
- `pyright-baseline.json` — re-recorded in the **same** change set: `totalErrors` 178 → 158, `filesWithErrors` 20 → 17, the three cleared files removed from the map, `filesAnalysed` 144 (accurate; unchanged by this batch). No per-file count raised, no file added.

**Invariants preserved:** no `src/` or app change, Hamilton entry path and medallion ownership untouched, no data/asset/edition/ledger regenerated or re-pinned, no secret read, no commit/deploy/network.

## Tests and gates

Run from the repository root with `uv run`; focused tests first.

| Command | Exit | Result |
| --- | ---: | --- |
| `pytest tests/test_config.py tests/test_export_app_data.py tests/test_catalog_generator.py --no-cov -q` (before) | 0 | 99 passed in 0.81s |
| same (after) | 0 | 99 passed in 0.85s |
| `pytest tests/test_layer_paths.py tests/test_export.py tests/test_logging_config.py --no-cov -q` (broader affected group) | 0 | 48 passed in 1.52s |
| `uv run mypy` | 0 | "Success: no issues found in 46 source files" |
| `uv run ruff check .` | 0 | "All checks passed!" (one N806 from the first `create_model` draft was fixed before this run) |
| `uv run ruff format --check .` | 0 | 147 files already formatted |
| `uv run python scripts/tools/pyright_ratchet.py --write` | 0 | "Recorded 144 files analysed / 158 errors in 17 (pyright 1.1.414)" |
| `uv run python scripts/tools/pyright_ratchet.py` | 0 | "158 recorded error(s) across 17 file(s), no growth." |
| `uv run pyright --outputjson` | 1 | expected: 178 → 158; per-file delta `test_config` 9→0, `test_export_app_data` 7→0, `test_catalog_generator` 4→0 |
| `uv run python scripts/tools/verify_reporting_baseline.py --assets` | 0 | 72 pinned assets verified |
| `uv run python scripts/tools/check_ledger_citations.py` | 0 | "Pass: every cited ledger path resolves." |
| `uv run python scripts/tools/validate_docs_layout.py` | 0 | "Validation passed with no findings." |
| `uv run python scripts/tools/validate_agent_skills.py` | 0 | "Validated 2 required agent skills." |
| `git diff --check` | 0 | no whitespace errors |

Baseline failures: **none** — no gate failed before the change and none was weakened to pass. No frontend build, artifact server, Playwright run, data refresh or network access was needed or performed (no frontend/`src` file touched).

## Remaining debt and next bounded batch

Residual **158 errors / 17 files**. Progress: 218 → 178 (batch 1) → 158 (batch 2).

**Next tests-only batch R12-3 (no sign-off needed, est. 158 → ~100):**

1. `tests/test_features.py` (32) and `tests/test_proximity.py` (16) — pandas `Series | bool` conditional operands; each assertion needs an individual `.all()`/`bool()` decision, so they are their own batch, not a mechanical sweep.
2. `tests/test_feature_transactions.py` (9), `tests/test_metrics.py` (8), `tests/test_school_features.py` (6), `tests/test_hdb_lookups.py` (3), `tests/test_cleaning_validation.py` (2), `tests/test_export.py` (2), `tests/test_property_based.py` (2), `tests/test_contracts.py` (1), `tests/test_dag_smoke.py` (1), `tests/test_validation_gateway.py` (1) — conditional-operand, `columns=Axes`, `Series`-row-to-Pydantic-constructor and `Path | None` classes; expect a few genuine narrowing-vs-fixture judgement calls to be deferred with reasons rather than cast.

**Blocked batch R12-4 — needs §6 evidence approval (75 errors / 5 files):** `utils/data_loader.py` (63, from three lines in `_assign_planning_areas`), `components/metrics.py` (6), `utils/validation.py` (3), `utils/validation_gateway.py` (2), `utils/time_index.py` (1). Each is sha256-pinned in `rs06`/`rs07`/`rs08` (`metrics.py` also `rs09`/`rs12`); a repair re-pins 3–5 ledgers and the same number of signed editions. Also queued there: widening `plausible_project_match(project_name: str, …)` in `utils/geocoding.py` and restoring the `pd.NA` rejection assertion removed from `tests/test_condo_ingestion.py` in batch 1.

## Review

Batch-1 review produced one critical finding (implicit `Any`), resolved in `2026-12-04-r12-implementation-report.md` → *Review disposition*. The batch-2 critical is that no such `Any`/cast/ignore route was taken: the two places where a loosely typed API could have cleared a diagnostic cheaply (`getattr` for absent attributes, `create_model` for the sloppy field) are used only where nothing typed consumes the loose value, and the model fixture was proved to build a byte-identical `FieldInfo` before being adopted. **Review of this diff is still outstanding.**

## Next pickup

Await instruction/review. If review is clean, the exact next task is **R12-3 item 2** (the small residual files, starting with `tests/test_feature_transactions.py` and `tests/test_metrics.py`), leaving `test_features.py`/`test_proximity.py` for a batch of their own. **Do not** start R12-4 without the approval above.
