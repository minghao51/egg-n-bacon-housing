"""Tests for the publication health/policy view (R10c/R10d).

The policy decisions are **not approved** (specification §6), so these tests pin
two properties: the shipped default can never claim a release is eligible, and
an explicitly constructed approved policy does block on stale/unknown evidence
without changing the default behavior.
"""

import json

import pytest

from egg_n_bacon_housing.utils.publication_health import (
    APPROVED_SOURCE_LIMITS,
    MODE_REPORT_ONLY,
    STATE_FRESH,
    STATE_STALE,
    STATE_UNKNOWN,
    UNAPPROVED_DECISIONS,
    VERDICT_BLOCK,
    VERDICT_NOT_EVALUATED,
    VERDICT_PASS,
    VERDICT_PASS_WITH_OVERRIDES,
    CandidateRelease,
    PublicationPolicy,
    SourceHealth,
    UnapprovedPolicyError,
    evaluate_publication,
    unapproved_policy,
)

pytestmark = pytest.mark.unit


def _source(
    name: str, state: str, age_days: float | None, problem: str | None = None
) -> SourceHealth:
    return SourceHealth(
        name=name,
        state=state,
        age_days=age_days,
        problem=problem,
        threshold_days=35,
        threshold_kind="observability",
    )


class TestShippedPolicy:
    """The default policy ships no thresholds and enforces nothing."""

    def test_default_policy_is_unapproved_and_empty(self):
        policy = unapproved_policy()

        assert policy.approved is False
        assert policy.required_sources == ()
        assert policy.freshness_limit_days == {}
        assert policy.unknown_age_blocks is None
        assert policy.overrides == {}
        # Report-only default keeps working with every decision unset.
        assert policy.static_exceptions_acknowledged is False
        assert policy.override_authority is None
        assert policy.candidate_designation is None

    def test_report_only_never_claims_eligibility(self):
        verdict = evaluate_publication(
            unapproved_policy(),
            sources=[_source("raw_hdb_resale", STATE_FRESH, 2.0)],
            candidate=CandidateRelease(kind="v2", generation="abc", cutoff_month="2026-10"),
        )

        assert verdict.mode == MODE_REPORT_ONLY
        assert verdict.approved is False
        assert verdict.verdict == VERDICT_NOT_EVALUATED
        assert verdict.verdict not in (VERDICT_PASS, VERDICT_BLOCK)
        assert verdict.blockers == ()

        # Even with every approved required source fresh and a valid candidate,
        # the unapproved default still evaluates nothing.
        with_all_required = evaluate_publication(
            unapproved_policy(),
            sources=[_source(limit.source, STATE_FRESH, 1.0) for limit in APPROVED_SOURCE_LIMITS],
            candidate=CandidateRelease(kind="v2", generation="abc", cutoff_month="2026-10"),
        )
        assert with_all_required.mode == MODE_REPORT_ONLY
        assert with_all_required.verdict == VERDICT_NOT_EVALUATED
        assert set(with_all_required.missing_prerequisites) == set(UNAPPROVED_DECISIONS)

    def test_open_decisions_are_listed_as_missing_prerequisites(self):
        verdict = evaluate_publication(unapproved_policy(), sources=[], candidate=None)

        assert set(verdict.missing_prerequisites) == set(UNAPPROVED_DECISIONS)
        assert len(UNAPPROVED_DECISIONS) == 6

    def test_unmeasured_signals_stay_visible_as_observations(self):
        verdict = evaluate_publication(
            unapproved_policy(),
            sources=[
                _source("raw_hdb_resale", STATE_UNKNOWN, None, "future-fetched-at"),
                _source("raw_condo_transactions", STATE_STALE, 40.0),
            ],
            candidate=None,
        )

        assert verdict.observations == (
            "source raw_hdb_resale: age unknown (future-fetched-at)",
            "source raw_condo_transactions: 40.0 day(s) old",
            "publication candidate: no release metadata found",
        )
        # Neither signal is dropped from the structured report either: requiredness
        # is undeclared for both, so neither can be read as "fresh enough".
        assert verdict.undeclared_sources == ("raw_condo_transactions", "raw_hdb_resale")


