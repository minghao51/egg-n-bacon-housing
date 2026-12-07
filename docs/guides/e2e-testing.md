# E2E Testing Guide

**Last Updated**: 2026-12-04 (R13: artifact-server default, Pages suite, deployed smoke; follow-up sync: dev-mode triage green) | **Status**: Active

## Overview

This guide covers Playwright-based end-to-end testing for the Astro app under `app/`.

## Quick Reference

Run commands from `app/`:

| Command                   | Purpose                                                                       |
| ------------------------- | ----------------------------------------------------------------------------- |
| `bun run test:e2e`        | Full suite against `astro dev` (developer convenience, not release evidence)  |
| `bun run test:e2e:prod`   | Build, then run the full suite against the built artifact (`bun run preview`) |
| `bun run test:e2e:headed` | Run with a visible browser                                                    |
| `bun run test:e2e:ui`     | Open Playwright UI mode                                                       |
| `bun run test:e2e:debug`  | Run in debug mode                                                             |
| `bun run test:e2e:report` | Open the HTML report                                                          |

`bun run preview` is not `astro preview`: it is `scripts/serve-dist.mjs`, a bounded
static server that answers `.json.gz` with the stored bytes and **no**
`Content-Encoding`. `astro preview` inherits Vite's static middleware, which
labels every `.gz` `Content-Encoding: gzip`; the browser then inflates the file
and the pack loader's pinned sha256 can never match. That is why the shipped
preview is the artifact server and why the old interception workaround is gone.

## Installation

```bash
cd app
bun install --frozen-lockfile
bunx playwright install chromium
```

Bun must be 1.2.23 (the `engines` pin in `app/package.json`) via `~/.bun/bin`;
non-interactive shells need `PATH="$HOME/.bun/bin:$PATH"`.

## Running Tests

### Dev-server flow

```bash
cd app
bun run test:e2e
```

This starts `astro dev` (with `PUBLIC_OBSERVED_RELEASE=v2`, so dev runs the
shipped release mode) and runs the suite in headless Chromium. The dev server
serves real `.gz` bytes through the `vite-raw-bytes` plugin, so `.gz` requests
are no longer transport-decoded.

Caveat, recorded rather than hidden: at R03 the dev-mode suite had six
pre-existing failures (in `analytics/index.spec.ts`, `dashboard-overview.spec.ts`,
`explore.spec.ts`, `integration.spec.ts` and two in `research/map.spec.ts`) that
also reproduced with R03's changes reverted. They were triaged and fixed
test-only — Playwright locators scoped past the Astro dev toolbar's open shadow
root, and explicit hydration waits added where `astro dev`'s unbundled module
graph attaches islands late — so the suite now reports **329 passed / 0 failed /
16 skipped** ([dev-mode triage report](../plans/2026-12-04-dev-mode-triage-report.md)).
Green dev mode is still not release evidence: treat `bun run test:e2e` as a local
convenience and use the built artifact for any pass/fail claim.

### Preview build flow (the release-evidence path)

```bash
cd app
bun run build
PLAYWRIGHT_SERVER_COMMAND='bun run preview' \
  PLAYWRIGHT_BASE_URL='http://127.0.0.1:4321' \
  bunx playwright test
```

`bun run test:e2e:prod` does the same in one command. The historical R11 run
reported **327 passed / 16 skipped / 0 failed**; the latest recorded full root
run after the R11 follow-ups and dev-mode triage reported **329 passed / 16
skipped / 0 failed** (see the follow-up and triage reports). The 16 skips are the
`PAGES_ORIGIN`- and `DEPLOYED_ORIGIN`-gated specs.

Build and test the root artifact **before** the Pages artifact: `build:pages`
overwrites `dist` with the prefixed build, so a root suite started afterwards
404s every page.

### Pages-prefixed flow

