#!/usr/bin/env python3
"""Candidate-bearing publication freshness evidence: package locally, verify in CI.

R10d's approved freshness policy is enforced for exactly one designated
candidate. A publication build checkout has no `data/` (R2-synced, gitignored),
so the preflight cannot be run there directly — it would read every required
source as "no recorded fetch metadata" and block for the wrong reason. This tool
solves that with a small **evidence contract**:

* ``package`` — run on a real data install by the operator. Evaluates the
  approved policy for one explicit candidate generation and writes a JSON bundle
  recording the candidate identity, every source's recorded age/state, and the
  verdict, bound to an exact commit SHA (``--sha``). Ages and states only: no raw
  rows, addresses or credentials.
* ``verify`` — run in the publication path. Re-derives the policy verdict from
  the bundle's own rows (so a tampered PASS cannot be smuggled in), requires the
  bundle's ``sourceSha`` to equal the commit being published, and requires the
  bundle's candidate generation to match the release manifest inside the built
  artifact.

Stdlib only (both subcommands import only ``utils.publication_health``, which is
stdlib-typed), so it runs under ``uv run --no-project`` exactly like the R08
inventory gate. It never fetches, refreshes, deletes or writes into the
repository; ``package`` writes only the ``--out`` path the operator names.

Usage:
    uv run python scripts/tools/publication_evidence.py package \\
        --sha "$(git rev-parse HEAD)" --candidate-generation <generation> \\
        --out publication-evidence/<sha>.json
    uv run --no-project --python 3.12 python scripts/tools/publication_evidence.py verify \\
        --bundle publication-evidence/<sha>.json --sha "$GITHUB_SHA" --artifact app/public/data

Exit codes: 0 pass, 1 block, 2 usage error.

Channel note: an evidence bundle cannot contain the SHA of the commit that
carries it, so it is produced **outside** the published commit and supplied to
the publication run (workflow artifact / release asset / data-bearing runner).
Until that channel is designated, the deploy gate fails closed by design.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from egg_n_bacon_housing.utils.publication_health import (  # noqa: E402
    APPROVED_POLICY_VERSION,
    VERDICT_PASS,
    VERDICT_PASS_WITH_OVERRIDES,
    CandidateRelease,
    SourceHealth,
    UnknownOverrideError,
    approved_publication_policy,
    evaluate_publication,
    gather_source_signals,
    read_release_identities,
    release_asset_report,
    select_candidate,
)

BUNDLE_KIND = "publication-candidate-evidence"
BUNDLE_SCHEMA_VERSION = 1
EXIT_PASS = 0
EXIT_BLOCK = 1
EXIT_USAGE = 2
PASSING_VERDICTS = (VERDICT_PASS, VERDICT_PASS_WITH_OVERRIDES)


class EvidenceError(RuntimeError):
    """A bundle is missing, malformed, unbound or does not satisfy the policy."""


def _parse_now(raw: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:  # pragma: no cover - argparse surfaces the message
        raise argparse.ArgumentTypeError(f"not an ISO-8601 timestamp: {raw!r}") from exc
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError(
            f"timestamp needs a UTC offset (e.g. 2026-12-04T09:00:00+00:00): {raw!r}"
        )
    return parsed


def _resolve(raw: str | None, default: Path) -> Path:
    if raw is None:
        return default
    path = Path(raw).expanduser()
    return path if path.is_absolute() else REPO_ROOT / path


def _source_rows(signals: tuple[SourceHealth, ...], policy: Any) -> list[dict[str, Any]]:
    """Recorded rows for every declared/gating source (ages and states only)."""
    gating = set(policy.required_sources)
    rows: list[dict[str, Any]] = []
    for signal in sorted(signals, key=lambda s: s.name):
        rows.append(
            {
                "name": signal.name,
                "state": signal.state,
                "ageDays": None if signal.age_days is None else round(float(signal.age_days), 3),
                "problem": signal.problem,
                "required": signal.name in gating,
            }
        )
    return rows


def package_evidence(
    *,
    sha: str,
    generation: str,
    kind: str | None = None,
    data_root: Path | None = None,
    app_data_dir: Path | None = None,
    overrides: tuple[str, ...] = (),
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the evidence bundle for one designated candidate (no writes)."""
    from egg_n_bacon_housing.config import Settings

    settings = Settings()
    resolved_data_root = data_root or settings.data_dir
    resolved_app_dir = app_data_dir or REPO_ROOT / "app" / "public" / "data"
    policy = approved_publication_policy()
    clock = now or datetime.now(UTC)
    try:
        signals = gather_source_signals(
            settings.layer_paths(resolved_data_root)["bronze"], now=clock
        )
        releases = read_release_identities(resolved_app_dir)
        selection = select_candidate(releases, generation=generation, kind=kind)
        verdict = evaluate_publication(
            policy,
            sources=signals,
            candidate=selection.candidate,
            candidate_problem=selection.problem,
            overrides_used=overrides,
        )
    except UnknownOverrideError as exc:
        raise EvidenceError(str(exc)) from exc

    candidate = selection.candidate
    assets = release_asset_report(resolved_app_dir)
    assets_missing = sorted(
        f"{asset_kind}:{path}"
        for asset_kind, report in assets.items()
        for path in report.get("missing", [])
    )
    return {
        "schemaVersion": BUNDLE_SCHEMA_VERSION,
        "kind": BUNDLE_KIND,
        "sourceSha": sha.strip(),
        "producedAt": clock.isoformat(timespec="seconds"),
        "policy": {
            "version": APPROVED_POLICY_VERSION,
            "approvedBy": policy.approved_by,
            "approvedAt": policy.approved_at,
            "requiredSources": list(policy.required_sources),
            "freshnessLimitDays": dict(sorted(policy.freshness_limit_days.items())),
            "unknownAgeBlocks": policy.unknown_age_blocks,
            "overrideAuthority": policy.override_authority,
            "overrides": dict(sorted(policy.overrides.items())),
        },
        "candidate": {
            "designatedGeneration": generation,
            "designatedKind": kind,
            "found": candidate is not None,
            "kind": candidate.kind if candidate is not None else None,
            "generation": candidate.generation if candidate is not None else None,
            "cutoffMonth": candidate.cutoff_month if candidate is not None else None,
            "cutoffSource": candidate.cutoff_source if candidate is not None else None,
            "generatedAt": candidate.generated_at if candidate is not None else None,
            "methodVersion": candidate.method_version if candidate is not None else None,
            "designationProblem": selection.problem,
            "assetsMissing": assets_missing,
        },
        "sources": _source_rows(signals, policy),
        "verdict": {
            "mode": verdict.mode,
            "approved": verdict.approved,
            "verdict": verdict.verdict,
            "blockers": list(verdict.blockers),
            "waived": list(verdict.waived),
            "usedOverrides": list(verdict.used_overrides),
            "overrideAttribution": list(verdict.override_attribution),
        },
        "withheld": "ages and states only — no raw rows, addresses or credentials",
    }


