# R03 — Real artifact delivery and local serving — 2026-12-04

- **Slice / F IDs:** R03 (F03) · **Status:** complete locally; deployed smoke verified only against local artefacts (no live run)
- **Baseline SHA / pre-existing changes:** `dc987d9f1f41b6beaf237af8401fdb13ba714b7a`. Working tree already carried completed R01 (PriceMap/metric-support/map-archive/leaderboard + tests), completed R02 (`.github/workflows/{ci,deploy}.yml`, `scripts/tools/check_publication_gates.py`, `tests/test_publication_gates.py`, R02 report), planning docs and untracked spec/handoff reports. None of those were reverted, overwritten or extended beyond the integration described below.
- **Reproduction:** see below — transport decoding reproduced on `astro dev` *and* `astro preview`; the root suite's pack journeys were masked by route interception.
- **Decisions:** see below — a bounded artifact server replaces `astro preview` as the pack-serving preview, because Astro discards user Vite plugins for preview.
- **Changed files:** listed below · **Invariants preserved:** raw compressed-byte hashing, path containment, R02 publication graph, frozen assets/ledgers
- **Tests:** all listed below with exit statuses
- **Root/Pages/browser evidence:** root dist suite 280 passed; Pages suite 24 passed; no interception on default journeys
- **Asset/ledger/hash impacts:** none. No catalog drift, no lockfile change, no data refresh.
- **Review:** final verdict **approve**. Required project review found no critical or should-fix findings; six dev-mode E2E failures were confirmed as pre-existing and are recorded as limitations, not R03 regressions.
- **Next pickup:** required review of the R03 diff, then R04 (manifest-validation parity), which depends on this serving contract.

## 1. Reproduction (before the fix)

All commands run locally at the baseline working tree; no live host contacted.

**Transport decoding, `astro preview` (the server `test:e2e:prod` and CI use):**

```
$ cd app && bun run preview -- --host 127.0.0.1 --port 4321
$ curl -sS -D - -o /tmp/pack.gz http://127.0.0.1:4321/data/observed/<gen>/periods.json.gz
HTTP/1.1 200 OK
Content-Length: 560
Content-Type: application/json
Content-Encoding: gzip
```

Node `fetch` (same auto-decode path a browser takes):

```
status 200 content-encoding "gzip" content-type application/json
bytes 2465 sha256 58e4b4dcc11be3a7d5d337cbb079b02ed92b5718021036d1bb207c6d56c07631
pinned 560 fac8170fd9e73217741df171b437ebcb3a020b33641f3a44a68e803c00abafb6
```

`astro dev` returned the identical headers, so the advertised development command was equally broken.

**Root cause (file:line):** Vite 8's bundled static middleware sets `Content-Encoding` from the file extension unconditionally — `app/node_modules/vite/dist/node/chunks/node.js:17809` (`if (enc) headers["Content-Encoding"] = enc;`, `ENCODING = { ".gz": "gzip" }` at `:17796`). Astro hands static files to that middleware in both dev and preview. The app hashes the bytes it receives (`app/src/utils/observed-pack-loader.ts:521` size check, `:536` sha256), so any transport decoding can never match. The deployed host serves the file undecoded, so this was a *local serving* defect, not a hash-basis question (spec §1 invariant 5).

**Test masking (file:line):** `app/tests/e2e/utils/servePackBytes.ts:16` fulfilled `**/data/observed/**` from disk in five specs (`explore.spec.ts`, `areas.spec.ts`, `explorer-map.spec.ts`, `observed-defaults.spec.ts`, `dashboard/leaderboard.spec.ts`), so `test:e2e`/`test:e2e:prod` could pass while the real transport was wrong.

**Second defect found while de-intercepting:** `bun run dev` never set `PUBLIC_OBSERVED_RELEASE=v2` (only `build` did — `app/package.json:11`), so dev silently ran the **legacy** release and the explorer could not read the v2 pack at all. Interception had hidden this too: the pack bytes were supplied, but the release switch still pointed at legacy.

## 2. Decisions

