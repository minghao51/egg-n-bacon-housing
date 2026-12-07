# R13 — truthful runbooks and release closeout — 2026-12-04

- **Slice / F IDs:** R13 (F20 + programme integration; records F01–F21) · **Status:** complete for the documentation closeout. No application code, workflow, test, asset, data, ledger or hash was changed; nothing was committed, deployed or refreshed.
- **Baseline SHA / pre-existing changes:** `git rev-parse HEAD` = `dc987d9f1f41b6beaf237af8401fdb13ba714b7a`; `git diff --stat` before this slice = **56 files changed, 6393 insertions(+), 925 deletions(-)** plus untracked sources, tests, and the R01–R12 reports. Those are the completed R01–R12 diffs (workflows, app source/tests, pipeline code, guides, `pyright-baseline.json`, the programme planning docs). None were reverted, restored or overwritten. R13's own delta is six documentation files (three guides, the guides index, and two new plan documents), listed under **Changed files**.
- **Acceptance matrix:** [2026-12-04-r13-acceptance-matrix.md](2026-12-04-r13-acceptance-matrix.md) — every finding F01–F21 with its disposition, evidence and blocker, plus the exact open approvals and the release recommendation.
- **Remote-evidence handoff (additive, §9):** [2026-12-04-remote-evidence-handoff.md](2026-12-04-remote-evidence-handoff.md) — the copy-paste runbook for the external evidence only.
- **Authority:** the specification §8 tracker was **not** edited (orchestrator owns it). No F row was marked closed by this slice.

## 1. Reproduction (before the fix)

Three baseline checks were run before any edit; all output below is from this checkout at `dc987d9`.

### 1.1 F20 — the guide claimed a schedule the workflow does not have

```text
$ git show HEAD:docs/guides/ci-cd-pipeline.md | grep -n "scheduled\|weekly\|schedule"
12:| Evidence   | `.github/workflows/evidence.yml` | Read-only evidence-producer drift checks (scheduled + on demand) |
270:It therefore runs weekly (`schedule`) and on demand (`workflow_dispatch`). When

$ sed -n '/^on:/,/^permissions:/p' .github/workflows/evidence.yml | grep -vE "^\s*#" | grep -v "^$"
on:
  workflow_dispatch:
permissions:
```

Two false claims, one workflow with a single trigger. The workflow's own comments record that a weekly clock was added, reverted and then **declined on 2026-11-28**, and that pull-request provisioning was declined rather than solved (one producer reads a build output under `app/dist`). The guide also never said the workflow is outside the publication gate.

### 1.2 Inventory — what the per-slice reports already recorded, and what was missing

Twelve per-slice reports exist (`docs/plans/2026-12-04-r01-…` through `…-r12-implementation-report.md`) and each carries its own status, tests, limitations and blockers; the specification §8 tracker holds a one-line status per slice. What did **not** exist was one record of each finding F01–F21 with its disposition, evidence and blocker, and nothing reconciled the guide text with the commands the slices actually introduced. Concrete drift found while inventorying the guides:

- `docs/guides/ci-cd-pipeline.md`: evidence trigger (F20, above); `e2e` job described as "via `astro preview`" (R03 replaced it with `bun run preview` = `scripts/serve-dist.mjs`); `pages-e2e` described as running only `pages-base.spec.ts` (R03 added `artifact-delivery.spec.ts`, and `nav-current.spec.ts` runs too); the deploy workflow list had no `policy`/`validate` jobs and no deployed-smoke step (R02/R03); local mirrors ran `bun run test:e2e` against dev mode (recorded at R03 as six pre-existing failures) and told the reader to "expect `9 passed`" from the Pages spec, which has been 27 across three specs since R11.
- `docs/guides/e2e-testing.md`: `test:e2e:prod` documented as "starts `astro preview`" — the exact server that cannot deliver `.gz` bytes; no Pages flow, no deployed smoke, no artifact-server rationale, stale spec listing.
- `docs/guides/ops-scheduling.md`: freshness semantics were already brought current by R10; the read-only publication-health report had no documented command.
- public-inventory (R08) procedure existed only in the slice report, with no operator entry point.

### 1.3 Rollback — present status revalidated, not inherited

