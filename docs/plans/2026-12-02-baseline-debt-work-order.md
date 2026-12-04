# Work order — baseline type debt in ingestion (2026-12-02)

**Owner decision:** authorised. **Data refresh / R2 sync / catalog regeneration:** not authorised. **Publication:** this work may change signed evidence hashes; new publication attestations must be given by the owner, not fabricated.

## Objective

Remove the 25 triaged baseline diagnostics in `src/egg_n_bacon_housing/components/ingestion/macro.py` (19 pyright errors + 1 ast-grep warning) and `geojson.py` (4 pyright errors + 5 ast-grep errors) without changing runtime behaviour or published data. They are currently hidden by dispositions (not fixed); `uv run python scripts/tools/pyright_ratchet.py` records 237 errors / 25 files with no growth.

## Source-fix rules

1. Prefer `typing.cast`, typed intermediate variables and explicit narrowing so the AST after stripping casts is identical and no executable expression or control flow changes. The 2026-11-24 precedent re-pinned nine ledgers after cast-only edits with no coefficient, statistic, p-value, sample size, row count, cutoff or disposition change.
2. The ast-grep findings are different: `unchecked-throwing-call-python` (geojson.py:172,173,380,428,429) and `unchecked-numeric-parse-python` (macro.py:139) require real boundary handling. Keep the existing source-failure translation contract; do not convert expected source failures into silent fallbacks.
3. `macro.py:299` (`Timestamp | NaTType`) needs explicit narrowing, not a cast that hides a real `NaT` case.
4. Format all edited source before re-pinning: whitespace moves file-hash pins.

## Evidence-ledger surface (6 ledgers, 6 signed editions)

| Series | Ledger | Pin surface | Regeneration tool |
| --- | --- | --- | --- |
| rs06 lease-decay | `docs/implementation/artifacts/rs06-lease-decay-evidence.json:1264,1269` | scanned-file sha256 | `uv run python scripts/tools/lease_decay_evidence.py` |
| rs07 mrt-impact | `.../rs07-mrt-impact-evidence.json:2528,2533` | scanned-file sha256 | `uv run python scripts/tools/mrt_impact_evidence.py` |
| rs08 school-quality | `.../rs08-school-quality-evidence.json:2150,2155,5104,5109` | two manifest surfaces | `uv run python scripts/tools/school_quality_evidence.py` |
| rs03 temporal-evolution | `.../rs03-temporal-evolution-evidence.json:64` | line + quote citation | `uv run python scripts/tools/temporal_evolution_evidence.py` |
| rs05 facility-premiums | `.../rs05-facility-premiums-evidence.json:1482,1488` | line + quote citations | `uv run python scripts/tools/facility_premiums_evidence.py` |
| rs12 spatial-hotspots | `.../rs12-spatial-hotspots-evidence.json:4075,4152` | token matches | `uv run python scripts/tools/spatial_hotspots_evidence.py` |

Canonical ledger hash (used by `edition-registry.ts` sign-offs) is `sha256(json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n")`, **not** the raw-byte hash. `refresh_ledger_citation.py` hashes raw bytes for dated text citations; review its `NEEDS REVIEW`/`STALE` output.

## Sign-off constraint

Six approved editions (lease-decay, mrt-impact, school-quality, temporal-evolution, facility-premiums, spatial-hotspots) carry three attestations each (source/scientific/publication) on the old canonical hashes. A re-pin changes all three `artifactSha256` values per edition. Precedent (`docs/implementation/2026-11-24-ledger-repin-review.md`) re-dated only the scientific sign-off after an independent review and kept source/publication dates. The scientific seat is independent and cannot be self-attested; the owner's blanket delegation from 2026-11-20 covered the original sign-off, not a new hash. Record verbatim statements, reviewer identity, date and `evidencePath`; do not invent them.

## Order of work

1. Source fixes in `macro.py` / `geojson.py` (cast-only where possible, real handling for ast-grep sites) + focused tests.
2. `uv run pyright --outputjson`; `uv run python scripts/tools/pyright_ratchet.py --write` **in the same commit** as the source fix (the gate fails on improvement while the baseline is stale).
3. Verify runtime-equivalent output with existing pipeline/evidence tests; confirm no published data changed.
4. Format first, then regenerate the six ledgers; verify canonical hashes against the registry.
5. Run `refresh_ledger_citation.py` per affected series and update the dated edition packs/texts.
6. Update `app/src/components/studies/lib/edition-registry.ts` sign-off hashes and the dated sign-off records; obtain owner publication attestation before claiming editions signed.
7. Gates: `uv run python scripts/tools/check_ledger_citations.py`, `uv run python scripts/tools/verify_reporting_baseline.py --assets`, `cd app && bun run test:unit`, `bun run astro check`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run python scripts/tools/pyright_ratchet.py`, `git diff --check`.

## Files owned by this work order

`src/egg_n_bacon_housing/components/ingestion/macro.py`, `geojson.py`, `pyright-baseline.json`, the six ledgers and their dated evidence texts/edition packs, `app/src/components/studies/lib/edition-registry.ts`, and six sign-off records. No other source or generated data.

**Baseline drift note:** the re-recorded baseline moves 238/25 → 218/22 because 19 pyright errors in the two owned files were removed. `filesAnalysed` 134 → 136 comes from the two new PERF-2 files (`src/egg_n_bacon_housing/utils/hamilton_cache.py`, `tests/test_hamilton_cache.py`), and the `tests/test_ura.py: 1 → 0` entry reflects an unrelated pre-existing annotation fix in the earlier SEC-2 slice; neither is hidden drift from this work order.