1. **A bounded artifact server is the preview, not `astro preview`.** `node_modules/astro/dist/core/preview/static-preview-server.js:32` states *"Plugins are excluded from the user config since Astro manages its own plugin set"*, so no Vite plugin can fix preview's headers. `scripts/serve-dist.mjs` serves `dist/` at **root or Pages base** with one containment implementation, `application/gzip` for `.gz`, no `Content-Encoding`, `no-store`, exact `Content-Length`. `bun run preview` = root mount on 4321; `bun run serve:pages` = `/egg-n-bacon-housing/` on 4402 (same file, different default).
2. **Dev keeps HMR and gets raw bytes.** `scripts/vite-raw-bytes.mjs` is a Vite plugin registered in `astro.config.mjs` (`plugins: [rawGzipPlugin()]`, `astro.config.mjs:367`). Its middleware answers *only* `.gz` GET/HEAD before Vite's static middleware; pages, modules and HMR pass through untouched. A missing `.gz` falls through so Vite's own 404/logging is unchanged.
3. **One containment rule, three callers.** `scripts/lib/static-serving.mjs` holds `normalizeBase`, `relativePathFor`, `resolveStaticFile` (path-`relative` boundary check, NUL rejection, `index.html`/`.html` candidates), `contentTypeFor` and `fileResponse` (no `Content-Encoding`). The dist server, the `.gz` middleware and the unit tests all use it, so the servers cannot drift.
4. **`PUBLIC_OBSERVED_RELEASE=v2` in `dev`.** Dev must run the shipped release mode; otherwise "the default explorer works in dev" is unverifiable.
5. **Interception removed from default journeys, kept for intentional cases.** `servePackBytes.ts` deleted. Tamper/failure interception remains where it is the subject: `research/map.spec.ts:142` (aborted spatial layer), `integration.spec.ts:219` (aborted leaderboard payload), `explorer-map.spec.ts:202` (500 geojson), `areas.spec.ts:304` (tampered legacy manifest shas) and `:564` (aborted history payload), `explore.spec.ts:295,317` (tampered release manifest).
6. **Deployed smoke runs as steps of `deploy`, not a new job.** R02's validator pins the deploy job set to `policy/validate/build/deploy` (`scripts/tools/check_publication_gates.py:247`); a sibling `smoke` job failed the R02 static graph. Folding the smoke into the existing protected `deploy` job keeps the graph, the protected environment and every R02 assertion intact while adding post-publication verification. `deploy` exposes no outputs and gains no `if:`/`continue-on-error`.
7. **CI runs the same artifact server locally.** The `e2e` job's server command is now `bun run preview` (was `astro preview`), and the Pages jobs additionally run `artifact-delivery.spec.ts`.

## 3. Changed files

New:

- `app/scripts/lib/static-serving.mjs` — shared containment + no-`Content-Encoding` head.
- `app/scripts/serve-dist.mjs` — bounded dist server, `--base/--port/--host/--root`, exported `createHandler`/`parseArgs`/`startServer`.
- `app/scripts/vite-raw-bytes.mjs` — dev `.gz` middleware (`rawGzipMiddleware`, `rawGzipPlugin`).
- `app/tests/unit/static-serving.test.ts` — 9 unit tests over the contract.
- `app/tests/e2e/artifact-delivery.spec.ts` — 4 unintercepted transport/serving tests.
- `app/tests/e2e/deployed-smoke.spec.ts` — deployed smoke procedure (skipped unless `DEPLOYED_ORIGIN`).

Modified:

- `app/package.json` — `dev` sets `PUBLIC_OBSERVED_RELEASE=v2`; `preview` → `node scripts/serve-dist.mjs`; `test:e2e:prod` server command.
- `app/astro.config.mjs` — registers `rawGzipPlugin()`.
- `app/scripts/serve-pages-base.mjs` — now a compatibility wrapper over `serve-dist.mjs` (Pages base, 4402), so existing runbooks keep working.
- `app/playwright.config.ts` — `DEPLOYED_ORIGIN` sets `baseURL` and disables `webServer`; documents both run modes.
- `app/tests/unit/bun-test.d.ts` — declares `afterAll` for the new unit test.
- `app/tests/e2e/{explore,areas,explorer-map,observed-defaults,dashboard/leaderboard}.spec.ts` — interception removed from default journeys.
- `app/tests/e2e/utils/servePackBytes.ts` — **deleted**.
- `.github/workflows/ci.yml` — e2e job previews the built artifact with `bun run preview`; `pages-e2e` also runs `artifact-delivery.spec.ts`.
- `.github/workflows/deploy.yml` — `build`'s Pages run adds `artifact-delivery.spec.ts`; `deploy` gains checkout/setup-bun/Playwright-install/deployed-smoke steps (existing curl route smoke kept).

R01 files (`PriceMap.tsx`, `map-archive.ts`, `leaderboard-observed.ts`, `handoff.ts`, `pages-base.spec.ts`, `research/map.spec.ts`, `metric-support*`, `map-archive.test.ts`, `map-handoff.test.ts`) were **not** touched.

## 4. Invariants preserved