The slice was told not to inherit "rollback is unrehearsed" without checking. Read in this order: `docs/implementation/2026-11-14-rf12-release-evidence.md` §5/§7 ("a rollback that has never been executed against the real host is not evidence of a working rollback"), `docs/implementation/README.md` (the 2026-11-14 entry: "Rollback is still unrehearsed"), `prompts/handoffs.md` (RF-era deploy claims), then `docs/plans/master-audit-2026-11-23/04-next-stage-handoff.md` §2.3, which is **later** and supersedes part of it:

- `gh workflow run deploy.yml --ref <previous-sha>` returned `HTTP 422: No ref found` — a commit SHA is not a ref.
- A tag at the old commit does dispatch, but `deploy` was rejected by the `github-pages` environment's `main`-only deployment branch policy with **zero steps run** (run `46098745166`, tag on `830c418`); production stayed on `cca4865` and answered `200`.
- Owner decision 2026-11-28: rollback **is** `git revert` on `main`; no deployment-policy change.

So the historical claim is **partly superseded and still partly true**: the redispatch paths were exercised and are unavailable, the environment policy protects production, and no `git revert` has been used as a rollback against the live host. A restoration therefore remains unrehearsed. Also verified: `HEAD` (`dc987d9`) is a descendant of `cca4865`, and **no deploy of this HEAD or of this working tree is recorded anywhere in the repository** — the live revision is a remote fact.

## 2. Decisions

