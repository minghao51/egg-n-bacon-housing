# Remote evidence handoff — owner runbook — 2026-12-04

- **Slice / F IDs:** R13 follow-up, external evidence only (F02 remote gate, F03 live smoke, F10 wiring proof, F11 pre-publication preflight, F19 host behaviour). It records an operator procedure; it does not implement anything.
- **Status:** documentation only. **Every command in this file is proposed and none of it was executed.** No commit, push, deploy, live probe, `gh` query or settings read was performed while writing it.
- **Baseline:** `git rev-parse HEAD` = `dc987d9f1f41b6beaf237af8401fdb13ba714b7a`, unchanged. The R01–R13 work is an **uncommitted working tree**, so no remote CI run can exist for it yet.
- **Authority:** [R13 acceptance matrix](2026-12-04-r13-acceptance-matrix.md) (approvals and dispositions) · [R13 implementation report](2026-12-04-r13-implementation-report.md) (local evidence, §6 drift, §7a review fix) · [specification and work orders](2026-12-04-application-reliability-specification.md) §6. The §8 tracker is orchestrator-owned and is not touched here.
- **Scope boundary:** this runbook grants no approvals. Approvals #1–#4 and #6 are granted and implemented locally; #5 (live/remote verification and any deploy) is unexecuted, and #7 (optional scanner dependency) is declined for now. R10d publication wiring is present but fails closed until an evidence channel is supplied. Read the decision checklist in §8 before running anything below.

## 0. What is already proven, and what is not

