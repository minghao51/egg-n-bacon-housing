# Publication evidence (R10d)

This directory holds the **candidate-bearing publication freshness evidence**
that `deploy.yml`'s `Verify publication freshness evidence` step (in the `build`
job, before the Pages artifact upload) requires. It is an operator artifact, not
a pipeline output: no medallion layer, no registry entry, no writer.

The gate **fails closed**: if `candidate.json` is absent, bound to a different
commit, or names a candidate generation that is not in the artifact being
uploaded, publication stops.

## Producing a bundle

Run on a real data install (never in a checkout without `data/`) for the exact
commit you intend to publish:

```bash
uv run python scripts/tools/publication_evidence.py package \
  --sha "$(git rev-parse HEAD)" \
  --candidate-generation <generation-id> \
  [--candidate-kind legacy|v2] \
  --out publication-evidence/candidate.json
```

Exit codes: `0` pass, `1` blocked, `2` usage error. The bundle records the bound
SHA, the candidate identity (kind, generation, cutoff, method), every source's
recorded age/state, the policy version and the verdict — ages and states only,
never raw rows, addresses or credentials.

## Verifying by hand

```bash
uv run --no-project --python 3.12 python scripts/tools/publication_evidence.py verify \
  --bundle publication-evidence/candidate.json \
  --sha "$(git rev-parse HEAD)" \
  --artifact app/public/data
```

The verifier re-derives the policy verdict from the bundle's own rows, so a
tampered `verdict: pass` over stale or unknown sources is rejected, and it
requires the candidate generation to match the release manifest inside the
artifact.

## Why nothing is committed here

A bundle cannot contain the SHA of the commit that carries it. Evidence is
therefore produced outside the published commit and supplied to the publication
run through an approved channel (data-bearing runner, run artifact, or release
asset). See
[the R10d wiring report](../plans/2026-12-04-r10d-publication-wiring-report.md)
for the options and the owner decision that remains.
