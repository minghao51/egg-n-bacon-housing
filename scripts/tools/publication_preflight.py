#!/usr/bin/env python3
"""Publication preflight for an explicitly designated candidate (R10d enforcement).

This is the **only** enforcement path for the owner-approved publication policy.
The report-only default in ``utils.publication_health`` (and
``scripts/tools/quality_report.py``) still returns ``not-evaluated`` and never
claims eligibility; enforcement happens here, for one designated candidate.

What it checks (approved policy, R10d stage 1):
- the required transaction/rental sources are present and no older than their
  approved per-source freshness limit (45 d monthly, 135 d quarterly);
- an *unknown* source age blocks (an unmeasured source is never "fresh");
- a candidate that cannot be designated unambiguously blocks;
- declared static/manual references are exempt and supplementary feeds are
  explicitly optional — neither is silently treated as healthy;
- named overrides declared by the policy (with owner attribution) may waive the
  freshness blockers, and the verdict records exactly what was waived and why.

What it never does: fetch a source, refresh a cache, delete anything, re-pin
evidence, re-generate assets, or touch a historical frozen release. It reads the
recorded bronze manifest and the recorded release manifests only.

Usage:
    uv run python scripts/tools/publication_preflight.py \\
        --candidate-generation <generation-id>
    uv run python scripts/tools/publication_preflight.py \\
        --candidate-generation <generation-id> --candidate-kind v2 --json
    uv run python scripts/tools/publication_preflight.py \\
        --candidate-generation <generation-id> --override <declared-name>

Flags:
    --candidate-generation GEN  Recorded release generation to evaluate (required).
    --candidate-kind KIND       Narrow the designation to one release kind
                                (``legacy`` or ``v2``) when both record it.
    --override NAME             Apply one named override declared by the policy.
                                An undeclared name is a usage error.
    --data PATH                 Data root holding ``pipeline/`` layer dirs
                                (default from ``Settings`` resolution).
    --app-data PATH             Dir holding the release manifests
                                (default: ``app/public/data``).
    --now ISO8601               Fixed clock for deterministic output.
    --json                      Machine-readable JSON.

Exit codes: 0 pass (or pass-with-overrides), 1 block, 2 CLI usage error.

CI wiring: deliberately absent. A publication build has no local bronze
manifest or quality DB (``data/`` is R2-synced and gitignored), so every source
would evaluate as "no recorded fetch metadata" and block for the wrong reason —
see the R10 implementation report. Run this locally or in a data-bearing
environment before promoting a candidate.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

# The package is not installed in the venv (pytest injects src/ via pythonpath;
# scripts bootstrap it the same way, see scripts/tools/quality_report.py).
sys.path.insert(0, str(REPO_ROOT / "src"))

from egg_n_bacon_housing.config import Settings  # noqa: E402
from egg_n_bacon_housing.utils.publication_health import (  # noqa: E402
    APPROVED_POLICY_NOTES,
    APPROVED_POLICY_VERSION,
    VERDICT_PASS,
    VERDICT_PASS_WITH_OVERRIDES,
    UnknownOverrideError,
    approved_publication_policy,
    approved_source_limit_table,
    evaluate_publication,
    gather_source_signals,
    read_release_identities,
    release_asset_report,
    select_candidate,
)

EXIT_PASS = 0
EXIT_BLOCK = 1
EXIT_USAGE = 2


def _parse_now_argument(raw: str) -> datetime:
    """Parse ``--now``; argparse type so a bad value is a usage error."""
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO-8601 timestamp: {raw!r}") from exc
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError(
            f"timestamp needs a UTC offset (e.g. 2026-12-04T09:00:00+00:00): {raw!r}"
        )
    return parsed


def _resolve_against_repo(raw: str | None) -> Path | None:
    if raw is None:
        return None
    path = Path(raw).expanduser()
    return path if path.is_absolute() else REPO_ROOT / path


def _policy_snapshot() -> dict[str, Any]:
    """The approved policy as recorded facts (no secrets, no payload rows)."""
    policy = approved_publication_policy()
    return {
        "version": APPROVED_POLICY_VERSION,
        "approved_by": policy.approved_by,
        "approved_at": policy.approved_at,
        "required_sources": list(policy.required_sources),
        "freshness_limits": approved_source_limit_table(),
        "unknown_age_blocks": policy.unknown_age_blocks,
        "static_sources": list(policy.static_sources),
        "optional_sources": list(policy.optional_sources),
        "override_authority": policy.override_authority,
        "overrides": dict(policy.overrides),
        "notes": list(APPROVED_POLICY_NOTES),
    }


def build_preflight(
    *,
    data_root: Path,
    app_data_dir: Path | None,
    generation: str | None,
    kind: str | None = None,
    overrides: tuple[str, ...] = (),
    now: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate the designated candidate against the approved policy (read-only).

    Args:
        data_root: Data root resolving the bronze directory.
        app_data_dir: Directory holding the recorded release manifests.
        generation: Explicitly designated release generation.
        kind: Optional release kind narrowing the designation.
        overrides: Declared override names to apply.
        now: Fixed clock for deterministic ages.

    Returns:
        A JSON-safe preflight record including the verdict and exit code.

    Raises:
        UnknownOverrideError: When an override name is not declared by the policy.
        UnapprovedPolicyError: If the shipped policy fails its own validation.
    """
    settings = Settings()
    policy = approved_publication_policy()
    bronze_dir = settings.layer_paths(data_root)["bronze"]
    releases = read_release_identities(app_data_dir)
    selection = select_candidate(releases, generation=generation, kind=kind)
    sources = gather_source_signals(bronze_dir, now=now)
    verdict = evaluate_publication(
        policy,
        sources=sources,
        candidate=selection.candidate,
        candidate_problem=selection.problem,
        overrides_used=overrides,
    )
    exit_code = (
        EXIT_PASS
        if verdict.verdict
        in (
            VERDICT_PASS,
            VERDICT_PASS_WITH_OVERRIDES,
        )
        else EXIT_BLOCK
    )
    clock = now or datetime.now(UTC)
    unknown = sorted(signal.name for signal in sources if signal.age_days is None)
    source_detail = _source_detail(policy, sources)
    candidate = selection.candidate
    return {
        "generated_at": clock.isoformat(timespec="seconds"),
        "clock": "injected" if now is not None else "wall-clock",
        "mode": verdict.mode,
        "policy": _policy_snapshot(),
        "candidate": {
            "designated_generation": generation,
            "designated_kind": kind,
            "found": candidate is not None,
            "kind": candidate.kind if candidate is not None else None,
            "generation": candidate.generation if candidate is not None else None,
            "cutoff_month": candidate.cutoff_month if candidate is not None else None,
            "cutoff_source": candidate.cutoff_source if candidate is not None else None,
            "generated_at": candidate.generated_at if candidate is not None else None,
            "method_version": candidate.method_version if candidate is not None else None,
            "designation_problem": verdict.blockers[0] if selection.problem else None,
            "available_generations": list(selection.available_generations),
            "assets": release_asset_report(app_data_dir),
        },
        "sources": {
            "measured": len(sources),
            "unknown_age": unknown,
            "required": source_detail["required"],
            # Optional feeds are recorded and displayed but never gated: a stale,
            # unknown or missing optional feed cannot change the verdict.
            "optional": source_detail["optional"],
            "static": source_detail["static"],
            "undeclared": source_detail["undeclared"],
            "withheld": "ages and states only — no raw rows, addresses or credentials",
        },
        "verdict": verdict.as_dict(),
        "exit_code": exit_code,
    }