| Evidence class                                                          | State at this baseline                                                                             |
| ----------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Local build, unit, Astro, `validate-data`, Playwright root/Pages suites | Proven per slice on the working tree; commands and counts in the R01–R12 reports (see §1)          |
| Static workflow-graph proof of the publication gate                     | Proven locally by `scripts/tools/check_publication_gates.py` and `tests/test_publication_gates.py` |
| Remote CI execution of the same gate                                    | **Not inspected.** No run exists for this tree                                                     |
| Deployment of this tree                                                 | **Not performed.** The live revision is a remote fact and must be read, not assumed                |
| Live `deployed-smoke` against production                                | **Not run** (approval #5)                                                                          |
| Rollback used against the live host                                     | **Never executed.** Redispatch mechanics were measured unavailable on 2026-11-28 (approval #5)     |
| Branch protection / `github-pages` environment / Pages settings         | **Unread.** Remote admin facts; §6 inspects and records them                                       |

Nothing below may be reported as done until the output it asks for exists in a dated record. Record it by appending a section to this file, or in a new `docs/plans/YYYY-MM-DD-remote-evidence-record.md`.

## 1. Preflight already proven locally (replay only if you want it on the exact commit)

These are the commands behind the reports. Re-running them is optional; if you do, they must be run **before** the commit you intend to push, and every count below is a **report attribution**, not a re-measurement by this document.

| Check                                 | Command                                                                                                                                                         | Recorded result (report)                                                                                  |
| ------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| Python lint/format/types              | `uv run ruff check . && uv run ruff format --check . && uv run mypy`                                                                                            | clean, 46 source files (R02/R08/R10)                                                                      |
| Pyright ratchet                       | `uv run python scripts/tools/pyright_ratchet.py`                                                                                                                | `83` errors / `12` files / `146` analysed, no growth (R12 batch 3 + R10d wiring)                                             |
| Pipeline + focused tests              | `uv run pytest tests/ -q --no-cov`                                                                                                                              | focused groups 217–277 passed per slice (R10); full suite recorded per slice                              |
| Publication gate (static)             | `uv run python scripts/tools/check_publication_gates.py --fail-job test --fail-job security`                                                                    | exit 0; both simulated failures block deploy (R02/R08)                                                    |
| Gate + inventory + policy tests       | `uv run pytest tests/test_publication_gates.py tests/test_public_inventory.py tests/test_publication_health.py tests/test_publication_preflight.py --no-cov -q` | 31 + 47 + 18 + 41 + 28 passed (R02/R08/R10/R10d wiring)                                                                    |
| Docs layout / skills                  | `uv run python scripts/tools/validate_docs_layout.py` · `uv run python scripts/tools/validate_agent_skills.py`                                                  | no findings; 2 required skills (R13)                                                                      |
| Evidence baseline bytes               | `uv run python scripts/tools/verify_reporting_baseline.py --assets`                                                                                             | `15 frozen sources, 72 pinned assets`, bytes match (R13)                                                  |
| Ledger citations                      | `uv run python scripts/tools/check_ledger_citations.py`                                                                                                         | every cited path resolves (R13)                                                                           |
| Workflow syntax                       | `actionlint .github/workflows/*.yml` (locally installed; not a repo script)                                                                                     | clean for all three workflows (R02/R08)                                                                   |
| Frontend gates                        | `cd app && bun install --frozen-lockfile && bun run validate-data && bun run astro check && bun run test:unit`                                                  | 669 unit pass; astro `0/0/18` (R11/dev-mode)                                                              |
| Root suite on the built artifact      | `cd app && bun run build` then `PLAYWRIGHT_SERVER_COMMAND='bun run preview' PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' bunx playwright test`                   | 329 passed / 16 skipped (R11/dev-mode); the 16 skips are the `PAGES_ORIGIN`/`DEPLOYED_ORIGIN`-gated specs |
| Pages-prefixed suite                  | `cd app && bun run build:pages` then the `serve:pages` run in [the E2E guide](../guides/e2e-testing.md)                                                         | 27 passed (R11/dev-mode)                                                                                  |
| Dev-mode suite (not release evidence) | `cd app && bun run test:e2e`                                                                                                                                    | 329 passed / 0 failed after triage ([dev-mode report](2026-12-04-dev-mode-triage-report.md))              |
| Publication inventory (enforcing)     | `cd app && bun run build` then `uv run python scripts/tools/public_inventory.py`                                                                                | `STATUS: PASS`, 26 findings suppressed by the two approved, expiring exceptions and disclosed (R08)       |
| Publication preflight (R10d)          | `uv run python scripts/tools/publication_preflight.py --candidate-generation <generation-id>`                                                                   | PASS for the designated candidate `2c30e2aa…` (v2, cutoff 2026-10); BLOCK on an empty data root (R10)     |
| Whitespace                            | `git diff --check`                                                                                                                                              | clean (every slice)                                                                                       |

Two facts to carry into the remote phase:

1. The inventory gate needs a built `app/dist`. Without one it reports `tree-missing` and fails, so run it after `bun run build`, not on a bare checkout.
2. The `evidence` workflow is **dispatch-only and outside the publication gate**. At R13 it measured drift in **11 of 13** producers against this working tree ([R13 report](2026-12-04-r13-implementation-report.md) §6), from source edits made before R13. If an owner dispatches it, re-measure first and do not read a red evidence run as a publication failure — `deploy.yml` does not call it.

## 2. Commit and push sequence (proposed; not executed)

`deploy.yml` triggers on `push` to `main`, so **a push to `main` is a publication**. Prefer the pull-request path until approval #5 covers a deploy.

```bash
cd /home/howt/work/egg-n-bacon-housing

# 1. confirm what will be committed
git status --short
git diff --stat
git rev-parse HEAD                     # expect: dc987d9f1f41b6beaf237af8401fdb13ba714b7a
git diff --check                       # expect: no output

# 2. guard the two files that must not move
git status --porcelain app/public/data/catalog.jsonl.gz app/bun.lock pyright-baseline.json
#    catalog.jsonl.gz: must be unchanged unless a reviewed catalog change is intended
#    bun.lock: must be unchanged (frozen installs)
#    pyright-baseline.json: carries the R12 re-record; commit it with the slice that recorded it

# 3. stage and review the staged diff, not the worktree diff
git add -A
git diff --cached --stat
git diff --cached --check

# 4. commit (message is a proposal; say what moved and why)
git commit -F /tmp/r13-commit-message.txt    # or: git commit -m "<message>"

# 5a. PR path (preferred before approval #5 covers a deploy)
git switch -c release/r13-local-candidate
git push -u origin release/r13-local-candidate
gh pr create --base main --fill

# 5b. direct path — THIS PUBLISHES
# git push origin main
```

Do not run `bun run build` between staging and pushing without re-checking `git diff --exit-code -- app/public/data/catalog.jsonl.gz`; a build rewrites that asset and would turn the drift assertion in `pages-e2e`/`build` red.

## 3. Required CI checks to inspect and record

The gate inventory is R02's, unchanged by the follow-ups. On a CI run started by a branch push or PR the ten jobs appear under their own names:

| Job id           | Check name shown on the run     | What it must be inspected for                                          | Evidence to record                               |
| ---------------- | ------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------------ |
| `lint`           | `lint`                          | pre-commit, all hooks green                                            | conclusion                                       |
| `typecheck`      | `typecheck`                     | mypy + pyright ratchet "no growth"                                     | conclusion + the ratchet line                    |
| `security`       | `security`                      | `pip-audit` in the CI-parity dev env                                   | conclusion                                       |
| `audit-python`   | `Dependency audit (all groups)` | frozen-export audit + exception register gate                          | conclusion; `UNREVIEWED`/`EXPIRED` lines if red  |
| `audit-frontend` | `Dependency audit (app)`        | `bun audit` + same register, `app-bun` scope                           | conclusion                                       |
| `catalog`        | `catalog`                       | `scripts/tools/check_catalog.py`                                       | conclusion                                       |
| `test`           | `test`                          | pytest with coverage floor, docs validators                            | conclusion + coverage line                       |
| `frontend`       | `frontend`                      | `astro check`, unit tests, `validate-data`                             | conclusion                                       |
| `e2e`            | `e2e`                           | root build, artifact-server suite, **and the R08 inventory gate step** | conclusion + the inventory `STATUS:` line (§3.1) |
| `pages-e2e`      | `pages-e2e`                     | prefixed build, catalog-drift assertion, three Pages specs             | conclusion                                       |

Commands to inspect (read-only; none of them changes anything):

```bash
# the runs to look at
gh run list --workflow=ci.yml --limit 5 --json databaseId,headSha,status,conclusion,createdAt,event
gh run view <run-id> --json jobs --jq '.jobs[] | [.name, .status, .conclusion] | @tsv'
gh run view <run-id> --log-failed

# PR path: the required status contexts as GitHub actually reports them
gh pr checks --watch
gh api repos/minghao51/egg-n-bacon-housing/commits/<head-sha>/check-runs \
  --jq '.check_runs[] | {name, status, conclusion}'
```

Record for each of the ten: run id, head SHA, job name **as displayed**, conclusion, and the failing step name + log URL when not `success`. A skipped required job is a failure of the gate, not a pass.

### 3.1 R08 inventory gate (inside `e2e`, and inside the deploy `build` job)

The step is named `Inventory and scan the publication surface` and runs
`uv run --no-project --python 3.12 python scripts/tools/public_inventory.py`. In CI it sits in `e2e` immediately after `bun run build`; in `deploy.yml` it is the last step before `actions/upload-pages-artifact`.

Capture from that step's log:

- `APPROVAL: inventory approved on 2026-12-04 …`
- `INVENTORY source: … files …`, `ARTIFACT: … files (… public-derived, … generated)`
- `EXCEPTION catalog-parquet-column-metadata: APPROVED 2026-12-04 -> 2027-06-04, …` and the `catalog-schema-field-metadata` twin
- the 26 `EXEMPT` lines and `STATUS: PASS … 26 finding(s) suppressed by approved exceptions and disclosed`

A `tree-missing`, `INCOMPLETE`, expired-exception or violation line is a failure. The two exceptions expire **2027-06-04** and then fail closed on purpose.

Source of truth for this gate is the [R08 report](2026-12-04-r08-implementation-report.md). The guide's `Publication inventory gate (enforced, R08/F10)` section now matches it — approved inventory, enforcing in `e2e` and in the deploy `build` job — so read both together.

### 3.2 R10d manual pre-publication preflight (only where a candidate is designated)

R10d is **wired as a fail-closed evidence gate** (see [the R10d wiring report](2026-12-04-r10d-publication-wiring-report.md)): the operator packages a candidate-bearing bundle from a real data install, and the deploy `build` job verifies it against the exact `GITHUB_SHA` and the artifact's release manifest before uploading. Until an approved evidence channel supplies that bundle, publication stops at that step — that is the intended state, not a release failure to work around. The preflight below is the interactive equivalent, run by the owner against a candidate:

```bash
uv run python scripts/tools/publication_preflight.py \
  --candidate-generation <generation-id> [--candidate-kind legacy|v2] \
  [--override <declared-name>] [--now 2026-12-04T09:00:00+00:00] [--json]
```

Exit codes: `0` pass or pass-with-overrides, `1` block, `2` usage error. Record the designated generation, the exit code, every required-source row and every `unknown`/`missing` line. **Without a designated candidate there is no preflight and the release has no freshness verdict**; do not substitute a recorded release by default.

## 4. Deployment steps and protected-environment checks

After the PR merges (or a direct push lands on `main`), the deploy workflow runs `policy -> validate -> build -> deploy`:

| Job (display name)                 | What to confirm                                                                                                                                                                                               |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `policy` (`Publication policy`)    | passed — any ref other than `refs/heads/main` fails here by design                                                                                                                                            |
| `validate` (`Required validation`) | calls `ci.yml`; its child checks appear as `Required validation / <job>`. Any child failure/cancellation/odd skip fails the run                                                                               |
| `build` (`Build Pages artifact`)   | `main` and `git rev-parse HEAD == GITHUB_SHA` asserted; frozen install; `validate-data`; prefixed build; catalog-drift assertion; Pages suite; route/heading smoke; R08 inventory gate; upload `github-pages` |
| `deploy` (`deploy`)                | runs in the protected `github-pages` environment; deploys the artifact; then the 17-route `curl` sweep and `app/tests/e2e/deployed-smoke.spec.ts`                                                             |

```bash
gh run list --workflow=deploy.yml --limit 5 --json databaseId,headSha,status,conclusion,createdAt
gh run view <run-id> --json jobs --jq '.jobs[] | [.name, .status, .conclusion] | @tsv'

# if the environment requires reviewers, the run waits here
gh api repos/minghao51/egg-n-bacon-housing/actions/runs/<run-id>/pending_deployments \
  --jq '.[] | {environment: .environment.name, current_user_can_approve, reviewer: [.reviewers[].reviewer.login]}'

# the deployed URL the job published, from the deploy step output
gh run view <run-id> --log --job <deploy-job-id> | grep -i "page_url\|https://minghao51.github.io"
```

Record: deploy run id, head SHA, every job conclusion, whether the environment gated a human approval (and who approved, if visible), the published `page_url`, and the two post-deploy smoke results. The deploy job uploads `playwright-report-deployed-smoke` **only on failure** — its absence means the step passed, so record the step conclusion explicitly anyway.

## 5. Live `deployed-smoke` command

This is approval #5. It is the only check that proves the live host delivers the pack as **stored bytes** (no `Content-Encoding`) at the manifest's size and sha256 and that the explorer hydrates real rows.

```bash
cd /home/howt/work/egg-n-bacon-housing/app

# install once; the spec uses the repo's pinned Bun and Chromium
bun install --frozen-lockfile
bunx playwright install chromium

DEPLOYED_ORIGIN='https://minghao51.github.io/egg-n-bacon-housing/' \
PLAYWRIGHT_HTML_OPEN=never \
  bunx playwright test tests/e2e/deployed-smoke.spec.ts
```

Bounded retries are built into the spec, not the command: **4 attempts** with **750 ms** backoff and a **20 s** per-request timeout, retried only on `5xx`, `404` and `429`; other `4xx` are not retried because a missing artifact will not appear by waiting. A fresh deploy needs the retries; a persistent 404 does not.

Failure interpretation (each message is tagged, so the cause is readable without a trace):

| Tag           | Meaning                                                        | First thing to check                                                                          |
| ------------- | -------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| `[NETWORK]`   | the origin never answered within the bounded retries           | is the deploy finished, is the URL right (trailing slash / base path), is it a network block? |
| `[HTML]`      | a `200` came back but it was not the JSON artifact             | an SPA/host fallback or a login page; the pack path is wrong for that host                    |
| `[TRANSPORT]` | the payload was transport-decoded (`Content-Encoding` present) | the host or a proxy is gzipping `.json.gz`; this is the F03 defect class                      |
| `[SIZE]`      | delivered length ≠ the manifest's                              | stale artifact, partial upload or a CDN serving an older generation                           |
| `[DIGEST]`    | delivered sha256 ≠ the manifest's                              | wrong generation served; compare the deployed commit SHA to `headSha`                         |
| `[HYDRATION]` | page loaded, no observed rows rendered from the pack           | island failure; check the console/network for a 404 or a manifest mismatch                    |

Record: origin, deployed commit SHA and deploy run id, date/time (UTC), exit code, and any tag. A local negative control is available and never contacts a host — run it if you need to show the smoke can fail: serve the artifact with `bunx astro preview` instead of `bun run preview` and the same spec fails with `[TRANSPORT]`/`[HYDRATION]` (recorded at R03).

## 6. Branch protection, `github-pages` environment and Pages settings

These are remote admin facts; a green workflow does **not** prove them. Read them, do not change them.

```bash
# branch protection on main: contexts, strictness, reviews, force-push/deletion
gh api repos/minghao51/egg-n-bacon-housing/branches/main/protection
gh api repos/minghao51/egg-n-bacon-housing/branches/main/protection/required_status_checks \
  --jq '{strict, contexts}'
gh api repos/minghao51/egg-n-bacon-housing/branches/main/protection/required_pull_request_reviews

# the protected environment that gates publication
gh api repos/minghao51/egg-n-bacon-housing/environments \
  --jq '.environments[] | {name, protection_rules, deployment_branch_policy}'
gh api repos/minghao51/egg-n-bacon-housing/environments/github-pages

# Pages: source, URL, status, custom domain, TLS
gh api repos/minghao51/egg-n-bacon-housing/pages \
  --jq '{build_type, html_url, status, cname, https_enforced, source}'
gh api repos/minghao51/egg-n-bacon-housing/pages/builds/latest --jq '{status, commit, created_at, updated_at}'
```

What to capture, and why each matters:

A `404` from the `/branches/main/protection` call means the branch is **unprotected** — record that as the finding, not as a command error. A missing `github-pages` environment entry (`404`) means no environment gate exists at all.

| Fact                                                     | Expected shape (from R02's design)                                                                                                | Why it is release-relevant                                                                                                    |
| -------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `required_status_checks.contexts`                        | contains the ten gate checks as GitHub displays them (§3), including `Dependency audit (all groups)` and `Dependency audit (app)` | without them, a red required job does not block a merge even though it blocks the deploy run                                  |
| `required_status_checks.strict`                          | recorded as-is                                                                                                                    | strict ("up to date before merging") changes what a green run proves                                                          |
| `required_pull_request_reviews`                          | recorded as-is (review count, dismiss-stale, code owners)                                                                         | the R02 protection claim is about merge, not only about the deploy graph                                                      |
| `allow_force_pushes` / `allow_deletions`                 | recorded as-is                                                                                                                    | a force-push to `main` can bypass every gate above                                                                            |
| environment `github-pages` `protection_rules`            | reviewers and/or wait timer, as configured                                                                                        | this is the human gate the deploy job waits on                                                                                |
| environment `deployment_branch_policy`                   | `main` only (`custom_branch_policies`, `protected_branches`, or unset)                                                            | the 2026-11-28 rehearsal showed a tag dispatch is rejected here with zero steps run — that protection is exactly this setting |
| Pages `build_type`                                       | `workflow` (deployment via `actions/deploy-pages`)                                                                                | a `legacy` source deploys from a branch and would bypass the gate entirely                                                    |
| Pages `status` / `html_url` / `cname` / `https_enforced` | recorded as-is; `html_url` is the `DEPLOYED_ORIGIN` input                                                                         | avoids smoking the wrong host                                                                                                 |

If any value differs from the expectation, that is a finding for the release decision — record it, and do not "fix" it under this runbook.

## 7. Rollback: identification, revert path, host smoke checks

**Not rehearsed against the live host.** This section documents what to do and labels what is evidenced. The mechanism rehearsal of 2026-11-28 established that the redispatch paths are unavailable; it did **not** restore anything. No `git revert` has ever been used as a rollback here.

### 7.1 Identify the previous artifact and revision (before an incident, not during one)

```bash
# last successful deploy runs
gh run list --workflow=deploy.yml --limit 5 --json databaseId,headSha,conclusion,createdAt

# the Pages artifact that run uploaded
gh api repos/minghao51/egg-n-bacon-housing/actions/runs/<run-id>/artifacts \
  --jq '.artifacts[] | select(.name=="github-pages") | {id, name, size_in_bytes, expired, created_at}'
```

Record three identities: the previous `main` commit **SHA**, the deploy **run id**, and the `github-pages` **artifact id**.`actions/upload-pages-artifact@v3` names it `github-pages` and the step in `deploy.yml` sets no `name`, so the filter above matches; re-read that step if the workflow changes. `gh run view <run-id> --json jobs` returns a **job** id — useful for logs, never the artifact identity. `expired: true` means retention has passed and the commit SHA is the only durable identity. The published site is derived from git, so the previous revision fully determines the previous artifact.

### 7.2 Revert path (accepted 2026-11-28)

```bash
git revert --no-edit <bad-sha>     # one revert per offending commit
git push origin main               # reruns the full gate and a fresh deploy
```

Then wait for the deploy run to go green and run the host smoke checks. **Do not** try these — both were measured and do not work:

- `gh workflow run deploy.yml --ref <commit-sha>` → `HTTP 422: No ref found` (a SHA is not a ref).
- dispatching from a tag → `deploy` is rejected by the `main`-only `github-pages` deployment branch policy after zero steps (2026-11-28, tag on `830c418`, run `46098745166`; production stayed on `cca4865` and answered `200`).

### 7.3 Host smoke checks after a revert

```bash
cd /home/howt/work/egg-n-bacon-housing/app
DEPLOYED_ORIGIN='https://minghao51.github.io/egg-n-bacon-housing/' \
PLAYWRIGHT_HTML_OPEN=never \
  bunx playwright test tests/e2e/deployed-smoke.spec.ts
```

Plus the route sweep the deploy job runs (same 17 routes and headings as the `Smoke check deployed Pages content` step in `.github/workflows/deploy.yml`):

```bash
ORIGIN='https://minghao51.github.io'
BASE='/egg-n-bacon-housing'
while IFS='|' read -r path heading; do
  body="$(curl -fsSL "${ORIGIN}${BASE}${path}")" || { echo "HTTP FAIL ${path}"; exit 1; }
  printf '%s' "$body" | grep -qF "$heading" || { echo "HEADING FAIL ${path} (${heading})"; exit 1; }
  echo "ok ${path}"
done <<'ROUTES'
/|Egg n Bacon Housing
/dashboard/|Overview
/dashboard/map/|A layer is a claim
/dashboard/trends/|Make the assumptions editable
/dashboard/segments/|Find an archetype
/dashboard/leaderboard/|Compare Areas
/explore/|Same year. Same housing type.
/research/trends/|A year of prices, with the sales behind them
/research/map/|A layer is a claim
/research/tools/|Make the assumptions editable
/research/segments/|Find an archetype
/analytics/|Stories with a visible evidence trail
/analytics/lease-decay/|Lease Decay Impact
/analytics/personas/investor/|Property Investor
/catalog/|Data Catalog
/catalog/platinum/unified_dataset/|Unified Dataset
/areas/bishan/|Bishan
ROUTES

asset="$(curl -fsSL "${ORIGIN}${BASE}/" | grep -o "${BASE}/_astro/[^\"]*\.css" | head -1)"
[ -n "$asset" ] && curl -fsSL "${ORIGIN}${asset}" > /dev/null && echo "ok ${asset}"
```

A `200` on `/` alone is not a rollback confirmation: the pack transport/digest/hydration checks and the base-prefixed hashed asset are the parts that fail when hydration breaks.

A rehearsal that would settle the open question — explicitly approved, and recorded as a rehearsal — is: deploy a known-good commit, deploy the next one, revert it, confirm the deployed smoke and the sweep pass on the reverted revision, and record the run ids of all three deploys. That is the evidence that does not exist today.

## 8. Release decision checklist

Local evidence is complete; remote evidence is empty. A release needs both columns.

| Requirement                                                        | Local evidence                                                           | Remote evidence                                  |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------ | ------------------------------------------------ |
| The candidate tree is committed and identified                     | working tree, uncommitted, at `dc987d9` + R01–R13 diffs                  | — (needs §2)                                     |
| The ten required gates pass on that commit                         | statically proven + unit-tested (`check_publication_gates.py`, 31 tests) | — (needs §3)                                     |
| R08 inventory gate passes on the built artifact                    | `STATUS: PASS` locally, 26 disclosed EXEMPT (R08)                        | — (needs §3.1 on the CI/deploy run)              |
| R10d freshness verdict                                             | PASS for the designated candidate (R10, manual); fail-closed artifact-bound gate in deploy build | — (owner must supply evidence bundle and run §3.2 for the actual candidate) |
| Publication gate actually blocks publication                       | failure-propagation simulated in tests                                   | — (needs the remote graph + §6 settings)         |
| The site serves this revision                                      | —                                                                        | — (needs §4 + §5)                                |
| The host delivers stored bytes, correct size/digest, hydrated rows | local form passed 3 tests; negative control fails as expected (R03)      | — (needs §5)                                     |
| Branch protection / `github-pages` environment / Pages source      | —                                                                        | — (needs §6)                                     |
| Rollback works against the live host                               | mechanism measured unavailable; revert path documented                   | — (never executed; see §7)                       |

### Remaining blockers (from the [acceptance matrix](2026-12-04-r13-acceptance-matrix.md))

| #   | Blocker                                                                                                                                                                                                                                                                                 | State                                                                                                                        | What clears it                                                                                                      |
| --- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| #3  | R12 evidence-pin re-sign for the five pinned `src/` files, ledgers and registry/citation pins | **Implemented locally and reviewed.** Pyright 83/12; ledgers regenerated by producers and approved exceptions/disclosure preserved | Independent scientific re-attestation if required by owner; otherwise no implementation action |
| #5  | Remote evidence: a committed tree, a CI/deploy run, the live `deployed-smoke`, the admin inspections and any rollback rehearsal                                                                                                                                                         | **Unexecuted.** Nothing is committed, deployed or probed                                                                     | Approval plus this runbook, executed, with §3–§7 recorded                                                           |
| #7  | Optional dependency for an automated accessibility/scanning engine                                                                                                                                                                                                                      | **Declined for now.** No dependency added; contrast, keyboard and reflow are asserted with existing Playwright and ARIA APIs | A new approval naming the engine and its scope; not needed for acceptance                                           |

Also still open, and not a blocker for a _local_ statement but a blocker for a _release_ statement: the pre-existing evidence drift (11 of 13 producers at R13, extended by later source edits) means the `evidence` workflow would fail if dispatched today. It is not in the publication graph, but a release record that quotes a ledger should re-measure it first.

**Decision rule.** Do not write "released", "deployed", "gated" or "rollback verified" until the corresponding remote row above holds an observed result with a run id or a captured API response. Until then the truthful status is the matrix's: a locally verified candidate whose publication, remote gate behaviour and rollback path are unproven.

### Record block (copy into the dated record when the runbook is executed)

```text
date (UTC)              :
operator                :
commit SHA              :
CI run id / conclusion  :
deploy run id           :
environment approval    : (reviewer, or "none required")
deployed page_url       :
deployed-smoke          : exit code, tags
17-route sweep          : pass/fail
branch protection       : contexts strict=… ; reviews=… ; force-push=… ; deletions=…
github-pages env        : deployment_branch_policy=… ; reviewers=…
Pages settings          : build_type=… ; status=… ; https_enforced=…
inventory step          : STATUS line
preflight (R10d)        : generation, exit code
rollback                : not executed / rehearsal run ids
```
