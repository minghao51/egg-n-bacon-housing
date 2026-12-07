# CI/CD Pipeline Guide

**Last Updated**: 2026-12-04 (R13: evidence trigger, job flows, local mirrors, publication inventory, release/rollback; follow-up sync: R08 gate enforced, dev-mode triage green)

## Overview

The repository currently uses two active GitHub Actions workflows:

| Workflow   | File                             | Purpose                                                                         |
| ---------- | -------------------------------- | ------------------------------------------------------------------------------- |
| CI         | `.github/workflows/ci.yml`       | Python linting, type checking, tests, dependency audits, E2E                    |
| Evidence   | `.github/workflows/evidence.yml` | Read-only evidence-producer drift checks (on demand only — `workflow_dispatch`) |
| Deploy App | `.github/workflows/deploy.yml`   | Build and deploy the Astro app to GitHub Pages                                  |

## CI Workflow

File: `.github/workflows/ci.yml`

The CI workflow runs these jobs:

1. `lint`
   - installs Python deps with `uv sync --dev`
   - runs the configured pre-commit checks
2. `typecheck`
   - runs the supported mypy target set for the core Python surface
   - runs `scripts/tools/pyright_ratchet.py`, a second checker gated as a
     **ratchet**: `pyright-baseline.json` records an error count per file, and the
     check fails when a count grows, when a file it has never seen reports an
     error, or when a count falls without the baseline being re-recorded. The
     recorded 238 errors are real debt (pandas stub friction across
     `utils/data_loader.py` and the test modules), frozen rather than ignored.
     Re-record deliberately with `--write` and say why in the commit; a pyright
     upgrade normally needs one in the same commit.
3. `security`
   - runs `uv run pip-audit --skip-editable` in the CI-parity environment (the
     dev group), which answers "is the environment we run green?"