def _load_bundle(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise EvidenceError(
            f"no publication evidence bundle at {path} — the publication gate fails "
            "closed. Produce one with `scripts/tools/publication_evidence.py package "
            "--sha <the exact commit being published> --candidate-generation <generation>` "
            "on a real data install and supply it to this run (see the R10d wiring report "
            "for the evidence channel)."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvidenceError(f"evidence bundle {path} is unreadable: {exc}") from exc
    if not isinstance(payload, dict):
        raise EvidenceError(f"evidence bundle {path} is not a JSON object")
    return payload


def _artifact_candidate(artifact_dir: Path) -> list[CandidateRelease]:
    """Release identities recorded *inside the built artifact* (metadata only)."""
    if not artifact_dir.is_dir():
        raise EvidenceError(f"built artifact directory {artifact_dir} is missing")
    return list(read_release_identities(artifact_dir))


def _parse_instant(raw: str, label: str) -> datetime:
    """Parse one recorded/declared ISO-8601 instant (offset required)."""
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise EvidenceError(f"{label} is not an ISO-8601 timestamp: {raw!r}") from exc
    if parsed.tzinfo is None:
        raise EvidenceError(f"{label} needs a UTC offset: {raw!r}")
    return parsed


def verify_evidence(
    *,
    bundle_path: Path,
    sha: str,
    artifact_dir: Path,
    verified_at: datetime | None = None,
) -> dict[str, Any]:
    """Verify a bundle is bound to ``sha`` and to the artifact's candidate (no writes).

    Evidence ages are **advanced from package time to verification time**: a source
    that was just inside its limit when packaged must fail if the bundle sat
    unused long enough for it to go stale. The pre-computed verdict is never
    trusted — it is always recomputed from the effective ages.
    """
    bundle = _load_bundle(bundle_path)
    if bundle.get("kind") != BUNDLE_KIND or bundle.get("schemaVersion") != BUNDLE_SCHEMA_VERSION:
        raise EvidenceError(
            "evidence bundle has an unsupported kind/schema: "
            f"{bundle.get('kind')!r}/{bundle.get('schemaVersion')!r}"
        )
    bound_sha = str(bundle.get("sourceSha") or "").strip()
    if not bound_sha:
        raise EvidenceError("evidence bundle records no sourceSha")
    if bound_sha != sha.strip():
        raise EvidenceError(
            "evidence bundle is bound to a different commit: "
            f"bundle {bound_sha} != publishing {sha.strip()}"
        )

    candidate = bundle.get("candidate") or {}
    if not isinstance(candidate, dict):
        raise EvidenceError("evidence bundle candidate section is malformed")
    generation = str(candidate.get("generation") or "").strip()
    kind = candidate.get("kind")
    if not generation:
        raise EvidenceError(
            "evidence bundle records no candidate generation; one explicit candidate must "
            "be designated"
        )
    artifact_releases = _artifact_candidate(artifact_dir)
    matching = [
        release
        for release in artifact_releases
        if release.generation == generation and (kind is None or release.kind == kind)
    ]
    if len(matching) != 1:
        available = sorted({r.generation or "<none>" for r in artifact_releases})
        raise EvidenceError(
            f"evidence candidate {generation!r} is not uniquely present in the built "
            f"artifact (matches: {len(matching)}; artifact records: {available})"
        )
    artifact_candidate = matching[0]
    for field, artifact_value in (
        ("cutoffMonth", artifact_candidate.cutoff_month),
        ("methodVersion", artifact_candidate.method_version),
    ):
        recorded = candidate.get(field)
        if artifact_value is not None and recorded != artifact_value:
            raise EvidenceError(
                f"evidence candidate {field} {recorded!r} does not match the built "
                f"artifact's {artifact_value!r}"
            )
    if candidate.get("assetsMissing"):
        raise EvidenceError(
            f"evidence records missing release assets: {candidate['assetsMissing']}"
        )

    # Re-derive the verdict from the bundle's own rows: a bundle cannot claim PASS
    # while recording a stale or unknown required source.
    rows = bundle.get("sources")
    if not isinstance(rows, list) or not rows:
        raise EvidenceError("evidence bundle records no source rows")

    produced_raw = str(bundle.get("producedAt") or "").strip()
    if not produced_raw:
        raise EvidenceError(
            "evidence bundle records no producedAt; ages cannot be advanced to verification time"
        )
    produced_at = _parse_instant(produced_raw, "bundle producedAt")
    clock = verified_at or datetime.now(UTC)
    if clock.tzinfo is None:
        raise EvidenceError("verification clock needs a UTC offset")
    if clock < produced_at:
        raise EvidenceError(
            "verification clock predates the bundle's producedAt: "
            f"{clock.isoformat()} < {produced_at.isoformat()}"
        )
    elapsed_days = (clock - produced_at).total_seconds() / 86400.0

    # Effective age now = age recorded at package time + time elapsed since.
    signals = tuple(
        SourceHealth(
            name=str(row.get("name")),
            state=str(row.get("state")),
            age_days=(None if row.get("ageDays") is None else float(row["ageDays"]) + elapsed_days),
            problem=row.get("problem"),
        )
        for row in rows
        if isinstance(row, dict)
    )
    policy = approved_publication_policy()
    recomputed = evaluate_publication(
        policy,
        sources=signals,
        candidate=CandidateRelease(
            kind=str(kind or ""),
            generation=generation,
            cutoff_month=candidate.get("cutoffMonth"),
            cutoff_source=candidate.get("cutoffSource"),
            generated_at=candidate.get("generatedAt"),
            method_version=candidate.get("methodVersion"),
        ),
        overrides_used=tuple(bundle.get("verdict", {}).get("usedOverrides", []) or ()),
    )
    if recomputed.verdict not in PASSING_VERDICTS:
        raise EvidenceError(
            "re-derived verdict blocks publication: "
            + "; ".join(recomputed.blockers or ("no blockers recorded",))
        )
    recorded_verdict = str((bundle.get("verdict") or {}).get("verdict") or "")
    if recorded_verdict not in PASSING_VERDICTS:
        raise EvidenceError(f"evidence bundle records a non-passing verdict {recorded_verdict!r}")
    return {
        "verified": True,
        "sourceSha": bound_sha,
        "verifiedAt": clock.isoformat(timespec="seconds"),
        "clock": "injected" if verified_at is not None else "wall-clock",
        "evidenceAgeDays": round(elapsed_days, 3),
        "candidate": {
            "kind": artifact_candidate.kind,
            "generation": generation,
            "cutoffMonth": candidate.get("cutoffMonth"),
            "methodVersion": candidate.get("methodVersion"),
        },
        "verdict": recomputed.verdict,
        "usedOverrides": list(recomputed.used_overrides),
        "requiredSources": [
            {
                "name": signal.name,
                "state": signal.state,
                "ageDays": None if signal.age_days is None else round(signal.age_days, 3),
                "limitDays": policy.freshness_limit_days.get(signal.name),
                "problem": signal.problem,
            }
            for signal in signals
            if signal.name in set(policy.required_sources)
        ],
        "producedAt": bundle.get("producedAt"),
        "policyVersion": (bundle.get("policy") or {}).get("version"),
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0] if __doc__ else "",
        epilog="Read-only apart from `package --out`; exit 0 pass, 1 block, 2 usage.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    package = sub.add_parser("package", help="build an evidence bundle (operator, real data)")
    package.add_argument("--sha", required=True, help="exact commit SHA the evidence binds to")
    package.add_argument("--candidate-generation", required=True)
    package.add_argument("--candidate-kind", choices=("legacy", "v2"), default=None)
    package.add_argument("--data", default=None, help="data root (default from Settings)")
    package.add_argument("--app-data", default=None, help="release metadata dir")
    package.add_argument("--override", dest="overrides", action="append", default=[])
    package.add_argument("--now", type=_parse_now, default=None)
    package.add_argument("--out", required=True, help="bundle output path")

    verify = sub.add_parser("verify", help="verify a bundle in the publication path")
    verify.add_argument("--bundle", required=True)
    verify.add_argument("--sha", required=True, help="commit being published")
    verify.add_argument("--artifact", required=True, help="built app data dir (dist)")
    verify.add_argument(
        "--verified-at",
        type=_parse_now,
        default=None,
        help=(
            "verification clock (ISO-8601 with offset); evidence ages advance from the "
            "bundle's producedAt to this instant. Defaults to the wall clock"
        ),
    )
    verify.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint; returns 0 (pass), 1 (block) or 2 (usage error)."""
    args = _parse_args(argv)
    try:
        if args.command == "package":
            if not args.sha.strip():
                raise EvidenceError("--sha must name the exact commit the evidence binds to")
            bundle = package_evidence(
                sha=args.sha,
                generation=args.candidate_generation,
                kind=args.candidate_kind,
                data_root=_resolve(args.data, REPO_ROOT / "data"),
                app_data_dir=_resolve(args.app_data, REPO_ROOT / "app" / "public" / "data"),
                overrides=tuple(args.overrides),
                now=args.now,
            )
            out = Path(args.out).expanduser()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(
                f"Wrote {out}: sha {bundle['sourceSha']} · candidate "
                f"{bundle['candidate']['generation']} · verdict {bundle['verdict']['verdict']}"
            )
            return EXIT_PASS if bundle["verdict"]["verdict"] in PASSING_VERDICTS else EXIT_BLOCK

        result = verify_evidence(
            bundle_path=_resolve(args.bundle, Path("publication-evidence/candidate.json")),
            sha=args.sha,
            artifact_dir=_resolve(args.artifact, REPO_ROOT / "app" / "dist" / "data"),
            verified_at=args.verified_at,
        )
    except EvidenceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BLOCK
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        candidate = result["candidate"]
        print(
            f"Publication evidence verified: sha {result['sourceSha']} · candidate "
            f"{candidate['generation']} ({candidate['kind']}, cutoff {candidate['cutoffMonth']}) "
            f"· verdict {result['verdict']}"
        )
        print(
            f"  evidence produced {result['producedAt']} · verified {result['verifiedAt']} "
            f"({result['clock']}, {result['evidenceAgeDays']}d of ageing applied)"
        )
        for row in result["requiredSources"]:
            age = "unknown" if row["ageDays"] is None else f"{row['ageDays']}d"
            limit = "" if row["limitDays"] is None else f" <= {row['limitDays']}d"
            print(f"  required {row['name']}: {age} ({row['state']}){limit}")
    return EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