```bash
cd app
bun run build:pages
PLAYWRIGHT_HTML_OPEN=never \
  PLAYWRIGHT_SERVER_COMMAND='bun run serve:pages' \
  PLAYWRIGHT_BASE_URL='http://127.0.0.1:4402/egg-n-bacon-housing/' \
  PAGES_ORIGIN='http://127.0.0.1:4402' \
  PAGES_BASE_PATH='/egg-n-bacon-housing' \
  bunx playwright test tests/e2e/pages-base.spec.ts tests/e2e/artifact-delivery.spec.ts tests/e2e/nav-current.spec.ts
```

These three specs skip themselves in a root run, which is why a root run reports
skips. `bun run serve:pages` serves `dist/` under the Pages base path on port
4402 (`scripts/serve-pages-base.mjs` is a compatibility wrapper over
`scripts/serve-dist.mjs`). The last recorded run (R11) reported **27 passed**.

### Deployed smoke

`tests/e2e/deployed-smoke.spec.ts` is skipped unless `DEPLOYED_ORIGIN` is set. Its
local form never contacts a host:

```bash
cd app
bun run build:pages
bun run serve:pages &
DEPLOYED_ORIGIN='http://127.0.0.1:4402/egg-n-bacon-housing/' \
  bunx playwright test tests/e2e/deployed-smoke.spec.ts
```

It proves the host delivers the pack as stored bytes (no `Content-Encoding`), at
the manifest's size and sha256, and that the explorer hydrates rows from it.
Failures are tagged `[NETWORK]`, `[HTML]`, `[TRANSPORT]`, `[SIZE]`, `[DIGEST]` and
`[HYDRATION]` so the cause is identifiable from the message alone. Running it
against production (`DEPLOYED_ORIGIN='https://minghao51.github.io/egg-n-bacon-housing/'`)
is an approval-gated action, not part of any default command.

## Test Location

```text
app/tests/e2e/
├── a11y-journeys.spec.ts        # R11 keyboard/reflow/contrast journeys
├── areas.spec.ts                # fieldnotes: history states, scope (R05, R09)
├── artifact-delivery.spec.ts    # raw pack delivery + traversal refusal (R03)
├── cross-page.spec.ts
├── deployed-smoke.spec.ts       # live-origin smoke (R03)
├── explore.spec.ts              # explorer: responsive (R06), round trip (R09)
├── explorer-map.spec.ts
├── nav-current.spec.ts
├── pages-base.spec.ts           # everything re-checked under the Pages base path
├── analytics/
├── catalog/
├── dashboard/
└── research/
```

Request interception is now kept only where a test's subject _is_ a failure or a
tampered payload (the research-map aborted layer, the leaderboard payload abort,
the 500 geojson, the tampered legacy manifest and history payload, the tampered
release manifests, and the R11 history/manifest fixtures). Default journeys
fetch real bytes; do not re-introduce a byte-serving helper, because that is what
masked the transport defect in the first place.

## Common Issues

| Issue                             | Fix                                                                                      |
| --------------------------------- | ---------------------------------------------------------------------------------------- |
| Explorer reports "did not verify" | You are on `astro preview`; use `bun run preview` (artifact server)                      |
| Every page 404s in a root run     | `dist` holds the Pages build; re-run `bun run build` first                               |
| Pages specs skipped               | `PAGES_ORIGIN` is unset; see the Pages-prefixed flow                                     |
| Server not starting               | Run `bun run dev -- --host 127.0.0.1` manually                                           |
| Browser missing                   | Run `bunx playwright install chromium`                                                   |
| Build-only failure                | Run `bun run build` before the suite                                                     |
| Catalog drift after a build       | Restore work-generated changes only (`git checkout -- app/public/data/catalog.jsonl.gz`) |

## Related Files

- [app/package.json](../../app/package.json)
- [app/playwright.config.ts](../../app/playwright.config.ts)
- [app/scripts/serve-dist.mjs](../../app/scripts/serve-dist.mjs)
- [CI workflow](../../.github/workflows/ci.yml)
