# Handoff — application reliability (2026-12-04 audit remediation)

- **Written:** 2026-12-04 · **Status:** DRAFT programme. All work orders R01–R13 and findings F01–F21 are **Pending**; this document implements nothing.
- **Baseline:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a` (HEAD at audit time; the planning documents were uncommitted on top of it). Record `git rev-parse HEAD` and `git diff --stat` before you start.
- **Authoritative contract:** [specification and work orders](../docs/plans/2026-12-04-application-reliability-specification.md). This file is navigation and operating summary only — where the two disagree, the spec wins. Keep the F01–F21 and R01–R13 IDs stable. All items start pending; update the specification tracker only with verified completion or an evidence-backed disposition and linked report.
- **Authority:** nothing here or in the spec authorises commits, deployment, data refresh, R2 sync, cache deletion, model promotion or replacement of signed evidence. Implementation happens only under an explicit instruction from the parent/owner, one slice at a time.

## 0. Resume here (default path)

1. Check `git status` first; pre-existing user/planning diffs are not yours to restore or overwrite.
2. Confirm or record the baseline SHA and a clean diff for code files.
3. Run **order 0 — baseline/reproduce** (spec §4): execute the verification contract (§5 below), record current diagnostics, and reproduce at least one failing case per finding you will touch. Deliverable: SHA, diff, diagnostics, failing regression cases.
4. Then implement **R01 only** (scope-safe research map, F01). Stop and report per-slice. Any other slice (R02–R13) needs an explicit instruction naming it.

## 1. What this programme is

The 2026-12-04 conversational application audit found that displayed research-map quantities can inherit unsupported scope labels (F01), publication can bypass failed CI (F02), and further validator, delivery, mobile, navigation and pipeline-health gaps (F03–F21). The spec preserves that audit as actionable work orders in three milestones: reliability (R01–R08 + R11 coverage), UX (adds R09 and remaining R11), operations (adds approved R10 and bounded R12). R13 records each milestone. None of this implies a live deployment.

## 2. Wave queue (spec §4; sequence, not authorisation to run unattended)

| Order | Slice | F IDs | Prerequisites | Est. |
| --- | --- | --- | --- | --- |
| 0 | Baseline/reproduce | — | none | S |
| 1 | R01 scope-safe research map | F01 | baseline | M |
| 2 | R02 mandatory publication gates | F02 | baseline | M |
| 3 | R03 artifact delivery + browser smoke | F03 | R02 integration (serving dev can start earlier) | M |
| 4 | R04 manifest-validation parity | F04–F06 | R03 serving contract | M |
| 5 | R05 last-verified history state | F07 | R04, same component owner | S |
| 6 | R06 mobile explorer + bounded provenance | F08, F15 | R05; avoid shared files with R09 | M |
| 7 | R07 chart-column intent | F09 | baseline (independent) | S–M |
| 8 | R08 public-artifact inventory/scan | F10 | R02–R04 | M–L |
| 9 | R09 context + independent data sources | F16–F18 | R04–R06 | M–L |
| 10 | R10 pipeline health (R10a–R10d sub-slices) | F11, F12, F14, F21 | policy decisions (§4); source fixes independently bounded | L |
| 11 | R11 accessible regression journeys | F19 | R01, R05–R09 | M |
| 12 | R12 type-debt batches | F13 | fresh diagnosis; reconcile `docs/plans/2026-12-02-baseline-debt-work-order.md` | repeated M |
| 13 | R13 truthful runbooks + release closeout | F20 + integration | earlier slices (doc fix may land early) | S–M |

One worker owns a slice's file set; do not run concurrent builds against `app/dist` or edit workflows/loaders in parallel. Read `.agents/skills/change-hamilton-pipeline/SKILL.md` and `.agents/skills/change-data-ingestion/SKILL.md` before touching pipeline/ingestion code (mandatory for R10).

## 3. Approvals and stop conditions (spec §6)

| Decision | Safe default until approved |
| --- | --- |
| Freshness thresholds / required sources / unknown-age policy | Report-only; no invented SLA, no auto-refresh (blocks R10d enforcement) |
| Public inventory + scanner exceptions | Inventory/report in temp fixtures; delete no existing assets (blocks R08 strict rollout) |
| Mobile disclosure layout | Proposed only; validate before/after measurements (blocks R06 UX acceptance, not F08 wrapping) |
| Evidence hash impact from source edits | Stop, report impacted ledgers/editions; never silently re-pin (blocks affected R10/R12 work) |
| Dependency additions | Prefer existing facilities; request approval (optional a11y/scanner tooling) |
| Remote CI/admin changes, live smoke, deploy/rollback | Document and test locally; do not publish |

A failing baseline gate: record the exact command and whether it reproduces pre-change. Fix only authorised slice regressions; never weaken a check. Mark slices **blocked/partial**, never completed, with failing required tests. Refute outdated findings with current code/test evidence but keep their IDs.

## 4. Traps (each cost time or risked integrity at baseline)

- `bun run build` rewrites `app/public/data/catalog.jsonl.gz` — restore with `git checkout -- app/public/data/catalog.jsonl.gz` unless a data refresh is authorised, and never overwrite a pre-existing user diff.
- Bun must be **1.2.23** via `~/.bun/bin` (non-interactive shells need `PATH="$HOME/.bun/bin:$PATH"`); use `bun install --frozen-lockfile`. If `app/bun.lock` rewrites, `git checkout -- app/bun.lock`.
- At baseline `test:e2e:prod` intercepts pack requests and is **not** proof of transport correctness (F03): dev/preview gzip delivery fails while raw-byte serving works. Do not copy R03's proposed future commands into a completion claim before they exist.
- Astro check baseline is 0 errors / 0 warnings but the observed hint count is **19** while `AGENTS.md` quotes 22 — reconcile, don't treat hints as headroom.
- Pyright: 218 recorded errors / 22 files at this baseline (spec §2); the Dec 2 fix list quotes 237/25 for an earlier point — re-measure, don't hard-code either number (R12).
- Hash verification is internal content consistency, never publisher authenticity. Frozen v1 assets, generations, cutoffs, signed editions and model parameters stay frozen; no fabricated attestations.
- Missing-source / verified no-sales / thin sample / limited-display are distinct states — never zeros, never rank a withheld population.
- Never read or print `.env` or secret files; no real upstream acquisition or destructive cache operations. Test with temp files and mocked transports.
- No commits or deploys without a new explicit instruction. Check for user changes before any edit or restore.

## 5. Verification commands (spec §7; run focused failing tests first)

```bash
uv run pytest tests/test_pipeline.py tests/test_pipeline_integration.py --no-cov -q
uv run pytest tests/test_ingestion.py tests/test_datagovsg.py tests/test_onemap.py --no-cov -q
uv run pytest tests/test_bronze.py tests/test_export_app_data.py --no-cov -q
uv run ruff check . && uv run ruff format --check .
uv run mypy && uv run python scripts/tools/pyright_ratchet.py
uv run python scripts/tools/validate_docs_layout.py && uv run python scripts/tools/validate_agent_skills.py
git diff --check