class TestApprovedPolicyValidation:
    """An approved policy must state every decision — no value by omission."""

    def test_approved_policy_without_decisions_is_rejected(self):
        with pytest.raises(UnapprovedPolicyError, match="required_sources"):
            PublicationPolicy(approved=True)

    def test_approved_policy_requires_unknown_age_decision(self):
        with pytest.raises(UnapprovedPolicyError, match="unknown_age_blocks"):
            PublicationPolicy(
                approved=True,
                required_sources=("raw_hdb_resale",),
                freshness_limit_days={"raw_hdb_resale": 35},
                static_exceptions_acknowledged=True,
                override_authority="data-owner",
                candidate_designation="v2-generation",
                approved_by="test-owner",
                approved_at="2026-12-04",
            )

    def test_approved_policy_requires_static_exception_decision(self):
        """§6 keeps static/manual exceptions open: an approved policy must confirm them."""
        with pytest.raises(UnapprovedPolicyError, match="static_exceptions_acknowledged"):
            PublicationPolicy(
                approved=True,
                required_sources=("raw_hdb_resale",),
                freshness_limit_days={"raw_hdb_resale": 35},
                unknown_age_blocks=True,
                override_authority="data-owner",
                candidate_designation="v2-generation",
            )

    def test_approved_policy_requires_override_authority(self):
        for authority in (None, "", "   "):
            with pytest.raises(UnapprovedPolicyError, match="override_authority"):
                PublicationPolicy(
                    approved=True,
                    required_sources=("raw_hdb_resale",),
                    freshness_limit_days={"raw_hdb_resale": 35},
                    unknown_age_blocks=True,
                    static_exceptions_acknowledged=True,
                    override_authority=authority,
                    candidate_designation="v2-generation",
                    approved_by="test-owner",
                    approved_at="2026-12-04",
                )

    def test_approved_policy_requires_candidate_designation(self):
        for designation in (None, "", "  "):
            with pytest.raises(UnapprovedPolicyError, match="candidate_designation"):
                PublicationPolicy(
                    approved=True,
                    required_sources=("raw_hdb_resale",),
                    freshness_limit_days={"raw_hdb_resale": 35},
                    unknown_age_blocks=True,
                    static_exceptions_acknowledged=True,
                    override_authority="data-owner",
                    candidate_designation=designation,
                    approved_by="test-owner",
                    approved_at="2026-12-04",
                )

    def test_every_required_source_needs_a_limit(self):
        with pytest.raises(UnapprovedPolicyError, match="freshness limit"):
            PublicationPolicy(
                approved=True,
                required_sources=("raw_hdb_resale", "raw_condo_transactions"),
                freshness_limit_days={"raw_hdb_resale": 35},
                unknown_age_blocks=True,
                static_exceptions_acknowledged=True,
                override_authority="data-owner",
                candidate_designation="v2-generation",
                approved_by="test-owner",
                approved_at="2026-12-04",
            )

    def test_complete_approved_policy_is_accepted(self):
        policy = PublicationPolicy(
            approved=True,
            required_sources=("raw_hdb_resale",),
            freshness_limit_days={"raw_hdb_resale": 35},
            unknown_age_blocks=True,
            static_sources=("raw_income_by_planning_area",),
            static_exceptions_acknowledged=True,
            override_authority="data-owner",
            candidate_designation="v2-generation",
            approved_by="test-owner",
            approved_at="2026-12-04",
            overrides={"refresh-skip": "test-owner 2026-12-04 — fixture override"},
        )

        # Acceptance is only meaningful if the policy actually enforces: a fresh
        # required source passes and the declared override name is usable.
        verdict = evaluate_publication(
            policy,
            sources=[_source("raw_hdb_resale", STATE_FRESH, 1.0)],
            candidate=CandidateRelease(kind="v2", generation="abc", cutoff_month="2026-10"),
            overrides_used=("refresh-skip",),
        )

        assert verdict.verdict == VERDICT_PASS_WITH_OVERRIDES
        assert verdict.used_overrides == ("refresh-skip",)
        assert verdict.override_attribution == (
            "refresh-skip: test-owner 2026-12-04 — fixture override",
        )


