# R10d — publication-environment wiring of the approved freshness policy — 2026-12-04

- **Slice / F IDs:** R10d (F11, F12) · **Status:** wired, **fail-closed by design** — the gate is in the publication path and cannot be skipped, but no approved evidence channel exists yet, so a push-triggered deploy blocks until the owner supplies one. No remote admin setting was invented, no workflow job was renamed and no build/deploy was run.
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a` (unchanged; no commits). The working tree carries the R01–R13 diffs; R10d touched only its own files plus one step inside the existing deploy `build` job.
- **Authority:** owner instruction granting the remaining R10d requirement (safe publication-environment wiring); specification §5 R10/§6/§7; [R10 report](2026-12-04-r10-implementation-report.md) (policy values and the six decisions); [remote evidence handoff](2026-12-04-remote-evidence-handoff.md) §3.2.
- **§8 tracker:** deliberately not updated (orchestrator-owned).

## 1. The problem this slice solves

The approved policy was enforced only by a manual preflight against a real data install. Running `publication_preflight.py` in `deploy.yml` directly is unsafe: the publication checkout has no `data/` (R2-synced, gitignored), so every required source reads "no recorded fetch metadata" and the run **blocks every deploy for the wrong reason** (measured in R10: an empty data root yields four `no recorded fetch metadata` blockers, exit 1).

A gate is only worth having if it can be satisfied honestly *and* cannot be satisfied falsely. The design therefore separates **evidence production** (needs data) from **evidence consumption** (runs in CI, needs only the bundle and the built artifact).

## 2. Design: a small candidate-bearing evidence contract

New stdlib-only tool `scripts/tools/publication_evidence.py`, two subcommands:

| Subcommand | Where | What it does |
| --- | --- | --- |
| `package --sha <commit> --candidate-generation <gen> [--candidate-kind] [--data] [--app-data] [--now] [--override] --out <path>` | operator, real data install | Evaluates the approved policy for **one explicit candidate** (never a default/latest) and writes a JSON bundle: `sourceSha`, candidate identity (`kind`, `generation`, `cutoffMonth`, `cutoffSource`, `methodVersion`, missing assets), every source's recorded `state`/`ageDays`/`problem`, the policy version/limits, and the verdict. Ages and states only — no raw rows, addresses or credentials. |
| `verify --bundle <path> --sha <GITHUB_SHA> --artifact ./app/dist/data [--verified-at ISO]` | publication path | Fails closed unless the bundle exists, its `sourceSha` **equals the exact commit being published**, its candidate is **uniquely present in the release manifests inside the artifact being uploaded** (`app/dist/data`, the directory `upload-pages-artifact` publishes), no release asset is missing, and the policy verdict **re-derived from the bundle's own rows, advanced from package time to verification time**, passes. A bundle that claims PASS while recording a stale, aged-out or unknown required source is rejected. |

Why this shape:

- **No implicit "latest".** The candidate is designated explicitly on both sides; the verifier never scans for "the current release".
- **Tamper-resistant.** The verdict is recomputed from recorded rows with the same `evaluate_publication` used everywhere else, so editing the `verdict` field alone cannot produce a pass.
- **Artifact-bound.** The bundle is checked against the release manifest **inside the artifact being uploaded** (`./app/dist/data`, the exact directory `actions/upload-pages-artifact` publishes — not the `app/public` source tree), so evidence for an older generation cannot authorise a newer artifact and a stale source tree cannot stand in for the built one.
- **Aged at verification.** A packaged age is a snapshot, not a promise: `verify` adds the elapsed time between the bundle's `producedAt` and the verification clock (`--verified-at`, default the wall clock) to every measured source before re-deriving the verdict. Evidence that sat unused long enough for a source to cross its limit **fails**, so a just-in-time PASS cannot be replayed later.
- **Stdlib only.** Both subcommands import only `utils.publication_health` (stdlib-typed), so the gate runs under `uv run --no-project --python 3.12`, exactly like the R08 inventory gate — no project dependencies in the build job.
- **Not a pipeline output.** The bundle is an operator artifact; no `LayerWriter`, no registry entry, no published node, no medallion path.

## 3. Exact workflow change

One step added to the **existing** `build` job, after the R08 inventory scan and immediately before `actions/upload-pages-artifact`:

```yaml
      - name: Verify publication freshness evidence
        run: |
          set -euo pipefail
          uv run --no-project --python 3.12 python scripts/tools/publication_evidence.py verify \
            --bundle publication-evidence/candidate.json \
            --sha "${GITHUB_SHA}" \
            --artifact ./app/dist/data