cd app
PATH="$HOME/.bun/bin:$PATH" bun install --frozen-lockfile
PATH="$HOME/.bun/bin:$PATH" bun run test:unit
PATH="$HOME/.bun/bin:$PATH" bun run astro check
PATH="$HOME/.bun/bin:$PATH" bun run validate-data
PATH="$HOME/.bun/bin:$PATH" bun run build
```

Run repository-level commands from the repository root; return there after the `cd app` block. For touched source use active LSP diagnostics, not an empty session cache. For evidence-sensitive changes also run `uv run python scripts/tools/verify_reporting_baseline.py --assets` and `uv run python scripts/tools/check_ledger_citations.py`; report missing local data prerequisites, never regenerate as a workaround. Build root and Pages serially; run the applicable Playwright suite against each artifact server; record commands and exit statuses; stop owned servers/sessions. Each slice needs required project review of the implementation diff — optional architecture advice does not replace it.

## 6. Copy-paste prompt for the next implementation agent

```text
You are implementing one slice of the application reliability programme in
/home/howt/work/egg-n-bacon-housing.

Read first, in order:
1. prompts/application-reliability-handoff.md (this operating contract)
2. docs/plans/2026-12-04-application-reliability-specification.md — your slice's
   work-order section (R01–R13), its acceptance criteria, and §6 decisions
3. AGENTS.md and the matching .agents/skills/ skill files if you touch
   pipeline/ingestion code

Baseline: dc987d9f1f41b6beaf237af8401fdb13ba714b7a. Record git rev-parse HEAD and
git diff --stat before editing; never overwrite pre-existing changes.

Your slice: <R01 | R02 | ... — parent fills in>. Default if none is named:
baseline/reproduce (order 0), then R01 only.

Authorised: implementation of your named slice, its focused tests, and the
verification commands in the handoff §5.
NOT authorised: commits, deploys, data refresh, R2 sync, cache deletion,
regenerating frozen assets/packs, editing signed evidence or hash ledgers,
scheduling workflows, remote CI/admin changes, or starting any other slice.

Rules: preserve the F01–F21 / R01–R13 IDs. All items start pending; change status
only with verified evidence and a linked report. Follow the slice's Accept
criteria literally. Do not weaken gates to pass. If an evidence
hash would change, stop and report impacted ledgers/editions. If a baseline gate
fails, record the exact command and whether it reproduces before your changes.

When done, write the per-slice report (handoff §7 template) and stop.
```

## 7. Per-slice report template (copy into each implementation report)

```markdown
# R<NN> — <title> — <date>

- **Slice / F IDs:** R<NN> (F<NN>…) · **Status:** in progress | partial | blocked | complete
- **Baseline SHA / pre-existing changes:** <sha; list unrelated diffs>
- **Reproduction:** <failing case before the fix, command + output summary>
- **Decisions:** <choices made, alternatives rejected>
- **Changed files:** <paths> · **Invariants preserved:** <which>
- **Tests:** <regression test names, commands, exit statuses/counts, baseline failures>
- **Root/Pages/browser evidence:** <commands, screenshots; interception disclosed if any>
- **Asset/ledger/hash impacts:** <none | list + approvals obtained>
- **Review:** <required review outcome; open limitations>
- **Next pickup:** <exact next task, or "await instruction">
```

## 8. Relationship to historical documents

This programme does **not** supersede wholesale [prompts/handoffs.md](handoffs.md) or the December 2 audit documents ([findings](../docs/plans/2026-12-02-audit-findings.md), [fix list](../docs/plans/2026-12-02-audit-fix-list.md), [baseline debt work order](../docs/plans/2026-12-02-baseline-debt-work-order.md)). Their status claims span earlier baselines, including `565bb89`, and subsequent remediation notes; **revalidate any claim against current source before acting on it** — for example the Dec 2 fix list describes uncommitted Step 1/Step 3 code and a 237/25 pyright count that predate this baseline, and `prompts/handoffs.md` carries RF-era deployment statements. R12 explicitly reconciles with the Dec 2 debt work order; R13 records each finding's disposition without rewriting historical audit text into success claims. Do not change frozen data or evidence records to make this programme's checks pass.