def _source_row(name: str, signals_by_name: dict[str, Any], *, gated: bool) -> dict[str, Any]:
    """One source's recorded age/state (explicit ``missing`` when unrecorded)."""
    signal = signals_by_name.get(name)
    if signal is None:
        return {
            "name": name,
            "state": "missing",
            "age_days": None,
            "problem": None,
            "gated": gated,
        }
    return {
        "name": name,
        "state": signal.state,
        "age_days": None if signal.age_days is None else round(float(signal.age_days), 1),
        "problem": signal.problem,
        "gated": gated,
    }


def _source_detail(policy: Any, signals: tuple[Any, ...]) -> dict[str, list[dict[str, Any]]]:
    """Per-source rows for required, optional, static and undeclared sources.

    Optional/static feeds are listed with their recorded age and state so an
    unmeasured feed is visible rather than implied — without being gated.
    """
    by_name = {signal.name: signal for signal in signals}
    declared = (
        set(policy.required_sources) | set(policy.static_sources) | set(policy.optional_sources)
    )
    return {
        "required": [_source_row(name, by_name, gated=True) for name in policy.required_sources],
        "optional": [_source_row(name, by_name, gated=False) for name in policy.optional_sources],
        "static": [_source_row(name, by_name, gated=False) for name in policy.static_sources],
        "undeclared": [
            _source_row(name, by_name, gated=False) for name in sorted(set(by_name) - declared)
        ],
    }


