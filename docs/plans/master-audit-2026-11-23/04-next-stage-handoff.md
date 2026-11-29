# Next stage — handoff after the 2026-11-23 audit remediation

- **Written:** 2026-11-27
- **Landed as:** PR [#4](https://github.com/minghao51/egg-n-bacon-housing/pull/4), merge commit `830c418`, 12 commits, 10/10 CI checks green, 131 files (+45.8k/−3.4k)
- **Audit of record:** [the pack](./README.md) — [discovery](01-discovery.md), [findings](02-findings.md), [remediation spec](03-remediation-spec.md) (§7.1 records the owner decisions taken)
- **Ledger review record:** [2026-11-24 ledger re-pin review](../../implementation/2026-11-24-ledger-repin-review.md)
- **Programme ledger:** [implementation README](../../implementation/README.md) — status-claim rule applies: every status statement cites a file or a test

## 0. Resume here

All 18 audit findings are closed and verified. Nothing in this document is a
half-finished change: the tree on `main` is green and deployable.

**Status of the queue as of 2026-11-28 — nothing here is blocked on work:**

| Item                                                      | Status                                                                          |
| --------------------------------------------------------- | ------------------------------------------------------------------------------- |
| §2.1 evidence gate                                        | **Closed** — on demand only; PR provisioning and the weekly clock both declined |
| §2.2 data refresh                                         | **Deferred by decision** — safe to run, not wanted yet; studies are unaffected  |
| §2.3 deploy verification                                  | **Done** 2026-11-27; live site probed                                           |
| §2.3 rollback                                             | **Rehearsed and closed** — `git revert` on `main`, no policy change             |
| §2.4 advisories                                           | Renew yearly (expire 2027-02-28)                                                |
| §2.5 canonical-JSON parity · §2.7 docs · §2.8 key hygiene | Open hygiene, no decision needed                                                |
| §2.6 Pyright                                              | **Gated 2026-11-28** — as a ratchet over 238 recorded errors (§2.4)             |

## 1. What is done, and what "done" was measured by

| Finding                                  | Severity  | Where it lives now                                                                                           |
| ---------------------------------------- | --------- | ------------------------------------------------------------------------------------------------------------ |
| CORE-1 warm-cache geocode contract       | HIGH 16   | `utils/geocoding.py` — one `_row_from_result` conversion for cold and warm; `_empty_row` fabricates nothing  |
| CORE-2 pagination completeness           | HIGH 12   | `adapters/datagovsg.py` — envelope validation at any offset, terminal reconciliation vs advertised `total`   |
| CORE-3/4 R2 sync integrity + containment | HIGH 16+8 | `scripts/00_sync_data.py` — one containment resolver, exact-size filter, `--verify-content`, recorded sha256 |
| CORE-5 failed refresh became no-op       | MED 9     | `scripts/40_refresh_rolling.py` — rerun decided from selected work, not deletions                            |
| CORE-6 pacing burst                      | MED 8     | `utils/geocoding.py::_RateLimiter.wait` — slot reservation                                                   |
| UI-1 verified bytes                      | MED 9     | `utils/release-manifest.ts` + `hooks/useGzipJson.ts` — rendered payloads are the hashed buffers              |
| UI-2 map accessibility                   | MED 9     | `dashboard/PriceMap.tsx` — labelled area select, `aria-pressed`, `dt`/`dd` inspector, escaped tooltips       |
| UI-3 handoff dropped scope               | MED 9     | `dashboard/map/lib/handoff.ts` — one serializer over the explorer's own vocabulary                           |
| UI-4 financing boundaries                | MED 6     | `tools/lib/tool-amortization.ts` — cash purchase, `expm1`/`log1p`, fail-closed                               |
| REL-1 Pages gate                         | MED 6     | `.github/workflows/ci.yml` `pages-e2e`; `deploy.yml` runs the same suite                                     |
| REL-2 evidence artifact integrity        | MED 6     | `studies/lib/edition-registry.ts` + archive route — build-time verification of the cited ledger              |
| REL-3 producer checks in CI              | MED 9     | `.github/workflows/evidence.yml`                                                                             |
| REL-4 advisory gates                     | MED 9     | `audit-python` / `audit-frontend` jobs + `.github/security-audit-exceptions.yml`                             |
| ARCH-1 type scope                        | MED 6     | `pyproject.toml` 11→25 entries (46 files); `tests/test_type_scope.py` guard                                  |
| ARCH-2 duplicate layer resolver          | MED 6     | `config.resolve_layer_paths` authoritative; `layer_writer` re-exports                                        |
| DOC-1 ledger drift                       | LOW 4     | `docs/implementation/README.md` reconciled                                                                   |
| DEP-1 unreferenced deps                  | LOW 3     | `rapidfuzz`, `pytest-mock`, `pytest-asyncio` removed                                                         |
| B3 dependencies                          | —         | DOMPurify 3.5.0, Astro 7.4.13                                                                                |

**Verified at merge:**

| Gate               | Result                                                              |
| ------------------ | ------------------------------------------------------------------- |
| Python             | 1,204 passed, 54 skipped (baseline 1,136)                           |
| Frontend unit      | 575 passed (baseline 534)                                           |
| Root E2E           | 241 passed / 9 skipped (baseline 237/9)                             |
| Pages-prefixed E2E | 9 passed / 0 skipped — now runs in CI and before deploy             |
| `astro check`      | 0 errors / 0 warnings / 21 hints (baseline 22)                      |
| `mypy`             | clean on 46 files (was 29)                                          |
| Evidence producers | 13/13 `--check` pass, twice consecutively, **no allowlist**         |
| Audit scopes       | python-all-groups 238 findings / 23 entries; app-bun 28 / 8 entries |
| Live suites        | 36 passed, 18 skipped against real providers (opt-in, `EGG_LIVE=1`) |

**The single most important live result**, because it de-risks the HIGH fix
everyone would otherwise discover in production: **all 18 ingested resources
advertise exactly the rows their `next` chain yields** — `hdb_rental`
215,469/215,469 across 22 pages, `hdb_resale` 245,441/245,441 across 25. CORE-2's
hard fail is therefore safe on today's data. Re-run it before relying on that
claim for a new source:
`EGG_LIVE=1 EGG_LIVE_DEEP=1 uv run pytest tests/test_live_datagovsg.py -m live -s -k deep`
(~6 min; it paces and honours `Retry-After`).

## 2. Open work

### 2.1 Evidence gate in CI — closed 2026-11-28, on demand only

**Decision (owner, 2026-11-28): the gate stays `workflow_dispatch`-only. The
weekly schedule was removed too, and the pull-request provisioning was declined.**
The workflow header records the reasoning; the short version:

- A ledger is a census of committed files, so it can only drift when a **commit**
  changes one. The run that matters is the one after a change — not the one after
  seven idle days.
- The one thing a clock catches that a push does not is environment-dependent
  drift (a ledger pinned to files present locally but absent from the runner).
  That class was fixed at the root when the scan surface became tracked-only.
- Making it a PR gate needs six more inputs, one of them a build output
  (`app/dist/data/analysis/causal_did_analysis.png`). Provisioning a build
  artefact as an evidence input is a poor trade for a guard on ledgers that are
  already reviewed; CI's `test` job already covers the pipeline that produces
  them.

**Kept for the record** — the six inputs a clean-checkout run asked for, i.e. what
the declined work would have had to provision:

```
data/pipeline/01_bronze/external/HawkerCentresGEOJSON.parquet
data/pipeline/01_bronze/bronze_manifest.json
data/analysis/lease_decay/lease_decay_analysis.csv
data/analysis/feature_importance/model_comparison.csv
data/forecasts/hdb_price_forecasts.csv
app/dist/data/analysis/causal_did_analysis.png   <- a BUILD OUTPUT
```

**Watch the cost model if this is ever revisited:** every producer is a census
over files. Anything untracked — generated output, prose, formatter output —
cannot be in a hash CI must reproduce. That rule caused four separate re-pins in
one branch; see §4 (traps 7–8).

### 2.2 First authorised data refresh — deferred 2026-11-28

The audit's gate was "do not refresh until CORE-1/2/3 are fixed". They are, so the
refresh is **safe**; the owner has decided it is **not yet wanted**. Recorded here
so a later reader does not treat the absence of a refresh as an oversight:

- **Nothing is wrong.** `/data` states the published cutoff (2026-10) and every
  figure carries its period. The site is an honest snapshot, not a stale one.
- **A refresh does not require re-analysing the studies.** They are separate
  planes: the pipeline data would move and some ledgers would re-pin; each study
  is a frozen edition pinned by `editionSha256` with its own evidence artefact and
  cutoff, and stays exactly as signed. Re-running a study against a new window is
  a _new research run producing a new edition_ — its own decision.
- **Do it when** you want fresher published numbers and have time to review the
  ledger diffs, ideally in the same cycle as a study you want re-run so data and
  analysis move together. One caveat: refreshing widens the gap between the live
  observed figures and the studies' cited cutoffs. That is labelled, but visible.

Commands, when that day comes (unchanged):

```bash
uv run python scripts/40_refresh_rolling.py --stale-only --run   # retries a failed fetch by design
uv run python main.py --stage all                                 # supported entrypoint
uv run python scripts/tools/validate_docs_layout.py
uv run python scripts/99_cleanup.py                               # cache stats + clear
```

Then regenerate the catalog (`scripts/generate_catalog.py`), re-run the 13
evidence producers (expect drift — a refresh moves data-derived numbers), and
**review each ledger diff before re-pinning**. A refresh is where CORE-5's retry
and CORE-2's reconciliation earn their keep: watch for
`IncompleteDatasetFetchError` and treat it as a real finding.

### 2.3 Post-merge deploy verification — verified 2026-11-27; rollback open

CI re-runs on `main` and `deploy.yml` fires on merge. Probed live about 8
minutes after the handoff landed. **Five of six confirmed; only rollback (6) is
open.**

| #   | Check                                                         | Result                                                                                                                                                                                                                                                                                                                                                                                   |
| --- | ------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | `deploy.yml` for the merge commit                             | ✓ run `46002930369` (`830c418`): build 52s, deploy 15s, both success. The post-handoff `cca4865` deploy (`46003377862`) is green too, as is its full CI run                                                                                                                                                                                                                              |
| 2   | Pages serves `/egg-n-bacon-housing/` with no same-origin 404s | ✓ 13 published routes 200 (`/`, `/explore/`, `/research/{trends,map,segments,tools}/`, `/dashboard/`, `/dashboard/{leaderboard,segments,trends,map}/`, `/analytics/`, `/catalog/` + four layers, `/analytics/{data-sources,findings,rental-yields,mrt-impact,lease-decay}/`, `/analytics/personas/first-time-buyer/`). Zero 4xx/5xx across 46 `/explore` and 55 `/research/map` requests |
| 3   | `/explore` verifies its pack (UI-1)                           | ✓ renders `generation 2c30e2aa836c`, "the same verified pack", 12 months to 2026-10, 25,483 sales / S$631,000 median, 24 of 45 areas. No `unverified` / `mismatch` / `failed to verify` string anywhere in the body                                                                                                                                                                      |
| 4   | `/research/map` keyboard-only + handoff (UI-2/UI-3)           | ✓ focus `#map-area-select` (native `<select>`, `<label for>` = "Area") → `ArrowDown` → `Enter` sets `area=ANG+MO+KIO` with no pointer event; inspector is a `dl` with 6 `dt`/`dd` pairs; "Open observed comparison" → `/egg-n-bacon-housing/explore?property=all&period=whole&area=ANG+MO+KIO` (property **and** period carried)                                                         |
| 5   | Archive renders approved editions (REL-2)                     | ✓ all 15 approved editions 200 at `/analytics/archive/2026/<editionId>/<seriesSlug>/`; `data-sources-2026-11-14` shows "Archived edition / … / Published 14 Nov 2026" and "Approved edition: three recorded sign-offs cover the evidence artifact". 3 legacy editions sampled, also 200                                                                                                  |
| 6   | **Rollback rehearsal**                                        | ✗ still unrehearsed — third audit it survives                                                                                                                                                                                                                                                                                                                                            |

**Route probes that are not defects** — do not re-file these as 404s:
`/areas/` has no index (only `app/src/pages/areas/[slug].astro`), and
`/data-sources`, `/about` and `/privacy` are not routes at all; "Data Sources"
resolves to `/analytics/data-sources/`. The published route list is exactly the
`src/pages` tree.

**Rollback has now been rehearsed — and the previous claim in this file was
wrong.** Recorded 2026-11-28:

1. `gh workflow run deploy.yml --ref <previous-sha>` **does not work**: a commit
   SHA is not a ref, and the dispatch returns `HTTP 422: No ref found`. The
   earlier "rollback is one command" line in this document was never tested.
2. A tag at the old commit does dispatch: tag `rollback-rehearsal-830c418` on
   `830c418` produced run `46098745166` — **`build` succeeded, `deploy` failed
   after 2 s having run zero steps**. Cause: the `github-pages` environment has a
   custom deployment branch policy allowing **`main` only**
   (`gh api repos/:owner/:repo/environments/github-pages/deployment-branch-policies`),
   so the job is rejected before any step executes.
3. Production was protected, not broken: the live site stayed on `cca4865` and
   was verified `200` afterwards. The tag was deleted once the result was
   recorded.

So a rollback is **not** "dispatch the old commit". The three real options:

| Option                             | How                                                                                            | Cost / risk                                                                                     |
| ---------------------------------- | ---------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| **Revert on `main`** (recommended) | `git revert <bad-sha>` and push                                                                | One CI cycle; audit-trailed; the full gate runs on the revert. Leaves the bad commit in history |
| Allow a rollback ref               | Add a tag or branch pattern to the environment's deployment branch policy, then dispatch on it | Admin action + a second rehearsal to prove it; changes the release contract                     |
| Force-push `main` backwards        | not recommended                                                                                | Bypasses every gate and rewrites history                                                        |

**Decision (owner, 2026-11-28): closed. Rollback is `git revert` on `main`, and
no deployment-policy change will be made.**

The reasoning, because this reverses the framing of the audit:

- The published artefact is **derived from git**. There is no database, no session
  state, no partially-migrated schema — nothing to restore that the repo cannot
  regenerate. A revert _is_ the rollback, and it carries a review, a full gate and
  an audit trail that a re-deploy of an old tag does not.
- The `main`-only environment policy is not the defect it looked like. It is the
  guard that prevented a stray tag from publishing during the rehearsal itself.
  Weakening it to save three to five minutes trades a permanent safety property
  for a convenience.
- The gap recorded across three audits was a gap in **practice**, and it is now
  closed by having rehearsed the mechanism and measured its cost (~one CI cycle).

Re-open only if an urgent revert ever proves too slow in anger, and then prefer a
`release-*` tag discipline over a branch-policy exception.

### 2.4 Pyright — gated 2026-11-28, as a ratchet (audit §2.6)

**Decision (owner, 2026-11-28): use pyright as well.** Until now it was neither
gated nor declared out, so it ran nowhere and `pyrightconfig.json` was unread.

It cannot be gated at zero: a first full run reports **238 errors in 25 of 134
analysed files** — almost all pandas stub friction (`list[str]` where a
`SequenceNotStr` is wanted; `utils/data_loader.py` alone accounts for 63) plus the
144 in the test modules. Cleaning that up is a project of its own, and an un-gated
checker is decoration.

So it is a **ratchet**, the same shape as the frontend layout budget.
`pyright-baseline.json` records an error count per file; `scripts/tools/pyright_ratchet.py`
fails when

- a file's count grows,
- a file the baseline has never listed reports an error,
- or a count **falls** without the baseline being re-recorded — a recorded number
  that no longer matches the tree is a stale claim, so `--write` locks the gain in.

Wired into `pre-commit` (`pyright-ratchet`, immediately after mypy) and the CI
`typecheck` job, so neither path can skip it. A pyright upgrade changes
diagnostics and normally needs a `--write` in the same commit: read that diff,
because counts that move up are new debt, not a recording artefact.

**First find, already fixed.** The one error in `src/` that was not stub noise was
a real latent hazard, not an annotation problem:
`onemap.setup_onemap_headers` declares `dict[str, str]` and could fall off the end
of its body, handing a caller `None`. Every branch above does return or clear the
token, so the terminal `if not access_token:` guard was unreachable — exactly the
kind of invariant that quietly rots. It now returns unconditionally and the
baseline records 237.

Note for whoever revisits: `pyrightconfig.json` `ignore`s four files
(`components/features.py`, `ingestion/datagov.py`, `utils/proximity.py`,
`utils/school_features.py`). That is scope, not a clean bill of health — mypy
covers them, pyright does not.

## 3. Owner decisions outstanding

Four of five are now decided. The table stays as the record of what was asked and
what was answered, dated.

| #   | Decision                                                                                         | Decided (2026-11-28)                                                                 |
| --- | ------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------ |
| 1   | Evidence gate: provision for PRs (§2.1) or leave weekly/on-demand                                | **On demand only.** PR provisioning declined; the weekly schedule removed too (§2.1) |
| 2   | Audit exceptions: keep renewing per-advisory entries, or take the majors that close them in bulk | **Renew yearly.** Entries expire 2027-02-28                                          |
| 3   | Pyright: gate or declare out (§2.6)                                                              | **Gated** as a ratchet, 238 recorded errors (§2.4)                                   |
| 4   | Rollback rehearsal (§2.3)                                                                        | **Rehearsed and closed.** `git revert` on `main`; no policy change (§2.3)            |
| 5   | R2 secrets now exist on the repo for the evidence job; keep or remove                            | **Keep**                                                                             |

## 4. Traps that cost real time — read before repeating the work

These are all reproducible, and each one produced a wrong conclusion at least
once in this branch.

1. **`envDir` is a Vite option, not an Astro one.** A top-level `envDir` in
   `astro.config.mjs` is silently ignored, so a key in the root `.env` never
   reaches the bundle. It must be `vite: { envDir: ".." }`. Verify by writing a
   marker **into `.env`** and building — testing with a process env var proves
   nothing, because that path bypasses `.env` loading entirely.
2. **`build:base` is not `build`.** `bun run build:base` omits
   `PUBLIC_OBSERVED_RELEASE=v2`, which makes 9 `/explore` E2E tests fail. Use
   `bun run build` for E2E.
3. **Builds rewrite `app/public/data/catalog.jsonl.gz`.** Restore it
   (`git checkout -- app/public/data/catalog.jsonl.gz`) after every build, or it
   becomes an accidental commit.
4. **`@types/node` must be declared.** It arrived transitively and the Astro/Vite
   major pruned the provider; a stale local `node_modules` hid it while CI
   reported 118 errors. When a type error exists in CI but not locally, suspect
   an undeclared transitive and check the lockfile.
5. **`detect-secrets` rewrites `.secrets.baseline`** to refresh line numbers, and
   then refuses to run because the baseline is "unstaged". The only stable state
   is the file the hook itself emits — run it, stage the result, run it again
   (expect exit 0), then commit.
6. **Format before you pin.** A `pre-commit run --all-files` pass reformatted
   five source files after a ledger re-pin, re-drifting four ledgers on their
   pre-format hashes. Whitespace counts.
7. **Ledger pins are censuses.** Adding any file (`filesScanned` +1) re-pins
   several ledgers. `findings` (rs15) pins its siblings' hashes, so it must be
   regenerated _last_; it is self-excluded, so one extra cycle settles it.
8. **Anything untracked cannot be pinned.** `data/analysis` was a scan root; it
   exists on a worktree (38 files) and not in CI, so the ledger was
   unreproducible by construction.
9. **A producer may read `app/dist`.** That is why the evidence gate needs a
   build. Prefer pointing such a producer at committed source.
10. **Bumping Playwright moves the browser build.** `@playwright/test` 1.65
    needs `chromium_headless_shell-1255`; without `bunx playwright install
chromium` every E2E fails in ~1 ms with a launch error, which looks like a
    site outage.
11. **`git checkout -- <path>` restores from the index, not HEAD.** After
    staging, that is not the reset you want; use `git checkout HEAD -- <path>`.
12. **A new advisory can redden CI with no code change.** `virtualenv`
    PYSEC-2026-4402 appeared mid-branch. Fix in range; never blanket-renew.
13. **A 404 on a URL you guessed is not a broken route.** A live-404 sweep of
    invented paths (`/areas/`, `/data-sources`, `/about`, `/privacy`) finds 404s
    that are the correct answer. Diff the probe against `find app/src/pages`
    before calling anything a same-origin 404.
14. **`build:pages` leaves `dist/` on the Pages base; serving it at `/` voids every
    measurement.** After `bun run build:pages`, `bun run preview` on `:4321`
    requests `/egg-n-bacon-housing/_astro/*` and 404s every asset: the CSS never
    loads, so Tailwind's `hidden`/`lg:*` do nothing, both navs render, and layout
    checks report phantom breakage. This cost one wrong "two visible navs"
    conclusion. Re-run `bun run build` before any browser check at the root base.

## 5. Commands

Full gate (what CI enforces, plus what it does not):

```bash
uv run pytest tests/ -q --no-cov
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run python scripts/tools/validate_docs_layout.py
uv run python scripts/tools/validate_agent_skills.py
uv run python scripts/tools/check_catalog.py
uv lock --check || uv lock            # the pre-commit `uv-lock` hook gates this
git diff --check

cd app && PATH="$HOME/.bun/bin:$PATH" bun install --frozen-lockfile
cd app && PATH="$HOME/.bun/bin:$PATH" bun run test:unit
cd app && PATH="$HOME/.bun/bin:$PATH" bun run astro check     # 0/0/21
cd app && PATH="$HOME/.bun/bin:$PATH" bun run validate-data
cd app && PATH="$HOME/.bun/bin:$PATH" bun run build            # NOT build:base
cd app && PLAYWRIGHT_HTML_OPEN=never \
  PLAYWRIGHT_SERVER_COMMAND='bun run preview -- --host 127.0.0.1' \
  PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' \
  PATH="$HOME/.bun/bin:$PATH" bunx playwright test --workers=2   # 241/9
cd app && PATH="$HOME/.bun/bin:$PATH" bun run build:pages
cd app && PLAYWRIGHT_HTML_OPEN=never PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages' \
  PLAYWRIGHT_BASE_URL='http://127.0.0.1:4402/egg-n-bacon-housing/' \
  PAGES_ORIGIN='http://127.0.0.1:4402' PAGES_BASE_PATH='/egg-n-bacon-housing' \
  PATH="$HOME/.bun/bin:$PATH" bunx playwright test tests/e2e/pages-base.spec.ts --workers=2  # 9/0
git checkout -- app/public/data/catalog.jsonl.gz
```

Evidence + audits:

```bash
for p in amenity_impact causal_inference facility_premiums findings lease_decay \
         macro_sensitivity market_segments mrt_impact price_forecasts school_quality \
         spatial_autocorrelation spatial_hotspots temporal_evolution; do
  uv run python scripts/tools/${p}_evidence.py --check || echo "DRIFT: $p"
done
uv run pip-audit --skip-editable                                  # CI-parity scope
actionlint .github/workflows/*.yml
```

Live (opt-in, real network):

```bash
EGG_LIVE=1 uv run pytest tests/ -m live -q --no-cov
EGG_LIVE=1 uv run python scripts/00_sync_data.py --verify --only evidence --verify-content
```

Toolchain rules: Python only through `uv run`; Bun pinned at **1.2.23**
(`~/.bun/bin`, `/.bun-version`); never `npm i -g bun`; a bun upgrade that rewrites
`app/bun.lock` is a revert.

## 6. Where the evidence lives

| Question                                       | File                                                                                        |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------- |
| What was measured, and with what limits        | [01-discovery.md](01-discovery.md)                                                          |
| Every finding with `path:line` and a probe     | [02-findings.md](02-findings.md)                                                            |
| Phases, gates, gap register, owner decisions   | [03-remediation-spec.md](03-remediation-spec.md)                                            |
| Machine-readable delta baseline                | [baseline.yaml](baseline.yaml)                                                              |
| Runtime logs and reproduced probes             | [evidence/](evidence/)                                                                      |
| Why nine ledgers moved and how it was reviewed | [2026-11-24-ledger-repin-review.md](../../implementation/2026-11-24-ledger-repin-review.md) |
| CI/CD contract                                 | [docs/guides/ci-cd-pipeline.md](../../guides/ci-cd-pipeline.md)                             |
| R2 sync + live validation                      | [docs/guides/r2-sync-guide.md](../../guides/r2-sync-guide.md)                               |
| Programme status ledger                        | [docs/implementation/README.md](../../implementation/README.md)                             |