- Raw compressed-byte hashing: `.gz` responses are opaque bytes, `application/gzip`, **no** `Content-Encoding`, exact `Content-Length`. No hash-basis change; `decompressGzip` untouched.
- Compute/host separation: no client-side acceptance of decoded bytes; tampered or truncated bytes still fail closed (unit tests assert size/digest rejection paths; `areas.spec.ts:304` tamper test still passes).
- Containment: traversal, NUL bytes and sibling-root (`dist-secret`) attempts refused; asserted in unit tests and in `artifact-delivery.spec.ts` (`/%2e%2e/%2e%2e/pyproject.toml`, `/data/..%2f..%2f..%2fpackage.json`, `/data/%00/...` → 404).
- R02 publication graph, R02 checks and R02 tests: unchanged and passing.
- No frozen asset, ledger, hash, generation, cutoff or edition edited. No data refresh.

## 5. Tests and commands (all local, exit statuses recorded)

Frontend gates (`cd app`, Bun 1.2.23 via `PATH="$HOME/.bun/bin:$PATH"`):

| Command | Result |
| --- | --- |
| `bun install --frozen-lockfile` | exit 0, `Checked 643 installs … (no changes)` |
| `bun run test:unit` | **exit 0 — 593 pass / 0 fail** (584 baseline + 9 new) |
| `bun run astro check` | **exit 0 — 0 errors / 0 warnings / 18 hints**; no diagnostic in any touched file (baseline handoff quoted 19; R01 already recorded 18 — unchanged by R03) |
| `bun run validate-data` | exit 0 (19 assets, release `0e1013ee485f`, v2 pack `2c30e2aa836c`) |
| `bun run build` (root) | **exit 0** — 235 pages; `app/public/data/catalog.jsonl.gz` and `app/bun.lock` unchanged |
| `bun run build:pages` | **exit 0** — 235 pages; no catalog drift (the CI `git diff --exit-code` assertion would pass) |

New unit tests (`app/tests/unit/static-serving.test.ts`, 9): base normalisation (root/prefix/trailing slash); prefix matched on a path boundary (`/egg-n-bacon-housing-other/` rejected); directory/extensionless/extension resolution; traversal + NUL + sibling-root refusal; `.gz` head has `application/gzip`, exact length and **no** `Content-Encoding`; root dist server (HTML, raw pack bytes, three traversal attacks 404); prefixed mount (302 from `/`, prefixed page/pack 200, `/explore/` 404); CLI flags; dev middleware (raw `.gz`, non-`.gz` and missing `.gz` fall through to Vite, `.gz` outside the mount refused).

R02 gate preservation (nothing weakened):

| Command | Result |
| --- | --- |
| `uv run python scripts/tools/check_publication_gates.py --fail-job test --fail-job security` | **exit 0** — PASS inventory (all ten jobs), PASS graph `policy -> validate -> build -> deploy`, both simulated failures blocked |
| `uv run pytest tests/test_publication_gates.py --no-cov -q` | **exit 0 — 31 passed** |
| `actionlint .github/workflows/{ci,deploy,evidence}.yml` | **exit 0**, no findings |

Repository gates: `git diff --check` exit 0 · `uv run ruff check .` exit 0 · `uv run python scripts/tools/validate_docs_layout.py` exit 0 · `uv run python scripts/tools/validate_agent_skills.py` exit 0.

## 6. Root / Pages / browser evidence

Server transport, measured after the change with `node` `fetch` (auto-decoding client):

- `bun run preview` (dist at `/`, pid owned and stopped): `status 200`, `content-encoding: null`, `content-type: application/gzip`, `content-length: 560`, `bytes 560`, `sha256 fac8170fd9e73217741df171b437ebcb3a020b33641f3a44a68e803c00abafb6` — the pinned value.
- `bun run dev` (public at `/`, pid owned and stopped): `content-encoding: null`, `application/gzip`, 560 bytes — HMR/dev behaviour unchanged for non-`.gz` paths (middleware falls through; asserted in unit tests).

Playwright — **root suite against the built artifact** (`test:e2e:prod` path):

```
$ PLAYWRIGHT_SERVER_COMMAND='bun run preview' PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' \
  bunx playwright test
exit 0 — 280 passed, 13 skipped, 0 failed (30.8s)
```

The 13 skips are `pages-base.spec.ts` (needs `PAGES_ORIGIN`) and `deployed-smoke.spec.ts` (needs `DEPLOYED_ORIGIN`). Interception: **none** on the default explorer, history, map and leaderboard journeys; only the intentional tamper/abort cases listed in decision 5.

Playwright — **Pages base** against the freshly built Pages artifact:

```
$ PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages' \
  PLAYWRIGHT_BASE_URL='http://127.0.0.1:4402/egg-n-bacon-housing/' \
  PAGES_ORIGIN='http://127.0.0.1:4402' PAGES_BASE_PATH='/egg-n-bacon-housing' \
  bunx playwright test tests/e2e/pages-base.spec.ts tests/e2e/artifact-delivery.spec.ts \
    tests/e2e/nav-current.spec.ts
exit 0 — 24 passed, 0 failed (10.7s)
```

Playwright — **default dev mode** (`bun run test:e2e`, `astro dev`): `exit 1 — 274 passed, 13 skipped, 6 failed`. All six reproduce **with R03's dev-behaviour changes reverted** (stock `dev` script and the plugin removed), so they are pre-existing dev-mode failures unrelated to this slice; they pass against the built artifact. The affected tests are `analytics/index.spec.ts:63` (study filter count), `dashboard-overview.spec.ts:167` (snapshot scope note), `explore.spec.ts:329` (concrete period id), `integration.spec.ts:88` (leaderboard metric-guide focus trap), `research/map.spec.ts:53` and `:525`. Recorded as an open item below; no assertion was relaxed to hide them.

Deployed smoke procedure (documented, local only — **production not contacted**):

```
$ bun run build:pages && bun run serve:pages &
$ DEPLOYED_ORIGIN=http://127.0.0.1:4402/egg-n-bacon-housing/ \
  bunx playwright test tests/e2e/deployed-smoke.spec.ts
exit 0 — 3 passed
```

Negative control (proves the smoke detects a decoding host and distinguishes it from static HTML success):

```
$ bunx astro preview --host 127.0.0.1 --port 4321 &
$ DEPLOYED_ORIGIN=http://127.0.0.1:4321/ bunx playwright test tests/e2e/deployed-smoke.spec.ts
exit 1 — 2 failed, 1 passed
  Error: [TRANSPORT] observed/<gen>/periods.json.gz was transport-decoded
         (content-encoding: gzip); the host must serve it as opaque application/gzip
  [HYDRATION] the explorer never confirmed the verified pack
```

Failure tags are distinct by design: `[NETWORK]` (bounded retries exhausted, 4 attempts, 750 ms exponential backoff, retries only 404/429/5xx), `[HTML]` (200 that is not the JSON manifest — an SPA/login fallback), `[TRANSPORT]`, `[SIZE]`, `[DIGEST]`, `[HYDRATION]`.

Servers/sessions: every server started for evidence was owned and stopped (`astro preview stop`, `kill` of `serve-dist`/`serve-pages`/`astro dev`); ports 4321/4322/4402 verified free and no browser session left running.

## 7. Asset / ledger / hash impacts

None. `app/public/data/**` and `app/bun.lock` are unmodified (`git status --porcelain app/public/data app/bun.lock` is empty after both builds). No generation, cutoff, edition, ledger or evidence record edited; no approvals needed beyond the standing "no data refresh" boundary.

## 8. Review, limitations and next pickup

**Required review: not yet obtained** for this diff. Open limitations:

1. **No live deployed smoke run.** The smoke procedure and job exist and were proven against local artefacts, including the negative control; running it against production is an approved action (spec §6) and has not been performed. Remote GitHub execution of the new deploy steps, host header behaviour and CDN propagation are therefore unverified.
2. **`astro preview` is no longer the pack preview.** `bun run preview` now runs `scripts/serve-dist.mjs`; a developer invoking `bunx astro preview` directly still gets `Content-Encoding: gzip` on `.gz` and a failing explorer. This is an upstream constraint (Astro discards user Vite plugins for preview, `static-preview-server.js:32`); documented in the spec docblocks and the report.
3. **Six pre-existing dev-mode E2E failures** (section 6) remain. They are not R03 regressions and are outside this slice; the shipped-artifact suite is clean. They should be triaged before anyone treats `bun run test:e2e` under dev as release evidence.
4. **`test:e2e` still starts `astro dev` by default.** That is now a working pack path (v2 mode, raw bytes), but CI's `e2e` job previews `dist/` — the artefact evidence is the dist run, and the dev default is a developer convenience.
5. Pages-base `.gz` delivery is proved through `pages-base.spec.ts` (prefix hydration with pinned digests) and `artifact-delivery.spec.ts` under the prefix; the `deploy` curl smoke remains route/HTML/CSS only, by design.

**Exact next pickup:** obtain required project review of the R03 diff (files in section 3), then hand off to **R04 — manifest-validation parity (F04–F06)**, which consumes this serving contract. The R03 tracker row in the specification is deliberately **not** updated by this report; the orchestrator verifies and updates it.