4. `audit-python`
   - audits **every** group and extra in `uv.lock`, not just the dev group
   - exports the frozen lock (`uv export --frozen --all-groups --all-extras`)
     and runs `pip-audit -r` against that export with `--no-deps --disable-pip`,
     so nothing is installed and nothing is re-resolved
   - fails on any advisory not listed in the reviewed exception register; see
     [Dependency audit gates](#dependency-audit-gates-rel-4)
5. `audit-frontend`
   - runs `bun audit --json` in `app/` after `bun install --frozen-lockfile`
   - same register, `app-bun` scope, same failure rule
6. `test`
   - creates a minimal `.env`
   - runs pytest with coverage
   - enforces the core coverage floor
   - validates active docs with `scripts/tools/validate_docs_layout.py`
7. `e2e`
   - installs app deps with Bun
   - builds the Astro app (`/` base) with `bun run build`
   - serves the built `dist/` with `bun run preview`, which is
     `scripts/serve-dist.mjs` — the bounded artifact server that answers
     `.json.gz` with the stored bytes and no `Content-Encoding`
   - runs the whole suite with
     `PLAYWRIGHT_SERVER_COMMAND='bun run preview' PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' bun run test:e2e`,
     so `tests/e2e/artifact-delivery.spec.ts` proves real transport.
     `astro preview` cannot be used here: Vite's static middleware labels every
     `.gz` file `Content-Encoding: gzip` and the browser inflates it
   - the Pages-prefixed specs skip themselves here, because this build does not
     use the `/egg-n-bacon-housing/` base path and `PAGES_ORIGIN` is unset
8. `pages-e2e`
   - installs app deps with Bun 1.2.23 (`--frozen-lockfile`)
   - builds the real GitHub Pages artifact with `bun run build:pages`
     (`ASTRO_PAGES=true`)
   - asserts the regenerated `app/public/data/catalog.jsonl.gz` did not drift
     (`git diff --exit-code -- app/public/data/catalog.jsonl.gz`)
   - serves `dist/` under `/egg-n-bacon-housing/` with
     `node scripts/serve-pages-base.mjs` (port 4402, via `bun run serve:pages`)
   - runs `bunx playwright test tests/e2e/pages-base.spec.ts tests/e2e/artifact-delivery.spec.ts tests/e2e/nav-current.spec.ts`
     with `PAGES_ORIGIN=http://127.0.0.1:4402` and
     `PAGES_BASE_PATH=/egg-n-bacon-housing`, so the suite runs instead of
     skipping. `nav-current` asserts the one-page/one-location marker on every
     route (including the catalog pages); `artifact-delivery` covers raw pack
     delivery and traversal refusal under the prefix

`pages-e2e` is the release gate for the Pages base path: it is the only job
that exercises the prefixed build, and the deploy workflow runs the same
suite before publishing.

### Dependency audit gates (REL-4)

Two jobs gate advisories that the CI-parity `security` job structurally cannot
see. Before them, the only Python audit ran inside the `--dev` environment and
`bun audit` never ran at all.

| Job              | Tool                  | Scope                                                        | Installs?                |
| ---------------- | --------------------- | ------------------------------------------------------------ | ------------------------ |
| `audit-python`   | `pip-audit -r` (JSON) | every group and extra in `uv.lock` (dev, research, tracking) | no                       |
| `audit-frontend` | `bun audit --json`    | `app/bun.lock`, runtime and build-time alike                 | yes, `--frozen-lockfile` |

Measured at the audit baseline (`master-audit-2026-11-23`):

- dev group only: 165 dependencies, **0** advisories (the `security` job)
- every group and extra: 303 dependencies, **238 raw advisory records across 23
  packages** (the `audit-python` job)
- `app/`: **110 raw advisory records across 24 names** (the `audit-frontend`
  job)

The raw records are **not** unique CVEs. Both tools emit duplicate and alias
representations of one advisory — a PYSEC id plus its GHSA alias, or one GHSA
listed once per affected major range — so the reviewed set is 166 Python
advisories and, at baseline, 108 frontend advisories. Neither audit establishes
reachability: they report that a vulnerable version is installed, nothing more.

**Current state (2026-11-24), after remediation.** The frontend scope was cut
from 110 raw records across 24 names to **28 records across 8 names**:

- `dompurify` 21 records → 0. The version bump alone did not do it — the
  deprecated `@types/dompurify` stub declared `dompurify: "*"` and pinned a frozen
  nested `dompurify@3.3.1`; removing the stub deleted that copy.
- `astro` 14, `devalue` 11, `vite` 9, `h3` 4, `js-yaml` 4, `svgo` 4, `sharp` 3,
  `smol-toml` 3, `lodash` 2, `@babel/core` 1, `defu` 1, `rollup` 1, `zod` 1 → 0,
  via the Astro 7 major upgrade below plus a semver-range `bun update`.
- Remaining: `fast-uri` 12, `picomatch` 4, `postcss` 4, `nanoid` 3,
  `postcss-selector-parser` 2, `katex` 1, `source-map-js` 1, `yaml` 1. All are
  build-time transitives; each keeps a reviewed, dated entry.

The Python scope is unchanged at 238 raw records across 23 packages, and the
register is now 31 entries (23 Python + 8 frontend). Entries whose advisory an
upgrade closed were deleted rather than left to rot.

#### The exception register

`.github/security-audit-exceptions.yml` is the reviewed list of what the
repository accepts living with. Both jobs fail unless **every** finding is
covered by a live entry, so no advisory can pass silently and no suppression is
implicit.

Each entry declares:

- `scope` — `python-all-groups` or `app-bun`; a job only honours its own scope
- `package` — the affected package
- `advisories` — the exact advisory ids accepted (GHSA where one exists)
- `owner_role` — the role accountable for the next review, not a person
- `expires` — an ISO date: a hard deadline, not a reminder
- `rationale` — why the advisory is not reachable here, or why the fix is
  deferred

The gate is deliberately **id-level, not package-level or severity-level**: a
new advisory on an already-listed package fails the build until somebody
assesses it. Three outcomes are possible:

1. A finding with no matching entry (same package **and** one of the listed ids)
   becomes `::error::UNREVIEWED advisory` and the job fails.
2. A finding matched only by an entry whose `expires` has passed becomes
   `::error::EXPIRED exception` and the job fails. An acceptance that nothing
   enforces is not an acceptance.
3. An entry that matches nothing in the current audit is reported as a stale
   `::notice::` exception. Not a failure: an upgrade that closes an advisory must
   not be blocked on somebody deleting the leftover entry first, but the log
   names it, so dead entries get cleaned up.

Schema mistakes fail too: a missing field, a non-ISO date or an unknown scope is
an error rather than a silently ignored entry.

#### Triage a new advisory

1. Read the failure. Each line names the package, the advisory id, and either the
   fix versions (`pip-audit`) or the affected range and severity (`bun audit`).
2. **Try to fix it first.** An exception is for an advisory that cannot be closed
   by a change this repository will make now, not for one nobody has looked at.
   Use the upgrade path below.
3. If it cannot be fixed yet, assess reachability against real usage — the call
   site, whether the vulnerable mode is enabled, whether the input is
   attacker-controlled, whether it ships to a browser or runs only at build time
   — and add an entry in the **same pull request** that trips the gate. Give it
   an expiry one quarter out and a rationale that states the assessment, not the
   severity.
4. At expiry the job fails again, which forces the review: either fix it, or
   re-assert it with a fresh assessment and a new date.

A rationale that says only "low severity" is not a rationale. The frontend
entries state build-time-versus-runtime surfaces; the Python entries state the
reverse dependency that actually pulls the package in.

#### Lockfile upgrade path

Never hand-edit `uv.lock` or `app/bun.lock`, and never relax `--frozen` or
`--frozen-lockfile` to make a build pass.

Python:

```bash
uv lock --upgrade-package <name>   # transitive pin, no manifest change
# or raise the constraint in pyproject.toml, then:
uv lock && uv sync --dev --locked
uv run pytest tests/ -q --no-cov
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pip-audit --skip-editable
```

App:

```bash
cd app
bun update <name>   # or bump the range in app/package.json
bun install --frozen-lockfile
bun run test:unit && bun run astro check
bun run build
```

…then the E2E suites: `bun run test:e2e`, and the Pages-prefixed `build:pages`
plus `tests/e2e/pages-base.spec.ts` run with `PAGES_ORIGIN` and
`PAGES_BASE_PATH` set. A dependency bump that changes rendering has to pass both
the prefixed and the unprefixed suite, not just the unit tests.

#### Known in-range fixes, deliberately not taken here

Recorded so the next dependency change starts from a plan instead of a re-audit:

- **`dompurify`** — declared `^3.3.1`, installed 3.3.1; 3.4.16 and later (through
  3.5.0) satisfy the existing range and close all 21 DOMPurify entries. There is
  exactly one first-party call site (`DOMPurify.sanitize` in
  the `MarkdownContent` component under `app/src/components/`), so the blast
  radius is one
  component. This is the cheapest advisory reduction available and should land
  first.
- **`vite` 6.4.1** — 6.4.2 to 6.4.4+ are inside the Astro 5 range and clear the
  dev-server advisories.
- **`sharp` 0.34.5** — 0.35.x clears the inherited libvips/libheif/librsvg CVEs;
  it is an optional Astro image dependency and this app decodes no images.
- **`katex` 0.16.28** — the fix (0.18.2) is outside `^0.16.28`; in practice the
  advisory needs an enabled `trust` surface, which this app does not enable.
- Python: `langchain` 0.3.30, `langchain-core` 0.3.8x and `marimo` 0.23.x are
  inside their declared ranges, and most transitive research pins (`aiohttp`,
  `cryptography`, `pillow`, `pyjwt`, `pyasn1`, the `h2`/`hpack` stack) have fixes
  outside the current resolution. All of them are research-group surface:
  upgrading them is a dependency decision for that group with its own review, not
  a lockfile refresh to be slipped into an unrelated change.
  `langchain-experimental` and the `langgraph` family are exact (`==`) pins and
  cannot move without changing the manifest.

#### Astro 5.16.16 to 7.4.13: completed 2026-11-24

14 of the frontend advisories, including the critical AVIF RCE
(GHSA-26w7-cxv4-gfx2), were fixed only in Astro 6.1.6+ or 7.x, so closing them
required a **major** upgrade. It has now been done, with the full gate, and the
advisory entries were deleted because the advisories no longer apply.

Four breaking changes had to be handled, all in build configuration rather than
application code:

1. **`@astrojs/tailwind` is gone** — its peer range stops at Astro 5. Tailwind v3
   is now wired the documented way, through `app/postcss.config.mjs`
   (`tailwindcss` + `autoprefixer`) with the integration removed from
   `astro.config.mjs`. The compiled CSS still carries preflight, `.sr-only` and
   the config-derived classes.
2. **`unified is not a function`** — Astro 7 needs `@astrojs/markdown-remark@^7`
   as an explicit dependency to supply the processor factory.
3. **`markdown.remarkPlugins`/`rehypePlugins` are deprecated top-level keys** —
   migrated to `markdown.processor: unified({ ... })`, preserving the GFM and
   SmartyPants defaults Astro was coercing into the pipeline.
4. **`astro preview` auto-backgrounds under agent detection**, so Playwright's
   `webServer` observed "exited early". The scripts set
   `ASTRO_PREVIEW_BACKGROUND=0` (and `ASTRO_DEV_BACKGROUND=0`) to keep the
   foreground semantics the E2E harness depends on. This one only reproduces in
   agent/CI-like environments, so it is worth remembering when preview dies for
   no visible reason.

The AVIF advisory was never claimed reachable here — there is no `astro:assets`,
`<Image>` or AVIF usage under `app/src`, and the config declares no adapter and
no `output: 'server'`. The upgrade closed it structurally regardless.

### Evidence Workflow

File: `.github/workflows/evidence.yml`

This gate lives in its own workflow, not in `ci.yml`, because of its inputs: the
producers re-measure from the gitignored `data/pipeline/**` layers, which a
fresh checkout does not have (0 tracked files; the R2 sync carries only
`data/manual/**`). Running it on every pull request would make CI red by
construction for an input-provisioning gap that is an owner decision — and a
permanently red gate gets ignored, which is worse than no gate at all.

It is **dispatch-only** (`workflow_dispatch`). There is no `schedule` trigger and
no `push`/`pull_request` trigger. A weekly clock was added, reverted and then
declined on 2026-11-28: a ledger can only drift when a commit changes a file it
censes, so the run that matters is the one after a change, not the one after
seven idle days. Earlier revisions of this guide said "weekly" — that was wrong
(F20, corrected by R13).

Prerequisites, stated because the job cannot run from a clean checkout:
`data/pipeline/**` and the derived `data/analysis/**` tables are gitignored and
the R2 sync carries only `data/manual/**`, so the job restores what R2 can and
then fails closed with the missing inputs named. Making this a pull-request gate
would additionally need the sync scope extended to the generated
analysis/forecast surfaces and the app built, because one producer reads a
shipped asset from `app/dist`. That provisioning was **declined, not solved**, and
nothing below assumes it exists.

It is also **not part of the publication gate**: `deploy.yml` does not call it, a
red evidence run does not block a Pages deployment, and no release conclusion
should be drawn from whether it has run. The deployment gate is `validate` plus
the Pages artifact build (see [Deploy Workflow](#deploy-workflow)).

When it runs, it either re-measures every ledger or fails loudly with the missing
inputs named; there is never a silent skip.

The job:

- restores what the R2 sync can (`data/manual/**`) and fails closed if the
  pipeline layers under `data/pipeline/**` are still absent, so a missing input
  can never be read as "no drift"
- runs every read-only evidence producer's `--check` (those with a compare mode;
  `rental_yield_evidence.py` only writes and is skipped by name), listing each
  producer explicitly rather than globbing `scripts/tools/*_evidence.py`, so a
  renamed producer cannot silently drop out of the gate
- fails on any drift at all: there is no allowlist
- is bounded at 20 minutes

### Generated catalog drift

`bun run build:pages` (like `bun run build`) regenerates
`app/public/data/catalog.jsonl.gz` from `data/`. Both `pages-e2e` and the
deploy build run `git diff --exit-code -- app/public/data/catalog.jsonl.gz`
immediately after the build. The rewrite is deterministic for an unchanged
source tree, so a non-empty diff means the committed asset is stale and the
run must fail rather than publish a drifting artifact. The workflow does not
restore the file first: a diff is a real signal, not something to paper over.

### Evidence producer drift (REL-3)

The `evidence` workflow runs each read-only producer's `--check`, which
re-derives the ledger from this checkout and compares it byte-for-byte against
the committed artifact. Before it existed the checks were never automated, so a
ledger could drift silently.

**The drift debt is closed.** Nine producers failed their `--check` when the gate
was first wired (five drifted at the `449b921` audit baseline, four more because
concurrent work orders changed files their bounded scans read). They were held
in `ALLOWED_DRIFT` and `DISCOVERED_DRIFT` maps so the job failed on any _new_
drift. Both maps are now gone: every producer with a compare mode re-measures
byte-identically, and one drifting key fails the job.

The drift was classified before anything was regenerated, and the two classes
were fixed differently:

- **Prose-caused drift (the scan was wrong).** A producer that hash-pins prose
  drifts whenever that prose is edited for reasons unrelated to the evidence
  claim. `lease_decay`'s filename scan read two release-named planning
  documents as lease-named matches (`release` contains `lease`) and its token
  scan counted the drift notes that merely spell the method's name, so the act
  of recording a re-pin re-drifted the ledger. Re-pinning it would have been
  futile. Every producer that already excluded the D12 decision register by
  path now excludes the whole planning/spec surface `docs/plans/**`, and each
  ledger discloses that exclusion in its own scan metadata (its
  `excludedPrefixes` list, plus the reason in the adjacent `meaning`). Study
  prose under `docs/analytics/**` and the frozen legacy corpus are still
  scanned: those hold the method's own words, and excluding them would weaken
  the claims rather than the boundary.
- **Code-caused drift (the pin was right).** Where a producer pins source code
  that remediation genuinely changed, the pin is supposed to move. Those nine
  artifacts were regenerated and each diff was reviewed key by key: re-hashed
  source files, a quoted line that moved by one when `numpy.typing` was added,
  the evidence producer's `pyproject.toml` pin, and token hits in code that a
  work order actually edited. Every changed number is attributable to a
  reviewed source change or to the narrowing above.

A ledger re-pin is not a one-file change. `findings` (RS15) refuses to build when
any cited ledger no longer hashes to the `artifactSha256` its edition's sign-offs
pin in `app/src/components/studies/lib/edition-registry.ts`, and the archive
route fails closed the same way, so a regenerated artifact and its three
registry pins move together in one change. Reviewing the artifact diff is what
makes that re-pin legitimate; the pins are the mechanism, not a formality.

One defect surfaced while classifying: `price_forecasts`' filename scan claimed
to be independent of local test and build runs, but it counted `htmlcov/`
(written by pytest's own `--cov-report=html`), `.hypothesis/`, `coverage.xml`
and the Astro build cache, so `filesScanned` moved whenever anyone ran the
suite. Those tooling outputs are now excluded, exactly as the ledger always
said they were.

**Editing this guide can re-pin a ledger.** `docs/guides/**` is inside the
scanned surface. If a change here mentions a scanned method token, re-run the
affected producer, review the diff and commit the regenerated artifact with it.
Do not widen the exclusions to hide a match an absence claim rests on, and do
not allowlist drift: the gate fails on it, by design.

**Input prerequisite.** Every producer re-measures from the pipeline outputs
under `data/pipeline/**` and the derived tables under `data/analysis/**`, which
`.gitignore` excludes. A fresh checkout has none, and `scripts/00_sync_data.py`
syncs only `data/manual/**` and the geocode cache. The job restores what R2 can
and then **fails closed** with an actionable error if the pipeline layers are
still missing, so "no drift reported" can never mean "no inputs to measure".
Running the producers in CI therefore needs a data-restore step (run the
pipeline, or publish the layers to R2 and extend the sync) — this is separate
from, and older than, the drift work above.

## Deploy Workflow

File: `.github/workflows/deploy.yml`

The deploy workflow depends on the same required checks CI runs, so publication
is gated rather than independent (R02/F02):

1. `policy` rejects every ref except `refs/heads/main`, so a manual dispatch from
   a branch, a tag or a raw SHA cannot publish.
2. `validate` calls `ci.yml` (`uses: ./.github/workflows/ci.yml`), which is the
   single definition of the ten required jobs: `lint`, `typecheck`, `security`,
   `audit-python`, `audit-frontend`, `catalog`, `test`, `frontend`, `e2e`,
   `pages-e2e`. A failure, a cancellation or an unexpected skip anywhere in that
   call fails the deployment run; no job on the path sets `continue-on-error`.
3. `build` asserts `main` and that `git rev-parse HEAD` equals the triggering
   `GITHUB_SHA`, installs Bun 1.2.23, runs `bun install --frozen-lockfile`,
   `bun run validate-data`, `ASTRO_PAGES=true bun run build`, asserts the
   regenerated `app/public/data/catalog.jsonl.gz` did not drift, runs the
   Pages-prefixed suite against the built `dist/` on port 4402, greps the
   expected route headings, and uploads `app/dist/` with
   `actions/upload-pages-artifact`.
4. `deploy` needs **both** `validate` and `build`, runs in the protected
   `github-pages` environment, deploys the uploaded artifact, then runs two
   smoke checks: a `curl` sweep of 17 routes (expected heading per route plus the
   base-prefixed hashed CSS asset) and
   `app/tests/e2e/deployed-smoke.spec.ts` with `DEPLOYED_ORIGIN` set, which
   proves the live host serves the pack as stored bytes (no `Content-Encoding`)
   with the manifest's size and sha256 and that the explorer hydrates rows from
   it.

`scripts/tools/check_publication_gates.py` asserts that graph statically, and
`tests/test_publication_gates.py` simulates a failing required job. A pass there
is **not** evidence that remote branch protection, the `github-pages`
environment rules or Pages settings are configured: those are remote admin facts,
and no run of the workflow has been inspected from this working tree.

## Local Mirrors of CI

Python checks:

```bash
uv sync --dev
uv run ruff check .
uv run mypy
uv run python scripts/tools/pyright_ratchet.py
uv run pytest
uv run python scripts/tools/validate_docs_layout.py
```

Dependency audits (the `security`, `audit-python` and `audit-frontend` jobs):

```bash
# CI-parity environment only, as the `security` job runs it
uv run pip-audit --skip-editable

# every group and extra, from a frozen export, without installing anything
uv export --frozen --all-groups --all-extras --no-emit-project \
  --format requirements-txt > /tmp/all-groups.txt
uv run pip-audit -r /tmp/all-groups.txt --no-deps --disable-pip
```

Both audits exit `1` when they find something, so a local run trips `set -e`;
compare what it printed against `.github/security-audit-exceptions.yml` before
treating that exit code as a failure. The register gate itself is the last step
of `audit-python` and `audit-frontend` in the workflow (inline there, so it
cannot drift from the jobs it guards); its `UNREVIEWED` and `EXPIRED` lines are
the failures to act on.

App checks:

```bash
cd app
bun install --frozen-lockfile
bun run test:unit
bun run astro check
bun run validate-data
bun run build
PLAYWRIGHT_SERVER_COMMAND='bun run preview' \
  PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' \
  bunx playwright test
bun audit   # --json for the machine-readable shape the gate reads
```

Run the suite against the built artifact, as CI does. `bun run test:e2e` starts
`astro dev` instead and is a developer convenience, not release evidence: the six
pre-existing failures recorded at R03 were triaged and fixed test-only (locators
scoped past the Astro dev toolbar's shadow root, explicit hydration waits), so it
now reports **329 passed / 0 failed / 16 skipped** — see
[the dev-mode triage report](../plans/2026-12-04-dev-mode-triage-report.md). Dev
mode passing does not make it the release gate; the built-artifact and Pages
suites are. Build and test the root artifact **before** the Pages artifact:
`build:pages` overwrites `dist` with the prefixed build, so a root suite started
afterwards 404s every page.

Pages-prefixed checks (the `pages-e2e` job and the deploy gate):

```bash
cd app
bun run build:pages
git -C .. diff --exit-code -- app/public/data/catalog.jsonl.gz
PLAYWRIGHT_HTML_OPEN=never \
  PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages' \
  PLAYWRIGHT_BASE_URL='http://127.0.0.1:4402/egg-n-bacon-housing/' \
  PAGES_ORIGIN='http://127.0.0.1:4402' \
  PAGES_BASE_PATH='/egg-n-bacon-housing' \
  bunx playwright test tests/e2e/pages-base.spec.ts tests/e2e/artifact-delivery.spec.ts tests/e2e/nav-current.spec.ts --workers=2
```

If the run reports skipped tests, `PAGES_ORIGIN` was not set and the base path
was not actually covered. The last recorded run of those three specs
(2026-12-04, R11) reported **27 passed**; that number is a report, not a promise —
the specs themselves are the contract.

Deployed smoke. The live form needs an approval (spec §6) and a deployed origin;
the local form proves the procedure without contacting a host:

```bash
cd app
bun run build:pages
bun run serve:pages &
DEPLOYED_ORIGIN='http://127.0.0.1:4402/egg-n-bacon-housing/' \
  bunx playwright test tests/e2e/deployed-smoke.spec.ts
```

The last recorded local run of that spec (R03) passed 3 tests, and its negative
control against `bunx astro preview` failed with `[TRANSPORT]` and `[HYDRATION]`,
so the smoke does distinguish a decoding host from a correct one. Running it
against production is `DEPLOYED_ORIGIN='https://minghao51.github.io/egg-n-bacon-housing/'`
with the same spec — approval-gated, and not performed by this programme.

## Publication inventory gate (enforced, R08/F10)

`scripts/tools/public_inventory.py` inventories the published surface
(`app/public/data` plus the built `dist`) and scans the decoded JSON/JSONL/GeoJSON
text in both trees for credential shapes and person-level field names. Since the
owner approval of 2026-12-04 it is an **approved, enforcing gate**, wired into the
`e2e` job (immediately after `bun run build`) and into the deploy `build` job as
the last step before `actions/upload-pages-artifact`. The deploy and CI jobs
provision the interpreter with `astral-sh/setup-uv@v6`; the scanner is
stdlib-only, so `--no-project` installs no project dependencies.

```bash
# the exact command CI and deploy run (stdlib only, no project install)
uv run --no-project --python 3.12 python scripts/tools/public_inventory.py

# report-only: an unsettled violation is printed WOULD-FAIL and not enforced
uv run python scripts/tools/public_inventory.py --report-only

# focused tests
uv run pytest tests/test_public_inventory.py --no-cov -q
```

The tool needs a built `app/dist`; without one it reports `tree-missing` and
fails, so run `bun run build` first. The inventory itself is
`scripts/tools/public_inventory_allowlist.json`, whose `approval.status` is
`approved` (approved 2026-12-04). Current state on the real tree:

- Enforcing mode exits `0` with `STATUS: PASS`: the 26 `person-field-key`
  findings are suppressed by the two approved exceptions and disclosed as 26
  `EXEMPT` lines (13 per tree), with zero `FAIL` lines. A missing or non-approved
  approval block is a **configuration error** (exit `2`), so the gate cannot be
  repurposed onto an unapproved inventory.
- The exceptions cover parquet **column names** inside `data/catalog.jsonl.gz`
  (`block`, `street_name`, `address`, `postal_code`, `telephone_no`,
  `email_address`) and no row values. They are scoped to the `.parquet.columns`
  and `.schema.fields` JSON-path subtrees on a **segment boundary**, owned by
  `scripts/generate_catalog.py (data platform)`, and expire **2027-06-04**. After
  expiry they suppress nothing and the run fails closed with an
  `expired-exception` incompleteness in **both** modes.
- Report-only mode also reports `STATUS: PASS` today, for the same reason no
  violation is left unexcepted. It only diverges once a genuine violation
  appears: then it prints `WOULD FAIL — … not enforced` and exits `0`, while
  enforcing mode exits `1`. It is a preview switch, not a second gate.
- Unscannable or skipped data (malformed or oversized gzip, a missing `dist`
  tree, a symlinked entry) is `INCOMPLETE` and exits non-zero in both modes, so
  an unread file is never counted as clean.

Two caveats belong with the gate. The scanner is a **high-confidence heuristic**:
it mitigates accidental disclosure, it does not prove none can occur, and the 55
binary research assets are hashed rather than content-inspected. And the gate has
been proven only **locally**, with the exact command above: no GitHub Actions run
has executed it, so its remote behaviour is unverified. Read
[the R08 report](../plans/2026-12-04-r08-implementation-report.md) before changing
the allowlist — a new file, a reshaped generation set or a new artifact asset type
needs a reviewed inventory diff and re-approval, and the two exceptions need
re-approval at their expiry.

## Release and rollback

Read this together with
[R13 acceptance matrix](../plans/2026-12-04-r13-acceptance-matrix.md), which
records every finding's disposition and every open approval.

### What is verified, and what is not

Three different kinds of evidence exist and must not be conflated:

| Evidence                                                                          | Current state                                                                                                                                                                                                                                                           |
| --------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Local build, unit, Astro check, `validate-data`, root and Pages Playwright suites | Produced per slice on the working tree; see the R01–R12 reports                                                                                                                                                                                                         |
| Remote CI execution of the gate graph                                             | Not inspected. The graph is asserted statically by `check_publication_gates.py` and by unit tests; no workflow run from this working tree was reviewed                                                                                                                  |
| Deployed smoke against the live host                                              | Not run by this programme. The last recorded in-repo live probe is 2026-11-27/28 for `830c418`/`cca4865` ([next-stage handoff](../plans/master-audit-2026-11-23/04-next-stage-handoff.md)); the live revision today is a remote fact and must be re-probed, not assumed |
| Rollback                                                                          | Mechanism rehearsed 2026-11-28 (see below); no rollback has been executed against the live host, and none was executed for this working tree                                                                                                                            |

Nothing in this repository establishes that the current working tree has been
committed, deployed or probed live. Treat "deployed" as unverified until a
`deployed-smoke` run against the live origin is recorded with its approval.

### Identifying the previous artifact and revision

A rollback needs three identities recorded before, not after, an incident: the
previous `main` commit SHA, the deploy workflow run id, and the Pages artifact
that run uploaded.

```bash
# the last successful deploy runs: run id, commit SHA, conclusion, time
gh run list --workflow=deploy.yml --limit 5 --json databaseId,headSha,conclusion,createdAt

# the artifact that run uploaded, by name
gh api repos/{owner}/{repo}/actions/runs/<run-id>/artifacts \
  --jq '.artifacts[] | select(.name=="github-pages") | {id, name, size_in_bytes, expired, created_at}'
```

Record: the previous `main` commit SHA, the deploy workflow run id, and the
`id` of the `github-pages` artifact from the `build` job's run — that is what
`actions/deploy-pages` publishes.
`actions/upload-pages-artifact@v3` names it `github-pages` unless a `name` input
overrides the default, and the step in `.github/workflows/deploy.yml` sets none,
so the filter above matches; re-read that step before reusing the filter if the
workflow changes. `gh run view <run-id> --json jobs` returns each **job's**
`databaseId`, which is a job id, not an artifact — use it to find the `build` job
if you need its logs, never as the artifact identity. If the artifact reports
`expired: true`, retention has passed and the durable identity is the commit SHA
alone.

These commands are documented, not executed by this programme: no workflow run,
artifact or live host was queried. The published artifact is derived from git —
there is no database or session state — so the previous revision fully determines
the previous artifact.

### Rollback procedure

Owner decision 2026-11-28: **rollback is `git revert` on `main`.**

```bash
git revert --no-edit <bad-sha>      # one revert per offending commit
git push origin main               # triggers the full gate and a fresh deploy
```

Two mechanisms do **not** work and were measured, so do not reach for them:

- `gh workflow run deploy.yml --ref <commit-sha>` fails with
  `HTTP 422: No ref found` — a commit SHA is not a ref.
- Dispatching from a tag fails in the protected environment: the `github-pages`
  deployment branch policy allows `main` only, so `deploy` is rejected before it
  runs a step. The 2026-11-28 rehearsal (tag on `830c418`, run `46098745166`)
  produced exactly that — `build` succeeded, `deploy` failed after 2 s having run
  zero steps, and production stayed on `cca4865` and answered `200` afterwards.

What that rehearsal establishes: the redispatch paths are unavailable and the
environment policy protects production. What it does **not** establish: that a
`git revert` rollback restores service, because a revert has never been used as a
rollback against the live host. Any rehearsal or deploy needs explicit approval;
do not record one as done because this section exists.

After the revert's deploy run goes green, run the host smoke checks that the
`deploy` job runs, against the live origin:

```bash
cd app
DEPLOYED_ORIGIN='https://minghao51.github.io/egg-n-bacon-housing/' \
  bunx playwright test tests/e2e/deployed-smoke.spec.ts
```

Plus the route sweep from `.github/workflows/deploy.yml` (17 routes, expected
heading per route) and the base-prefixed hashed CSS asset check. A returning
`200` on `/` alone is not a rollback confirmation.

## Notes

- Every accepted dependency advisory is named, owned and dated in
  `.github/security-audit-exceptions.yml`; adding one is a reviewed change, not
  a config tweak. The two audit jobs enforce the expiry dates, so an acceptance
  cannot outlive its review.
- The app no longer relies on the older content-sync shell step.
- The app loads analytics markdown directly from `docs/analytics/` via Astro content collections.
- If deployment fails on missing app data files, regenerate or restore the expected contents of `app/public/data/` before re-running the workflow.