class TestApprovedEvaluation:
    """Enforcement behavior is exercised only through explicitly built policies."""

    @staticmethod
    def _policy() -> PublicationPolicy:
        return PublicationPolicy(
            approved=True,
            required_sources=("raw_hdb_resale",),
            freshness_limit_days={"raw_hdb_resale": 35},
            unknown_age_blocks=True,
            static_exceptions_acknowledged=True,
            override_authority="data-owner",
            candidate_designation="v2-generation",
            approved_by="test-owner",
            approved_at="2026-12-04",
        )

    def test_stale_required_source_blocks(self):
        verdict = evaluate_publication(
            self._policy(),
            sources=[_source("raw_hdb_resale", STATE_STALE, 40.0)],
            candidate=CandidateRelease(kind="v2", generation="abc", cutoff_month="2026-10"),
        )

        assert verdict.verdict == VERDICT_BLOCK
        assert any("40.0 day(s) old exceeds 35 day(s)" in b for b in verdict.blockers)

    def test_unknown_required_source_blocks_when_the_policy_says_so(self):
        verdict = evaluate_publication(
            self._policy(),
            sources=[_source("raw_hdb_resale", STATE_UNKNOWN, None, "future-fetched-at")],
            candidate=CandidateRelease(kind="v2", generation="abc", cutoff_month="2026-10"),
        )

        assert verdict.verdict == VERDICT_BLOCK
        assert any("age unknown" in b for b in verdict.blockers)

    def test_missing_required_source_blocks(self):
        verdict = evaluate_publication(
            self._policy(),
            sources=[],
            candidate=CandidateRelease(kind="v2", generation="abc", cutoff_month="2026-10"),
        )

        assert verdict.verdict == VERDICT_BLOCK
        assert any("no recorded fetch metadata" in b for b in verdict.blockers)

    def test_static_source_is_not_freshness_checked(self):
        policy = PublicationPolicy(
            approved=True,
            required_sources=("raw_hdb_resale",),
            freshness_limit_days={"raw_hdb_resale": 35},
            unknown_age_blocks=True,
            static_sources=("raw_income_by_planning_area",),
            static_exceptions_acknowledged=True,
            override_authority="data-owner",
            candidate_designation="v2-generation",
            approved_by="test-owner",
            approved_at="2026-12-04",
        )
        verdict = evaluate_publication(
            policy,
            sources=[
                _source("raw_hdb_resale", STATE_FRESH, 1.0),
                _source("raw_income_by_planning_area", STATE_STALE, 4000.0),
            ],
            candidate=CandidateRelease(kind="v2", generation="abc", cutoff_month="2026-10"),
        )

        assert verdict.verdict == VERDICT_PASS

    def test_missing_candidate_identity_blocks(self):
        verdict = evaluate_publication(
            self._policy(),
            sources=[_source("raw_hdb_resale", STATE_FRESH, 1.0)],
            candidate=CandidateRelease(kind="v2"),
        )

        assert verdict.verdict == VERDICT_BLOCK
        assert any("no output generation" in b for b in verdict.blockers)
        assert any("no observation cutoff" in b for b in verdict.blockers)


class TestVerdictSerialisation:
    def test_as_dict_is_json_safe(self):
        verdict = evaluate_publication(
            unapproved_policy(),
            sources=[_source("raw_hdb_resale", STATE_UNKNOWN, None, "future-fetched-at")],
            candidate=None,
        )

        payload = verdict.as_dict()

        # Every collection field must reach a downstream json.dump as a list, not
        # as the tuple the verdict carries.
        for key in (
            "reasons",
            "blockers",
            "observations",
            "missing_prerequisites",
            "undeclared_sources",
            "waived",
            "used_overrides",
            "override_attribution",
        ):
            assert isinstance(payload[key], list), key
        assert payload["observations"] == list(verdict.observations)
        assert payload["missing_prerequisites"] == list(UNAPPROVED_DECISIONS)
        assert json.loads(json.dumps(payload)) == payload
        assert payload["mode"] == MODE_REPORT_ONLY
        assert payload["verdict"] == VERDICT_NOT_EVALUATED