def _format_source_row(row: dict[str, Any]) -> str:
    """Render ``<source>: <age>d (<state>)`` or ``missing`` for one source."""
    if row["state"] == "missing":
        return f"{row['name']}: missing (not recorded in this install)"
    if row["age_days"] is None:
        return f"{row['name']}: unknown — {row['problem'] or 'no usable timestamp'}"
    return f"{row['name']}: {row['age_days']}d old ({row['state']})"


def _format_preflight(record: dict[str, Any]) -> str:
    policy = record["policy"]
    candidate = record["candidate"]
    verdict = record["verdict"]
    lines = [
        "═" * 72,
        f"Publication preflight — {record['generated_at']} ({record['clock']})",
        f"Policy: {policy['version']} · approved by {policy['approved_by']} "
        f"on {policy['approved_at']}",
        "═" * 72,
        f"Candidate: {candidate['designation_problem'] or candidate['generation']}",
    ]
    if candidate["found"]:
        lines.append(
            f"  kind {candidate['kind']} | cutoff {candidate['cutoff_month']} "
            f"({candidate['cutoff_source']}) | method {candidate['method_version'] or 'n/a'}"
        )
    lines.append(
        f"Sources: {record['sources']['measured']} measured | "
        f"{len(record['sources']['unknown_age'])} with unknown age"
    )
    for limit in policy["freshness_limits"]:
        lines.append(
            f"  required {limit['source']}: <= {limit['limit_days']}d ({limit['cadence']})"
        )
    for row in record["sources"]["required"]:
        lines.append(f"    {_format_source_row(row)}")
    if record["sources"]["optional"]:
        lines.append("  optional feeds (recorded, never gated):")
        for row in record["sources"]["optional"]:
            lines.append(f"    {_format_source_row(row)}")
    if record["sources"]["undeclared"]:
        lines.append("  undeclared requiredness (reported, never gated):")
        for row in record["sources"]["undeclared"]:
            lines.append(f"    {_format_source_row(row)}")
    lines.append(f"Verdict: {verdict['verdict'].upper()} ({verdict['mode']})")
    for reason in verdict["reasons"]:
        lines.append(f"  reason: {reason}")
    for blocker in verdict["blockers"]:
        lines.append(f"  BLOCK: {blocker}")
    for waived in verdict["waived"]:
        lines.append(f"  WAIVED: {waived}")
    for attribution in verdict["override_attribution"]:
        lines.append(f"  override: {attribution}")
    for name in verdict["undeclared_sources"]:
        lines.append(f"  undeclared requiredness (not gated): {name}")
    lines.append(
        "This preflight never fetches, refreshes or deletes anything; "
        "historical releases are not evaluated."
    )
    return "\n".join(lines)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0] if __doc__ else "",
        epilog="Read-only: exits 0 on pass, 1 on block, 2 on a usage error.",
    )
    parser.add_argument(
        "--candidate-generation",
        default=None,
        help="Recorded release generation to evaluate (required for enforcement)",
    )
    parser.add_argument(
        "--candidate-kind",
        choices=("legacy", "v2"),
        default=None,
        help="Narrow the designation to one release kind when both record the generation",
    )
    parser.add_argument(
        "--override",
        dest="overrides",
        action="append",
        default=[],
        help="Declared override name to apply (undeclared names are rejected)",
    )
    parser.add_argument(
        "--data",
        default=None,
        help="Data root holding pipeline/ layer dirs (default from Settings)",
    )
    parser.add_argument(
        "--app-data",
        default=None,
        help="Dir holding the release manifests (default: app/public/data)",
    )
    parser.add_argument(
        "--now",
        type=_parse_now_argument,
        default=None,
        help="Fixed ISO-8601 clock for deterministic output",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint; returns 0 (pass), 1 (block) or 2 (usage error)."""
    args = _parse_args(argv)
    if not (args.candidate_generation or "").strip():
        print(
            "error: --candidate-generation is required; this preflight never evaluates "
            "arbitrary recorded releases as the current candidate",
            file=sys.stderr,
        )
        return EXIT_USAGE

    settings = Settings()
    data_root = _resolve_against_repo(args.data) or settings.data_dir
    app_data_dir = _resolve_against_repo(args.app_data) or REPO_ROOT / "app" / "public" / "data"

    try:
        record = build_preflight(
            data_root=data_root,
            app_data_dir=app_data_dir,
            generation=args.candidate_generation,
            kind=args.candidate_kind,
            overrides=tuple(args.overrides),
            now=args.now,
        )
    except UnknownOverrideError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if args.json:
        print(json.dumps(record, indent=2))
    else:
        print(_format_preflight(record))
    return int(record["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