1. **Correct F20 in place, disclose the history.** The workflow table row and the Evidence Workflow section now say dispatch-only, name the 2026-11-28 decision that declined a schedule, state the input prerequisites (`data/pipeline/**`, `data/analysis/**`, one `app/dist` consumer) and state that the workflow is **not** part of the publication gate. No schedule was added; no clean-checkout provisioning was claimed.
2. **Document the commands that exist, not the commands that were proposed.** Every app/script command and spec path in the edited guides was checked against `app/package.json` and the filesystem (see §5). Where a count is quoted (`327 passed / 16 skipped`, `27 passed`, `3 passed`) it is attributed to the report that measured it and marked as a report, not re-verified here.
3. **Preserve historical text.** `prompts/handoffs.md` and `docs/implementation/**` keep their original wording. The revalidated rollback status lives in the active guide ([Release and rollback](../guides/ci-cd-pipeline.md#release-and-rollback)) and the matrix's "historical claim revalidated" table, so history is not rewritten into a success claim and the current status is not buried in a dated report.
4. **A separate acceptance matrix, not an edit to §8.** `docs/plans/2026-12-04-r13-acceptance-matrix.md` uses dated kebab-case (plan naming convention), one row per F ID in the same four-state vocabulary the work order names, and links each slice report. It records the §8 tracker as orchestrator-owned.
5. **Release recommendation stays local.** The matrix ends with a recommendation that distinguishes local verification from remote CI, deployment and rollback evidence, and lists all open approvals. Nothing implies a release.
6. **Document the rollback procedure without rehearsing it.** The guide records the previous-artifact/revision identification commands, the accepted revert path, the two mechanisms measured as unavailable, and the host smoke checks (`deployed-smoke.spec.ts` plus the 17-route sweep), and states which part is evidenced and which is not.
7. **No build, no browser run.** The slice is documentation-only; running `bun run build` risks the `catalog.jsonl.gz` rewrite trap for no evidential gain, and no deploy/smoke was authorised. Consequences are stated rather than implied (§7).
8. **Evidence drift measured, not assumed absent.** `docs/guides/**` is inside the producers' scanned surface, so a guide edit could in principle move a pinned count. All 13 producers with a compare mode were run read-only (`--check`); 2 pass and 11 drift — and every ledger that drifts either excludes `docs/guides/` by prefix or does not reference it at all, and no artifact pins any guide file, so **R13 moves no count** (§6).

## 3. Changed files

- `docs/guides/ci-cd-pipeline.md` — F20 correction (workflow table row + Evidence Workflow section, with prerequisites and non-release-gating status); `e2e`/`pages-e2e` job descriptions rewritten from the workflow files (`bun run preview`, `artifact-delivery.spec.ts`, `nav-current.spec.ts`); Deploy Workflow section rewritten as `policy -> validate -> build -> deploy` including the deployed smoke; local-mirror blocks updated to the artifact-server commands and the root-then-Pages build order; new **Publication inventory (proposed, not enforced)** section with the real `public_inventory.py` commands and the unapproved-exception facts _(that section is now the **Publication inventory gate (enforced, R08/F10)** section after approval #1)_; new **Release and rollback** section (evidence table, previous artifact/revision identification, revert procedure, measured-unavailable mechanisms, host smoke checks); `Last Updated` header.
- `docs/guides/e2e-testing.md` — rewritten around the artifact server: why `bun run preview` is not `astro preview`, dev-mode flow with the six pre-existing failures disclosed _(now updated to the post-triage green state, approval #6)_, preview/build flow, Pages-prefixed flow with all three specs, deployed smoke (local and approval-gated live forms), spec listing, common-issue table (Pages skips, `dist` layout trap, catalog drift).
- `docs/guides/ops-scheduling.md` — new "Publication freshness is not enforced (R10)" subsection: the six unapproved §6 decisions and the read-only `quality_report.py` commands (`--now`, `--app-data`, `--json`, `--dataset`), stating that it writes/fetches nothing and every verdict is `not-evaluated` _(after approval #2 and R10's review follow-up that subsection documents the approved stage-1 policy and the `publication_preflight.py` command instead)_.
- `docs/plans/2026-12-04-r13-acceptance-matrix.md` _(new)_ — the F01–F21 matrix, disposition vocabulary, revalidated cross-cutting claims (evidence schedule, rollback, pyright counts, hint count, "deployed" claim), documented pre-existing shortfalls, open approvals and the release recommendation.
- `docs/plans/2026-12-04-r13-implementation-report.md` _(new, this file)_.
- **Invariants preserved:** no application code, workflow, test, asset, data, ledger, edition, attestation or hash was modified; R01–R12 diffs untouched; §8 tracker untouched; no commits, deploys or data refresh.

## 4. Reproduction-to-fix mapping

| Claim            | Before                                                                  | After                                                                                                                |
| ---------------- | ----------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Evidence trigger | "scheduled + on demand" / "runs weekly (`schedule`)"                    | dispatch-only, the 2026-11-28 decline named, prerequisites and non-release-gating status stated                      |
| Root E2E server  | "via `astro preview`"                                                   | `bun run preview` (`scripts/serve-dist.mjs`), with the reason `astro preview` cannot work                            |
| Pages E2E scope  | `pages-base.spec.ts`, "expect `9 passed`"                               | `pages-base.spec.ts` + `artifact-delivery.spec.ts` + `nav-current.spec.ts`, last recorded 27 passed (attributed)     |
| Deploy graph     | 12 steps, no `policy`/`validate`, no deployed smoke                     | `policy -> validate -> build -> deploy`, both smoke checks, and "a static pass is not remote configuration evidence" |
| `test:e2e:prod`  | "starts `astro preview`"                                                | artifact server, plus the dev-mode caveat and the root-before-Pages ordering                                         |
| Public inventory | report-only tool described nowhere                                      | documented commands, current `FAIL — 26` / `WOULD FAIL` state, approval blocker                                      |
| Freshness        | observability only, no command                                          | `quality_report.py` commands and the six unapproved decisions                                                        |
| Rollback         | absent from the guides; historical "unrehearsed" wordings in dated docs | procedure + evidence table distinguishing rehearsal, restoration and local proof                                     |

## 5. Tests and verification (all commands run for this slice)

| Command                                                                                                    | Exit                                    | Result                                                                                                                                                                                                                                                  |
| ---------------------------------------------------------------------------------------------------------- | --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `uv run python scripts/tools/validate_docs_layout.py`                                                      | 0                                       | `Validation passed with no findings.` (no broken path or `uv run python <path>` reference in the active docs)                                                                                                                                           |
| `uv run python scripts/tools/validate_agent_skills.py`                                                     | 0                                       | `Validated 2 required agent skills.`                                                                                                                                                                                                                    |
| `git diff --check`                                                                                         | 0                                       | no output (no whitespace errors)                                                                                                                                                                                                                        |
| command/path checker over the three edited guides                                                          | 0                                       | **115 references resolved, 0 broken** — `uv run python <script>`, `bun run <script>` against `app/package.json`, `node app/scripts/*.mjs`, `app/tests/e2e/*.spec.ts`, `scripts/tools/*` and `tests/test_*.py`                                           |
| `uv run pre-commit run --files docs/guides/{e2e-testing,ci-cd-pipeline}.md`                                | 0 (after prettier formatted both files) | trailing whitespace, end-of-files, large files, merge conflicts, `detect-secrets`, `mypy`, `pyright (ratchet)` passed; `prettier` reformatted the two files and they were then re-run clean                                                             |
| `uv run python scripts/tools/verify_reporting_baseline.py --assets`                                        | 0                                       | `verified 15 frozen sources, 0 live sources, 72 pinned assets` / `Pass: baseline bytes match.`                                                                                                                                                          |
| `uv run python scripts/tools/check_ledger_citations.py`                                                    | 0                                       | `Pass: every cited ledger path resolves.`                                                                                                                                                                                                               |
| `uv run python scripts/tools/public_inventory.py --report-only`                                            | 0                                       | `INVENTORY source: 88 files …`; `ARTIFACT: 369 files (88 public-derived, 281 generated)`; `STATUS: WOULD FAIL — 26 violation(s), not enforced`; 26 `WOULD-FAIL` lines, zero `STATUS: PASS`                                                              |
| `uv run python scripts/tools/public_inventory.py`                                                          | 1                                       | `STATUS: FAIL — 26 violation(s)` — the enforced state the guide documents (this run read the existing `dist`: 369 files, against R08's 368 after a later build)                                                                                         |
| `uv run python scripts/tools/quality_report.py --json --dataset raw_hdb_resale`                            | 0                                       | JSON emitted; read-only                                                                                                                                                                                                                                 |
| `uv run python scripts/tools/quality_report.py --now 2026-12-04T09:00:00+00:00 --app-data app/public/data` | 0                                       | prints `unknown : publication freshness limits (unapproved)`, `unknown : unknown-age publication behavior (unapproved)`, `policy verdict : not-evaluated (mode report-only, approved=False, release legacy)` — the exact states the guide now describes |
| 13 evidence producers, read-only `--check`                                                                 | 2 pass / 11 drift                       | see §6                                                                                                                                                                                                                                                  |

Markdownlint was **not** available in this environment (`markdownlint`, `markdownlint-cli2` absent, `npx` refused to fetch), so no markdownlint result is claimed; the `pi-lens` "markdownlint exited 1" advisory is an unavailable-binary artifact, and prettier plus the repo's pre-commit hooks are the formatting evidence.

Deliberately **not** run: `bun install`/`bun run test:unit`/`astro check`/`validate-data`/`build`/`build:pages`, any Playwright suite, any server, any live probe, any deploy or rollback. No frontend, workflow, pipeline or asset file changed, and no build was authorised. The per-slice counts quoted in the guides are attributed to the reports that measured them (R01–R12) and are not re-asserted as this slice's evidence.

## 6. Asset / ledger / hash impacts and the evidence-producer check

No asset, generation, cutoff, edition, attestation, ledger, `app/public/data/catalog.jsonl.gz` or `app/bun.lock` was created, edited or regenerated; no data refresh was performed.

Because `docs/guides/**` sits inside the producers' scanned surface, the 13 producers with a compare mode were executed read-only, exactly as the evidence workflow lists them:

```text
PASS amenity_impact          PASS temporal_evolution
PASS facility_premiums
FAIL causal_inference        rs13: drift in artefactNameScan, codeScan
FAIL findings                rs15: drift in absenceScans, inputs, sentinelScan, seriesRegister
FAIL lease_decay             rs06: drift in absenceScans
FAIL macro_sensitivity       rs09: drift in methodArtefacts
FAIL market_segments         rs10: drift in methodRecovery
FAIL mrt_impact              rs07: drift in absenceScans
FAIL price_forecasts         rs14: drift in absenceScans, appConsumption, corroborationScan, inputs
FAIL school_quality          rs08: drift in legacyFeatureNames, multiplicityPolicy, policyEligibility, rddRecovery, scanManifests, schoolCoordinates, tierProvenance
FAIL spatial_autocorrelation rs11: drift in inputs
FAIL spatial_hotspots        rs12: drift in methodRecovery
```

**None of that drift is attributable to R13**, and that is checkable rather than asserted:

- every ledger that names `docs/guides/` lists it under `excludedPrefixes` — the operational surface is excluded from the token/filename scans on the recorded rationale "a guide edit cannot move a pinned count" (rs13's own wording) — and `rs09` (the one failing ledger that does not mention `docs/guides/`) references no guide file at all;
- no artifact under `docs/implementation/artifacts/` pins `ci-cd-pipeline.md`, `e2e-testing.md` or `ops-scheduling.md` (`grep` for each name returns nothing; no `docs/guides/*.md` path is pinned anywhere);
- the drift is the pre-existing condition R12 recorded for `rs06`/`rs07`/`rs08`/`rs14`/`rs15` from the completed R01–R11 source diffs, and this run shows it is broader: **11 of 13 producers drift**, including `rs09`–`rs13`. That is a release-relevant fact and is recorded as a blocker, not regenerated.

Re-pinning is **not** authorised by this slice (spec §6: "Evidence hash changes from source edits — stop and report"), so nothing was regenerated. The consequence is stated in the matrix: the evidence workflow, if dispatched today with its inputs provisioned, would fail on 11 producers.

## 7. Root/Pages/browser evidence

**Not applicable and deliberately not produced.** No `app/` source, style, test, build artifact or serving script was modified, so building and re-running the root/Pages suites would produce no evidence about this diff — and `bun run build` rewrites `app/public/data/catalog.jsonl.gz`, which must not be touched without authorisation. No server was started, no browser session opened, no live host contacted, and no interception was introduced.

## 7a. Review disposition

Mandatory review of the first version returned **one critical** finding, now fixed.

**Critical — the artifact identification named a job, not an artifact.**
`docs/guides/ci-cd-pipeline.md` ("Identifying the previous artifact and revision")
told the operator to record the value of

```text
gh run view <run-id> --json jobs --jq '.jobs[] | select(.name=="Build Pages artifact") | .databaseId'
```

as the previous Pages artifact. That value is the **job's** database id, so the
procedure did not identify the uploaded artifact and could not support the R13
rollback requirement.

**Fix.** The section now queries the run's artifacts instead, and keeps both the
commit SHA and the run id:

```text
gh api repos/{owner}/{repo}/actions/runs/<run-id>/artifacts \
  --jq '.artifacts[] | select(.name=="github-pages") | {id, name, size_in_bytes, expired, created_at}'
```

It also states: `github-pages` is `actions/upload-pages-artifact@v3`'s default
name and the step in `.github/workflows/deploy.yml` sets no `name` input (re-read
the step if that changes); `gh run view … --json jobs` returns a **job id** usable
for logs, never as the artifact identity; and an artifact reporting
`expired: true` leaves the commit SHA as the durable identity. The section says
plainly that these commands are documented and were not executed — no workflow
run, artifact or live host was queried. Nothing else in the guide changed for this
finding.

**Re-verification after the fix** (all exit 0):
`uv run python scripts/tools/validate_docs_layout.py` → `Validation passed with no
findings.`; `git diff --check` → clean; `uv run pre-commit run --files
docs/guides/ci-cd-pipeline.md` → every hook passed, prettier included; a
command/path check over the edited guide → **62 references resolved, 0 broken**.
No build, browser run, workflow query or live probe was performed, and none is
claimed.

## 8. Review, limitations and next pickup

**Required review: approved.** One critical rollback artifact-ID finding was returned, fixed and confirmed by re-review (§7a). The diff is documentation-only, but it makes status claims, so it needs the same review as code. Known limitations:

1. **Nothing was verified remotely.** No GitHub Actions run, environment setting, branch protection, Pages setting or live host was inspected. The guide now says so explicitly instead of implying otherwise.
2. **No deployed smoke and no rollback.** Both are documented and approval-gated; the rollback section marks the 2026-11-28 rehearsal as redispatch-only evidence and says a restoration has never been executed.
3. **Quoted pass counts are reports, not measurements.** `327 passed / 16 skipped`, `27 passed`, `3 passed` and the per-slice unit totals come from the R01–R12 reports; they were not re-run here and are labelled accordingly.
4. **Dev-mode E2E was untriaged at closeout** (six pre-existing failures recorded at R03, not re-run since). _Superseded by §9_: triaged and fixed test-only, dev suite green at 329/0/16 ([dev-mode report](2026-12-04-dev-mode-triage-report.md)); the guides treat dev mode as a convenience rather than release evidence.
5. **The evidence producers drift on 11 of 13 ledgers** against the current working tree, from changes made before this slice. Regenerating any ledger needs the §6 evidence-hash approval; this slice only measured and reported it.
6. **The acceptance matrix is a record, not a sign-off.** Every "implemented locally" disposition still depends on the required review recorded in its own slice report, and the §8 tracker remains orchestrator-owned.

**Exact open approvals** (full detail in the matrix): (1) R08 inventory, the two catalog exceptions and CI/deploy wiring — including Python/uv provisioning in the `build` job or a Node port; (2) R10d's six publication-policy decisions; (3) R12 evidence-pin sign-off for the five pinned `src/` files and the re-pin round for pre-existing drift; (4) R11 catalog contrast palette and 320 px reflow follow-ups; (5) live deployed smoke, remote CI/admin verification and any deploy of a committed tree; (6) a triage decision on the six pre-existing dev-mode failures; (7) optionally, a dependency addition for automated accessibility/scanner tooling.

_Superseded by §9 and later records for (1)–(4) and (6):_ those approvals were granted and implemented locally after this closeout. (5) remains external/unexecuted and (7) is declined for now.

**Next pickup:** orchestrator review of this diff, then the specification §8 tracker update for R13 (not performed here). Await explicit instruction; no commits, deploys or data refresh were performed.

## 9. Handoff update — 2026-12-04 (additive)

Sections 1–8 above are the R13 closeout record and keep their original wording, including the §8 list of open approvals as it stood at closeout. This section is the later status.

**Companion document:** [the remote-evidence handoff](2026-12-04-remote-evidence-handoff.md) — the owner runbook for the external evidence only (preflight replay, commit/push sequence as proposed commands, the ten required checks plus the R08 inventory step and the R10d manual preflight, deployment and protected-environment checks, the live `deployed-smoke` command with its failure tags, branch-protection/`github-pages`/Pages inspection commands, rollback identification and the revert path marked not rehearsed against live, and the release decision checklist). Every command in it is proposed and none was executed.

### Current local status

| Item                                                                                                | Status                                                                                                                                                                                                                                                                                                                       |
| --------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Approvals #1 (R08 strict rollout), #2 (R10d policy), #4 (R11 contrast/reflow), #6 (dev-mode triage) | **Granted and implemented locally.** #1 enforces in `e2e` and the deploy `build` job with two disclosed, expiring exceptions; #2 ships the stage-1 policy plus a manual read-only preflight; #4 removed both R11 exclusions and measures contrast ≥4.5:1 and zero reflow at 320 px; #6 fixed the dev-mode failures test-only |
| Approval #3 (evidence-pin re-sign / `src/` pyright batch)                                           | **Granted and implemented locally.** Pyright 158/17 → 83/12/146; five pinned `src/` files cleared; 10 ledgers regenerated and registry/citation pins refreshed from actual bytes — see [batch 3](2026-12-04-r12-batch-3-report.md)                                                                                       |
| Approval #5 (remote evidence, live smoke, deploy, rollback)                                         | **Still unexecuted.** Nothing is committed, pushed, deployed or probed; the live revision is a remote fact                                                                                                                                                                                                                   |
| Approval #7 (optional scanner/a11y dependency)                                                      | **Declined for now.** No dependency added                                                                                                                                                                                                                                                                                    |
| Local gates                                                                                         | Unchanged and green per the slice that last ran them: root suite 329 passed / 16 skipped, Pages 27 passed, dev suite 329 passed / 0 failed, unit 669 pass, Astro `0 errors / 0 warnings / 18 hints`, `validate_docs_layout` and `git diff --check` clean                                                                     |
| Evidence producers                                                                                  | R13 measured drift in 11 of 13; the approved R12 re-pin round later regenerated all affected ledgers and 13/13 producers `--check` green. Independent scientific re-attestation is not claimed; re-measure before quoting a ledger in a remote record                                                                                                                     |
| Documentation only                                                                                  | This update and the handoff changed no application code, workflow, test, asset, data, ledger, edition or hash, and did not touch the §8 tracker                                                                                                                                                                              |

**Truthful one-line status:** the working tree is a locally verified, locally reviewed candidate at `dc987d9` plus the R01–R13 diffs; its publication, remote gate behaviour, live delivery and rollback path are all unproven, and the runbook for proving them is [the remote-evidence handoff](2026-12-04-remote-evidence-handoff.md).
