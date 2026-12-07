"""Publication health signals and the publication policy view.

R10c supplies the *measurements*: source fetch age, observation cutoff, output
generation, row counts/deltas, quarantine counts, missingness and join
coverage. R10d supplies the *policy*: which sources are required, how old they
may be, and what an unknown age means for publication.

Two modes coexist:

* **Report-only (the shipped default).** ``PublicationPolicy()`` is unapproved:
  :func:`evaluate_publication` returns ``not-evaluated`` and never claims
  eligibility. ``scripts/tools/quality_report.py`` uses this and never treats a
  recorded release as the current candidate.
* **Enforcement for a designated candidate.** :func:`approved_publication_policy`
  returns the single owner-approved policy (provenance recorded in
  ``APPROVED_POLICY_*`` and per-source rationales in ``APPROVED_SOURCE_LIMITS``),
  and ``scripts/tools/publication_preflight.py`` blocks a stale, unknown or
  missing required source for the **explicitly designated** generation only.
  Historical frozen releases are not evaluated.

Nothing here reads a source, deletes a cache or refreshes anything; it is pure
arithmetic over already-recorded metadata.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Report modes. ``report-only`` never enforces; ``enforcing`` is reachable only
# through the explicit preflight command for an EXACTLY designated candidate.
MODE_REPORT_ONLY = "report-only"
MODE_ENFORCING = "enforcing"

VERDICT_NOT_EVALUATED = "not-evaluated"
VERDICT_BLOCK = "block"
VERDICT_PASS = "pass"
VERDICT_PASS_WITH_OVERRIDES = "pass-with-overrides"

# Source-age states, shared with ``utils.bronze.bronze_staleness``. ``measured``
# means the age is usable; the policy compares it against its own limit rather
# than the observability threshold.
STATE_FRESH = "fresh"
STATE_STALE = "stale"
STATE_UNKNOWN = "unknown"
STATE_MEASURED = "measured"

# Who approved the policy and when. Recorded factually from the instruction that
# approved R10d; no identity or role is invented beyond that attribution.
APPROVED_POLICY_OWNER = "owner-approved 2026-12-04 instruction"
APPROVED_POLICY_APPROVED_AT = "2026-12-04"
APPROVED_POLICY_VERSION = "2026-12-04-stage-1"

# The decisions the specification leaves open. Every one is required before a
# publication policy may enforce anything; until then a report states them as
# missing prerequisites instead of inventing an SLA.
UNAPPROVED_DECISIONS: tuple[str, ...] = (
    "Approved source requiredness (which inputs must be present to publish)",
    "Approved per-source freshness limits (no invented SLA)",
    "Approved unknown-age behavior (whether unknown blocks, warns or is ignored)",
    "Approved static/manual source exceptions",
    "Approved override authority (who may publish past a failing check, and how)",
    "Approved designation of the current publication candidate",
)


class UnapprovedPolicyError(ValueError):
    """Raised when an ``approved`` policy is missing a required decision."""


class UnknownOverrideError(ValueError):
    """Raised when an override name is not declared by the approved policy."""


@dataclass(frozen=True)
class SourceLimit:
    """One approved freshness limit with its documented cadence and rationale."""

    source: str
    cadence: str
    limit_days: int
    rationale: str


# ---------------------------------------------------------------------------
# Approved publication policy (R10d, owner-approved 2026-12-04 instruction)
# ---------------------------------------------------------------------------
#
# Freshness limits are derived from the *documented* update cadence in
# `docs/data-sources.md` ("Refresh Cadence") with an explicit, recorded grace
# factor of ~50% of one cadence period — NOT from `utils.bronze.STALE_WARN_DAYS`,
# which stays an internal observability heuristic with a different purpose.
# Every limit below is therefore a deliberate policy number whose rationale is
# in this table (monthly = 30 d period -> 45 d; quarterly = 90 d -> 135 d).
#
# Sources without a defensible publication limit are never silently "healthy":
# slow-changing R2-seeded snapshots are declared STATIC (freshness not gated),
# and supplementary/derived feeds are declared OPTIONAL (explicitly not
# publication-gating at this stage). Anything else is reported as undeclared.
APPROVED_SOURCE_LIMITS: tuple[SourceLimit, ...] = (
    SourceLimit(
        source="raw_hdb_resale",
        cadence="monthly (data.gov.sg HDB resale API, docs/data-sources.md)",
        limit_days=45,
        rationale=(
            "Published HDB prices must not be more than one monthly release cycle "
            "(30 d) plus ~50% grace (15 d) old; a frozen window would silently "
            "publish a stale price level."
        ),
    ),
    SourceLimit(
        source="raw_condo_transactions",
        cadence="on refresh / rolling 5-year URA window, monthly at minimum",
        limit_days=45,
        rationale=(
            "The published series is monthly grain and the URA window rolls, so one "
            "monthly cycle plus 15 d grace is the largest defensible staleness for a "
            "published private-transaction level."
        ),
    ),
    SourceLimit(
        source="raw_hdb_rental",
        cadence="monthly (data.gov.sg HDB rental medians)",
        limit_days=45,
        rationale=(
            "Rental medians and yield inputs must follow the same monthly cycle plus "
            "15 d grace as resale; a stale rental source distorts published yields."
        ),
    ),
    SourceLimit(
        source="raw_rental_index",
        cadence="quarterly (URA rental index via data.gov.sg)",
        limit_days=135,
        rationale=(
            "A quarterly series is at most one quarter (90 d) old by construction, so "
            "the limit is one quarter plus ~50% grace (45 d); anything older means a "
            "quarter was never ingested."
        ),
    ),
)

# Slow-changing R2-seeded references and static snapshots: declared exempt so
# their age is never read as a publication signal. Keys are bronze manifest keys.
APPROVED_STATIC_SOURCES: tuple[str, ...] = (
    "BusStops.parquet",
    "CHASClinics.parquet",
    "ChildCareServices.parquet",
    "CommunityClubs.parquet",
    "HawkerCentresGEOJSON.parquet",
    "NParksParksandNatureReserves.parquet",
    "PreSchoolsLocation.parquet",
    "SportSGFacilities.parquet",
    "SupermarketsGEOJSON.parquet",
    "raw_income_by_planning_area",
)

# Supplementary/derived feeds explicitly NOT publication-gating in stage 1.
# They are declared so "not required" is a recorded decision rather than an
# omission; they still appear in the report with their measured age.
APPROVED_OPTIONAL_SOURCES: tuple[str, ...] = (
    "bank_rates.parquet",
    "cpi.parquet",
    "gdp.parquet",
    "hdb_rpi.parquet",
    "unemployment.parquet",
    "ura_ppi.parquet",
    "wage_growth.parquet",
    "raw_dwelling_units_by_town",
    "raw_green_mark_buildings",
    "raw_green_mark_buildings_geocoded",
    "raw_hdb_property_info",
    "raw_hdb_resident_population",
    "raw_median_annual_value",
    "raw_mp25_malls",
    "raw_mrt_stations",
    "raw_school_directory",
)

# No exception is granted at approval time. An override must be added here with
# an owner-attributed description before the preflight will honour it.
APPROVED_OVERRIDES: dict[str, str] = {}

APPROVED_POLICY_NOTES: tuple[str, ...] = (
    "Stage 1 gates the rolling transaction/rental sources whose staleness "
    "silently freezes published prices and yields (F11/F12).",
    "Unknown age always blocks: an unmeasured source is never accepted as fresh.",
    "Static/manual references and supplementary feeds are declared, not gated.",
    "Historical frozen releases are never re-evaluated; only the explicitly "
    "designated candidate is checked.",
)


def approved_source_limit_table() -> list[dict[str, object]]:
    """The approved limits as JSON-safe rows (source, cadence, limit, rationale)."""
    return [
        {
            "source": limit.source,
            "cadence": limit.cadence,
            "limit_days": limit.limit_days,
            "rationale": limit.rationale,
        }
        for limit in APPROVED_SOURCE_LIMITS
    ]


def approved_publication_policy() -> PublicationPolicy:
    """The single owner-approved stage-1 policy (enforcement only via preflight)."""
    return PublicationPolicy(
        approved=True,
        required_sources=tuple(limit.source for limit in APPROVED_SOURCE_LIMITS),
        freshness_limit_days={limit.source: limit.limit_days for limit in APPROVED_SOURCE_LIMITS},
        unknown_age_blocks=True,
        static_sources=APPROVED_STATIC_SOURCES,
        optional_sources=APPROVED_OPTIONAL_SOURCES,
        static_exceptions_acknowledged=True,
        override_authority=APPROVED_POLICY_OWNER,
        overrides=dict(APPROVED_OVERRIDES),
        candidate_designation=(
            "explicit --candidate-generation naming one recorded release generation"
        ),
        approved_by=APPROVED_POLICY_OWNER,
        approved_at=APPROVED_POLICY_APPROVED_AT,
    )


@dataclass(frozen=True)
class PublicationPolicy:
    """Publication requirements. The default is unapproved and enforces nothing.

    An ``approved`` policy must state *every* open decision from the
    specification explicitly — there are no defaults for required sources,
    freshness limits, unknown-age behavior, the static/manual exception list,
    override authority, override names, the designated candidate, or who
    approved it when. A threshold therefore cannot enter the codebase, or a
    decision be skipped, by omission.

    Attributes:
        approved: Whether these requirements have owner approval. Default False.
        required_sources: Bronze manifest keys that must be present and fresh.
        freshness_limit_days: Per-source maximum age in days (required sources only).
        unknown_age_blocks: Whether an unknown age blocks publication. ``None``
            is "undecided" and is rejected for approved policies.
        static_sources: Sources exempt because they are static/manual snapshots.
        optional_sources: Sources explicitly declared NOT publication-gating for
            this policy stage (so their absence/staleness is a recorded
            observation, never a silent pass). A source in none of the three
            lists is reported as ``undeclared_sources`` by the evaluator.
        static_exceptions_acknowledged: Owner's confirmation that the
            static/manual exception list above (including an empty list) was
            reviewed. ``False`` is "undecided" and is rejected when approved.
        override_authority: Named authority permitted to publish past a failing
            check. ``None`` is "undecided" and is rejected when approved.
        overrides: Named exceptions, each mapped to its owner-attributed
            description (who/why). A name not declared here is rejected.
        candidate_designation: How the current publication candidate is
            designated (e.g. "explicit --candidate-generation"). ``None`` is
            "undecided" and is rejected when approved.
        approved_by: Who approved the policy (factual attribution).
        approved_at: Approval date (ISO ``YYYY-MM-DD``).
    """

    approved: bool = False
    required_sources: tuple[str, ...] = ()
    freshness_limit_days: Mapping[str, int] = field(default_factory=dict)
    unknown_age_blocks: bool | None = None
    static_sources: tuple[str, ...] = ()
    optional_sources: tuple[str, ...] = ()
    static_exceptions_acknowledged: bool = False
    override_authority: str | None = None
    overrides: Mapping[str, str] = field(default_factory=dict)
    candidate_designation: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None

    def __post_init__(self) -> None:
        if not self.approved:
            return
        missing: list[str] = []
        if not self.required_sources:
            missing.append("required_sources")
        if not self.freshness_limit_days:
            missing.append("freshness_limit_days")
        if self.unknown_age_blocks is None:
            missing.append("unknown_age_blocks")
        if not self.static_exceptions_acknowledged:
            missing.append("static_exceptions_acknowledged")
        if not self.override_authority or not self.override_authority.strip():
            missing.append("override_authority")
        if not self.candidate_designation or not self.candidate_designation.strip():
            missing.append("candidate_designation")
        if not self.approved_by or not self.approved_by.strip():
            missing.append("approved_by")
        if not self.approved_at or not self.approved_at.strip():
            missing.append("approved_at")
        if missing:
            raise UnapprovedPolicyError(
                "An approved publication policy must state every decision explicitly; "
                f"missing: {', '.join(missing)}"
            )
        undeclared = [
            name for name in self.required_sources if name not in self.freshness_limit_days
        ]
        if undeclared:
            raise UnapprovedPolicyError(
                "Every required source needs a freshness limit; missing: "
                + ", ".join(sorted(undeclared))
            )
        dangling = [name for name in self.freshness_limit_days if name not in self.required_sources]
        if dangling:
            raise UnapprovedPolicyError(
                "Every freshness limit must belong to a required source; dangling: "
                + ", ".join(sorted(dangling))
            )
        required = set(self.required_sources)
        static = set(self.static_sources)
        optional = set(self.optional_sources)
        for label, left, right in (
            ("required and static", required, static),
            ("required and optional", required, optional),
            ("static and optional", static, optional),
        ):
            overlap = sorted(left & right)
            if overlap:
                raise UnapprovedPolicyError(
                    f"Source requiredness must be unambiguous; listed as both {label}: "
                    + ", ".join(overlap)
                )
        for name, attribution in self.overrides.items():
            if not name.strip():
                raise UnapprovedPolicyError("Override names must be non-blank")
            if not attribution.strip():
                raise UnapprovedPolicyError(
                    f"Override {name!r} needs an owner-attributed description"
                )


@dataclass(frozen=True)
class SourceHealth:
    """One source's recorded fetch age and whether it is required.

    ``required`` is ``None`` (undeclared) unless an approved policy names it, so
    an unmeasured requirement is never reported as satisfied.
    """

    name: str
    state: str
    age_days: float | None
    source: str | None = None
    fetched_at: str | None = None
    problem: str | None = None
    threshold_days: int | None = None
    threshold_kind: str = "observability"
    required: bool | None = None


@dataclass(frozen=True)
class CandidateRelease:
    """The release metadata of an explicitly designated publication candidate."""

    kind: str
    generation: str | None = None
    cutoff_month: str | None = None
    cutoff_source: str | None = None
    generated_at: str | None = None
    method_version: str | None = None


@dataclass(frozen=True)
class PolicyVerdict:
    """Result of evaluating a candidate against a (possibly unapproved) policy.

    ``verdict`` is ``not-evaluated`` whenever no approved policy exists, which
    is the only behavior a report may display. ``observations`` lists the
    signals an approved policy would have to resolve; they are evidence, not a
    decision, so they must never be read as "would publish".
    """

    mode: str
    approved: bool
    verdict: str
    reasons: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    observations: tuple[str, ...] = ()
    missing_prerequisites: tuple[str, ...] = ()
    undeclared_sources: tuple[str, ...] = ()
    waived: tuple[str, ...] = ()
    used_overrides: tuple[str, ...] = ()
    override_attribution: tuple[str, ...] = ()
    candidate: str | None = None

    def as_dict(self) -> dict[str, object]:
        """JSON-safe view for report output."""
        return {
            "mode": self.mode,
            "approved": self.approved,
            "verdict": self.verdict,
            "candidate": self.candidate,
            "reasons": list(self.reasons),
            "blockers": list(self.blockers),
            "observations": list(self.observations),
            "missing_prerequisites": list(self.missing_prerequisites),
            "undeclared_sources": list(self.undeclared_sources),
            "waived": list(self.waived),
            "used_overrides": list(self.used_overrides),
            "override_attribution": list(self.override_attribution),
        }


def unapproved_policy() -> PublicationPolicy:
    """The shipped policy: approved nothing, enforcing nothing."""
    return PublicationPolicy()


def _describe_source(signal: SourceHealth) -> str:
    if signal.state == STATE_UNKNOWN:
        return f"source {signal.name}: age unknown ({signal.problem or 'no measurement'})"
    return f"source {signal.name}: {signal.age_days:.1f} day(s) old"


def evaluate_publication(
    policy: PublicationPolicy,
    *,
    sources: Iterable[SourceHealth],
    candidate: CandidateRelease | None,
    candidate_problem: str | None = None,
    overrides_used: Iterable[str] = (),
) -> PolicyVerdict:
    """Evaluate a candidate against ``policy``; never auto-refreshes anything.

    Report-only (the default, unapproved policy) always returns
    ``not-evaluated`` plus the decisions that are still open and the signals an
    approved policy would have to resolve; overrides are not applied there. An
    approved policy returns ``block``, ``pass`` or ``pass-with-overrides`` using
    only its explicitly stated requirements.

    Args:
        policy: The requirements to apply. Defaults to the shipped unapproved policy.
        sources: Measured source ages/requiredness.
        candidate: Release metadata for the designated candidate, or ``None``.
        candidate_problem: Why candidate designation failed (not-found/ambiguous).
        overrides_used: Names of approved overrides to apply (enforcement only).

    Returns:
        A verdict carrying reasons, blockers, waivers and missing prerequisites.
    """
    signals = tuple(sources)
    observations = tuple(_describe_source(signal) for signal in signals)
    candidate_gaps = ((candidate_problem,) if candidate_problem else ()) + _candidate_gaps(
        candidate
    )
    requested_overrides = tuple(dict.fromkeys(overrides_used))

    if not policy.approved:
        reasons = [
            "No approved freshness policy: report-only mode makes no publication "
            "eligibility claim in either direction.",
            "Historical frozen publications are not invalidated by this report; the "
            "policy applies only to an explicitly designated current candidate.",
        ]
        if requested_overrides:
            reasons.append(
                "Overrides are not applied in report-only mode; enforcement requires "
                "the explicit preflight for a designated candidate."
            )
        return PolicyVerdict(
            mode=MODE_REPORT_ONLY,
            approved=False,
            verdict=VERDICT_NOT_EVALUATED,
            reasons=tuple(reasons),
            blockers=(),
            observations=observations + candidate_gaps,
            missing_prerequisites=UNAPPROVED_DECISIONS,
            undeclared_sources=_undeclared_sources(policy, signals),
            candidate=candidate.generation if candidate is not None else None,
        )

    unknown_overrides = [name for name in requested_overrides if name not in policy.overrides]
    if unknown_overrides:
        raise UnknownOverrideError(
            "Override(s) not declared by the approved policy: " + ", ".join(unknown_overrides)
        )

    blockers: list[str] = []
    by_name = {signal.name: signal for signal in signals}
    expanded_required = tuple(dict.fromkeys((*policy.required_sources, *policy.static_sources)))
    for name in expanded_required:
        if name in policy.static_sources:
            # Static/manual references are declared exempt: their age (or absence
            # from this install) is never a publication signal.
            continue
        signal = by_name.get(name)
        if signal is None:
            blockers.append(f"required source {name}: no recorded fetch metadata")
            continue
        if signal.state == STATE_UNKNOWN:
            if policy.unknown_age_blocks:
                blockers.append(f"required source {name}: age unknown ({signal.problem})")
            continue
        limit = policy.freshness_limit_days.get(name)
        if limit is None:
            continue
        if signal.age_days is None or signal.age_days > limit:
            age = "unknown" if signal.age_days is None else f"{signal.age_days:.1f} day(s)"
            blockers.append(f"required source {name}: {age} old exceeds {limit} day(s)")
    undeclared = _undeclared_sources(policy, signals)
    if undeclared:
        observations = observations + tuple(
            f"source {name}: requiredness undeclared by the approved policy (reported, not gated)"
            for name in undeclared
        )
    # A candidate that cannot be identified is never waivable: an override must
    # not turn "we do not know what we are publishing" into a pass.
    if candidate_gaps:
        return PolicyVerdict(
            mode=MODE_ENFORCING,
            approved=True,
            verdict=VERDICT_BLOCK,
            reasons=("The designated publication candidate could not be identified.",),
            blockers=candidate_gaps + tuple(blockers),
            observations=observations,
            undeclared_sources=undeclared,
            candidate=candidate.generation if candidate is not None else None,
        )

    if requested_overrides:
        attribution = tuple(f"{name}: {policy.overrides[name]}" for name in requested_overrides)
        return PolicyVerdict(
            mode=MODE_ENFORCING,
            approved=True,
            verdict=VERDICT_PASS_WITH_OVERRIDES,
            reasons=(
                "Named, owner-attributed override(s) applied; every other approved "
                "requirement was satisfied.",
            ),
            blockers=(),
            observations=observations,
            undeclared_sources=undeclared,
            waived=tuple(blockers),
            used_overrides=requested_overrides,
            override_attribution=attribution,
            candidate=candidate.generation if candidate is not None else None,
        )

    if blockers:
        return PolicyVerdict(
            mode=MODE_ENFORCING,
            approved=True,
            verdict=VERDICT_BLOCK,
            reasons=("Approved policy found unresolved requirements.",),
            blockers=tuple(blockers),
            observations=observations,
            undeclared_sources=undeclared,
            candidate=candidate.generation if candidate is not None else None,
        )
    return PolicyVerdict(
        mode=MODE_ENFORCING,
        approved=True,
        verdict=VERDICT_PASS,
        reasons=("Every approved requirement was satisfied by recorded metadata.",),
        observations=observations,
        undeclared_sources=undeclared,
        candidate=candidate.generation if candidate is not None else None,
    )


def _undeclared_sources(
    policy: PublicationPolicy, signals: tuple[SourceHealth, ...]
) -> tuple[str, ...]:
    """Sources the approved policy neither requires, exempts nor declares optional."""
    declared = (
        set(policy.required_sources) | set(policy.static_sources) | set(policy.optional_sources)
    )
    return tuple(sorted({signal.name for signal in signals} - declared))


def _candidate_gaps(candidate: CandidateRelease | None) -> tuple[str, ...]:
    """Describe why the candidate cannot be identified (never assumed present)."""
    if candidate is None:
        return ("publication candidate: no release metadata found",)
    gaps: list[str] = []
    if not candidate.generation:
        gaps.append("publication candidate: no output generation recorded")
    if not candidate.cutoff_month:
        gaps.append("publication candidate: no observation cutoff recorded")
    return tuple(gaps)


@dataclass(frozen=True)
class CandidateSelection:
    """Result of resolving an explicitly designated publication candidate.

    ``candidate`` is only set when exactly one recorded release matches the
    designation; ``problem`` explains not-found/ambiguous/blank cases so the
    preflight can block instead of silently evaluating "whatever was recorded".
    """

    candidate: CandidateRelease | None
    problem: str | None = None
    matched: int = 0
    available_generations: tuple[str, ...] = ()


def select_candidate(
    releases: Iterable[CandidateRelease],
    *,
    generation: str | None,
    kind: str | None = None,
) -> CandidateSelection:
    """Resolve the designated candidate by generation (optionally by release kind).

    A blank designation, zero matches or more than one match are all failures:
    the preflight must never fall back to "the recorded release" or to every
    recorded release.
    """
    recorded = tuple(releases)
    available = tuple(sorted({r.generation for r in recorded if r.generation}))
    designated = (generation or "").strip()
    if not designated:
        return CandidateSelection(
            candidate=None,
            problem=(
                "no candidate generation designated — pass --candidate-generation "
                "<generation> naming exactly one recorded release"
            ),
            available_generations=available,
        )
    matches = [
        release
        for release in recorded
        if release.generation == designated and (kind is None or release.kind == kind)
    ]
    if not matches:
        suffix = f" (release kind {kind})" if kind else ""
        return CandidateSelection(
            candidate=None,
            problem=f"designated candidate generation {designated!r}{suffix} is not recorded",
            available_generations=available,
        )
    if len(matches) > 1:
        kinds = ", ".join(sorted(release.kind for release in matches))
        return CandidateSelection(
            candidate=None,
            problem=(
                f"designated candidate generation {designated!r} is ambiguous across "
                f"release kinds: {kinds} — narrow it with --candidate-kind"
            ),
            matched=len(matches),
            available_generations=available,
        )
    return CandidateSelection(candidate=matches[0], matched=1, available_generations=available)


# Release manifests written by scripts/export_app_data.py and
# scripts/v2_observed.py. Only identity/range metadata is read — never payload
# bytes, never recorded column lists.
LEGACY_RELEASE_FILE = "dashboard-release.json"
V2_RELEASE_FILE = "dashboard-release-v2.json"


def _json_object(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _asset_report(payload: dict[str, Any], app_data_dir: Path) -> dict[str, Any]:
    assets = payload.get("assets")
    if not isinstance(assets, list):
        return {"count": None, "missing": []}
    recorded = [a for a in assets if isinstance(a, dict) and isinstance(a.get("path"), str)]
    missing = [str(a["path"]) for a in recorded if not (app_data_dir / str(a["path"])).exists()]
    return {"count": len(recorded), "missing": missing}


def read_release_identities(app_data_dir: Path | None) -> tuple[CandidateRelease, ...]:
    """Identity-only view of the recorded releases (generation/cutoff/kind)."""
    if app_data_dir is None or not app_data_dir.is_dir():
        return ()
    identities: list[CandidateRelease] = []
    legacy = _json_object(app_data_dir / LEGACY_RELEASE_FILE)
    if legacy is not None:
        observation = legacy.get("observationRange")
        observation = observation if isinstance(observation, dict) else {}
        trailing = legacy.get("trailingMonth")
        trailing = trailing if isinstance(trailing, dict) else {}
        identities.append(
            CandidateRelease(
                kind="legacy",
                generation=_string_or_none(legacy.get("generation")),
                cutoff_month=_string_or_none(observation.get("endMonth"))
                or _string_or_none(trailing.get("lastCompleteMonth")),
                cutoff_source=_string_or_none(trailing.get("resolvedFrom")),
                generated_at=_string_or_none(legacy.get("generatedAt")),
                method_version=None,
            )
        )
    v2 = _json_object(app_data_dir / V2_RELEASE_FILE)
    if v2 is not None:
        identities.append(
            CandidateRelease(
                kind="v2",
                generation=_string_or_none(v2.get("generation")),
                cutoff_month=_string_or_none(v2.get("cutoffMonth")),
                cutoff_source=_string_or_none(v2.get("cutoffSource")),
                generated_at=_string_or_none(v2.get("generatedAt")),
                method_version=_string_or_none(v2.get("methodVersion")),
            )
        )
    return tuple(identities)


def release_asset_report(app_data_dir: Path | None) -> dict[str, dict[str, Any]]:
    """Recorded asset counts/missing paths per release kind (metadata only)."""
    if app_data_dir is None or not app_data_dir.is_dir():
        return {}
    report: dict[str, dict[str, Any]] = {}
    for kind, filename in (("legacy", LEGACY_RELEASE_FILE), ("v2", V2_RELEASE_FILE)):
        payload = _json_object(app_data_dir / filename)
        if payload is not None:
            report[kind] = _asset_report(payload, app_data_dir)
    return report


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def gather_source_signals(
    bronze_dir: Path, *, now: datetime | None = None
) -> tuple[SourceHealth, ...]:
    """Age every bronze manifest entry for policy evaluation.

    ``state`` is ``unknown`` whenever the recorded timestamp is unusable
    (missing/unreadable/implausibly future) and ``measured`` otherwise; the
    approved policy compares ``age_days`` against its own limit rather than the
    internal observability thresholds.
    """
    from egg_n_bacon_housing.utils.bronze import (
        MANIFEST_FILENAME,
        manifest_fetch_age,
    )

    manifest_path = bronze_dir / MANIFEST_FILENAME
    payload = _json_object(manifest_path)
    if payload is None:
        return ()
    clock = now or utc_now()
    signals: list[SourceHealth] = []
    for name in sorted(payload):
        age = manifest_fetch_age(bronze_dir, name, now=clock)
        signals.append(
            SourceHealth(
                name=name,
                state=STATE_UNKNOWN if age.age_days is None else STATE_MEASURED,
                age_days=age.age_days,
                source=age.source,
                fetched_at=(
                    age.fetched_at.isoformat(timespec="seconds")
                    if age.fetched_at is not None
                    else None
                ),
                problem=age.problem,
                threshold_days=None,
                threshold_kind="policy",
                required=None,
            )
        )
    return tuple(signals)


def utc_now() -> datetime:
    """Single clock helper so reports can inject a fixed time deterministically."""
    return datetime.now(UTC)