```

Properties held deliberately:

- **No new job** — `check_publication_gates.py` still reports `policy -> validate (calls ci.yml) -> build -> deploy`, and `list(deploy.yml.jobs) == [policy, validate, build, deploy]` is asserted by a test.
- **R08 stays before the upload** and now sits before this gate too; a test pins both orderings.
- **No escape hatch** — no `if:`, no `continue-on-error`, no shell fallback that could succeed without evidence.
- **Binds the published artifact** — the verifier reads `./app/dist/data`, the same directory `actions/upload-pages-artifact` uploads, so the check covers what is actually published rather than the checked-in source tree.
- **Manual dispatch and exact-SHA assertions untouched**: `policy` still rejects any ref other than `refs/heads/main`, and `build` still asserts `git rev-parse HEAD == GITHUB_SHA` before anything is uploaded.
- **No remote admin setting invented** — no repository variable, secret, environment or API call was added.

## 4. Wiring decision: landed, and it fails closed

The gate is live. Because a bundle **cannot contain the SHA of the commit that carries it**, evidence cannot be produced inside the same push without an out-of-band channel. The gate therefore fails closed today with a precise, actionable message:

```text
error: no publication evidence bundle at publication-evidence/candidate.json — the
publication gate fails closed. Produce one with `scripts/tools/publication_evidence.py
package --sha <the exact commit being published> --candidate-generation <generation>`
on a real data install and supply it to this run (see the R10d wiring report for the
evidence channel).
```

This is the intended state: **publication is blocked until freshness evidence exists**, never silently allowed because evidence is missing. Nothing was weakened to make the tree "green"; `check_publication_gates.py` still passes because it validates the graph and step structure, not step outcome.

### Remaining owner action (one decision, no code)

Choose the evidence channel and (if it needs one) authorise the single accompanying step:

1. **Data-bearing publication runner** — run `package` immediately before the deploy on a runner/environment that has `data/`, then have the build read the bundle it produced. Needs a runner/environment change (remote admin).
2. **Workflow-artifact handoff** — a separate, data-bearing workflow run packages the bundle and uploads it as a run artifact keyed by SHA; the deploy build downloads it (`actions/download-artifact`) and verifies it. Needs a workflow + token decision.
3. **Release asset keyed by SHA** — the operator attaches the bundle to a GitHub release for that SHA; the build fetches it. Needs release/token permissions.

Whichever is chosen, the verifier already enforces the contract; adding the fetch step is the only remaining change. Until then the truthful state is: *gate present, gate fails closed, no candidate has been published through it*.

## 5. Tests

New `tests/test_publication_evidence.py` (28 cases):

- **Packaging:** bundle records kind/schema/SHA/candidate/policy version and every source row; no raw rows, addresses or credentials; a stale source yields a blocked bundle; an unrecorded designation yields `found: false` with no generation.
- **Verification (pass):** valid bound evidence passes and reports the required-source rows.
- **Verification (block):** wrong SHA (`different commit`), wrong generation (`not uniquely present`), kind mismatch, cutoff mismatch, stale source recorded in the bundle (`re-derived verdict blocks`), tampered `pass` over stale rows, unknown age, missing artifact, unsupported schema, and **missing evidence fails closed with the owner-action message**.
- **CLI:** package → verify round trip exits 0; missing evidence exits 1.
- **Evidence ageing (review fix):** a source recorded at 40 d of a 45 d limit passes at package time; verifying the same bundle 10 days later **fails** (`exceeds 45 day(s)`); a 1.5-day delay advances every required row by exactly that amount; a clock predating `producedAt` is rejected; and a bundle without `producedAt` cannot be aged at all.
- **Workflow shape:** the step is before the upload, after the R08 inventory scan, unconditional (no `if:`/`continue-on-error`), binds `${GITHUB_SHA}`, targets `--artifact ./app/dist/data` (and asserts `app/public/data` is **not** used), the job list is unchanged, and manual-dispatch/ref/SHA assertions survive.

## 6. Verification

| Command | Result |
| --- | --- |
| `uv run pytest tests/test_publication_gates.py tests/test_publication_preflight.py tests/test_publication_health.py tests/test_publication_evidence.py tests/test_public_inventory.py --no-cov -q` | **165 passed** (31 + 41 + 18 + 28 + 47) |
| `uv run python scripts/tools/check_publication_gates.py --fail-job test --fail-job security` | PASS inventory, PASS graph, both simulated failures blocked (exit 0) |
| `uv run pytest tests/test_public_inventory.py --no-cov -q` | **47 passed** |
| `uv run python scripts/tools/public_inventory.py --report-only` (real public tree, no build) | `STATUS: PASS` — parity and scan complete, 26 findings suppressed by the two approved exceptions and disclosed; exit 0 |
| `actionlint` | exit 0 (all three workflows) |
| `uv run ruff check .` · `uv run ruff format --check .` | clean · 149 files formatted |
| `uv run mypy` | clean, 46 source files |
| `uv run python scripts/tools/pyright_ratchet.py` | baseline and active diagnosis both `146 analysed / 12 files / 83 errors`; `no growth`, exit 0 |
| `uv run python scripts/tools/validate_docs_layout.py` · `validate_agent_skills.py` | no findings · 2 required skills |
| `uv run python scripts/tools/verify_reporting_baseline.py --assets` | pass — 15 frozen sources, 72 pinned assets, bytes match |
| `uv run python scripts/tools/check_ledger_citations.py` | pass — every cited ledger path resolves |
| `git diff --check` | clean |

Local evidence of the tool against the real install (read-only, no writes into the repo):

- `package --sha $(git rev-parse HEAD) --candidate-generation 2c30e2aa…` → bundle bound to `dc987d9f…`, candidate v2/cutoff `2026-10`, verdict `pass`, 30 source rows (written to `/tmp`, not the repository);
- `verify` with that bundle and the real app data → exit 0, naming the four required sources and their ages;
- `verify` with a wrong `--sha` → exit 1, "bound to a different commit";
- `verify` with an absent bundle → exit 1, the fail-closed owner-action message;
- both `verify` paths were run under `uv run --no-project --python 3.12` to prove the stdlib-only claim.

## 7. Assets, ledgers, hashes

None touched. No release manifest, generation, cutoff, catalog, frozen asset, evidence ledger or citation changed; no data refresh, R2 sync, cache deletion, network call or deploy was performed. `pyright-baseline.json` records `146 analysed / 12 files / 83 errors`, which matches the active diagnosis exactly; this slice did not re-record it (see issue 3).

## 8. Review

**Mandatory review (round one): two critical findings — both fixed.**

| Review finding | Disposition |
| --- | --- |
| **Critical 1** — the verify step read `./app/public/data`, so evidence was not bound to the artifact actually uploaded (`./app/dist`). | **Fixed.** The step now passes `--artifact ./app/dist/data` (the directory `upload-pages-artifact` publishes) and the comment names the binding. The workflow-shape test asserts `--artifact ./app/dist/data` **and** that `app/public/data` is not used. Placement is unchanged: the existing `build` job, after the R08 scan, before the upload, no escape hatch. |
| **Critical 2** — the verifier recomputed the verdict from packaged ages only, so evidence just under a limit could pass after the source went stale at deploy. | **Fixed.** `verify` requires the bundle's `producedAt`, rejects a clock that predates it, and advances **every** measured source by the elapsed time to an explicit clock (`--verified-at`, default wall clock; the CLI reports `verifiedAt`, `clock`, `evidenceAgeDays` and per-row `limitDays`). The pre-computed verdict is never trusted — it is always re-derived from the aged rows. New `TestEvidenceAgeing` proves a 40 d source of a 45 d limit passes at package time and **fails** 10 days later. |

Post-fix verification: focused publication pytest **165 passed**; R02 gate PASS with both simulated failures blocked; R08 real-tree gate `STATUS: PASS`; `actionlint` exit 0; `ruff check`/`format --check` clean (149 files); `mypy` clean (46 files); `pyright_ratchet.py` `146 analysed / 12 files / 83 errors, no growth`; docs + skills validators pass; evidence baseline pass (15 frozen sources, 72 pinned assets); ledger citations pass; `git diff --check` clean.

Round-two required review verdict: **approve**. Both critical findings were fixed and confirmed. Open owner/orchestrator items:

1. **Evidence channel** — §4 offers three options; choosing one (and its remote admin consequence) is the owner's decision. Until then publication is blocked by design.
2. **Fail-closed expectation** — confirmed as intended: a red deploy build on the evidence step is the safe state until an approved evidence channel exists, not a check to weaken.
3. **`pyright-baseline.json` ownership** — the file records `146 analysed / 12 files / 83 errors`, matching the active diagnosis, and this slice did not re-record it. R12 owns the baseline; the ratchet exits 0 (`no growth`) and the totals should be re-measured before a release record quotes them.
4. **Doc sync** — `docs/plans/2026-12-04-remote-evidence-handoff.md` §3.2 previously said "R10d is not wired into any workflow"; that paragraph now describes the fail-closed gate instead. No status/evidence row in that document was changed.

## 9. Next pickup

1. Orchestrator: review this diff; confirm the fail-closed wiring and the R02/R08 graph are acceptable, and update the §8 tracker.
2. Owner: pick an evidence channel from §4 and authorise the (single) fetch step; then run one end-to-end rehearsal with a real candidate on a data-bearing environment.
3. Re-run this report's §6 battery on the chosen channel and record the run ids in the remote-evidence record block. Await instruction.
