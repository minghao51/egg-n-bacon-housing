"""Tests for the approved R10d publication policy and the enforcement preflight.

The report-only default must keep returning ``not-evaluated``; enforcement is
reached only through ``scripts/tools/publication_preflight.py`` for an explicitly
designated candidate. Every test is hermetic (tmp data roots, fixed clock, no
network, no refresh).
"""

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from egg_n_bacon_housing.config import LayerDirs
from egg_n_bacon_housing.utils.bronze import MANIFEST_FILENAME
from egg_n_bacon_housing.utils.layer_writer import resolve_layer_paths
from egg_n_bacon_housing.utils.publication_health import (
    APPROVED_OPTIONAL_SOURCES,
    APPROVED_OVERRIDES,
    APPROVED_POLICY_APPROVED_AT,
    APPROVED_POLICY_OWNER,
    APPROVED_POLICY_VERSION,
    APPROVED_SOURCE_LIMITS,
    APPROVED_STATIC_SOURCES,
    MODE_ENFORCING,
    MODE_REPORT_ONLY,
    STATE_MEASURED,
    STATE_UNKNOWN,
    UNAPPROVED_DECISIONS,
    VERDICT_BLOCK,
    VERDICT_NOT_EVALUATED,
    VERDICT_PASS,
    VERDICT_PASS_WITH_OVERRIDES,
    CandidateRelease,
    PublicationPolicy,
    SourceHealth,
    UnknownOverrideError,
    approved_publication_policy,
    approved_source_limit_table,
    evaluate_publication,
    gather_source_signals,
    read_release_identities,
    select_candidate,
    unapproved_policy,
)

pytestmark = pytest.mark.unit

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "tools" / "publication_preflight.py"
FIXED_NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
CANDIDATE_GEN = "candidate-generation-2026-10"


@pytest.fixture(scope="module")
def preflight_module() -> Any:
    """Load publication_preflight.py as a module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("publication_preflight", SCRIPT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _iso(days_from_now: float) -> str:
    return (FIXED_NOW + timedelta(days=days_from_now)).isoformat()


def _write_manifest(bronze_dir: Path, entries: dict[str, dict[str, Any]]) -> None:
    bronze_dir.mkdir(parents=True, exist_ok=True)
    (bronze_dir / MANIFEST_FILENAME).write_text(json.dumps(entries), encoding="utf-8")


def _fresh_required_entries() -> dict[str, dict[str, Any]]:
    """Manifest entries satisfying every approved required-source limit."""
    entries = {
        limit.source: {"fetched_at": _iso(-5), "source": "datagov_api", "rows": 10}
        for limit in APPROVED_SOURCE_LIMITS
    }
    entries.update(
        {
            "BusStops.parquet": {"fetched_at": _iso(-900), "source": "r2_external", "rows": 3},
            "cpi.parquet": {"fetched_at": _iso(-40), "source": "datagov_api", "rows": 700},
        }
    )
    return entries


def _write_releases(app_data: Path, *, legacy: str, v2: str, cutoff: str = "2026-10") -> None:
    app_data.mkdir(parents=True, exist_ok=True)
    (app_data / "dashboard-release.json").write_text(
        json.dumps(
            {
                "generation": legacy,
                "generatedAt": "2026-11-03T14:27:33Z",
                "observationRange": {"startMonth": "1990-01", "endMonth": cutoff},
                "trailingMonth": {"lastCompleteMonth": cutoff, "resolvedFrom": "declared"},
                "assets": [{"path": "dashboard_overview.json.gz"}],
            }
        ),
        encoding="utf-8",
    )
    (app_data / "dashboard-release-v2.json").write_text(
        json.dumps(
            {
                "generation": v2,
                "generatedAt": None,
                "cutoffMonth": cutoff,
                "cutoffSource": "declared",
                "methodVersion": "observed-aggregates-2",
                "assets": [{"path": "observed/gen/periods.json.gz"}],
            }
        ),
        encoding="utf-8",
    )


def _tree(tmp_path: Path, entries: dict[str, dict[str, Any]] | None = None) -> dict[str, Path]:
    data_root = tmp_path / "data"
    bronze_dir = resolve_layer_paths(LayerDirs(), data_root / "pipeline")["bronze"]
    _write_manifest(bronze_dir, _fresh_required_entries() if entries is None else entries)
    app_data = tmp_path / "app" / "public" / "data"
    _write_releases(app_data, legacy="legacy-gen", v2=CANDIDATE_GEN)
    return {"data_root": data_root, "app_data": app_data, "bronze": bronze_dir}


def _preflight(preflight_module: Any, tree: dict[str, Path], **kwargs: Any) -> dict[str, Any]:
    return preflight_module.build_preflight(
        data_root=tree["data_root"],
        app_data_dir=tree["app_data"],
        generation=kwargs.pop("generation", CANDIDATE_GEN),
        now=kwargs.pop("now", FIXED_NOW),
        **kwargs,
    )


class TestApprovedPolicyConfiguration:
    """The shipped approved policy records all six decisions with provenance."""

    def test_policy_is_approved_with_owner_and_date(self):
        policy = approved_publication_policy()

        assert policy.approved is True
        assert policy.approved_by == APPROVED_POLICY_OWNER
        assert policy.approved_at == APPROVED_POLICY_APPROVED_AT
        assert APPROVED_POLICY_VERSION == "2026-12-04-stage-1"

    def test_all_six_decisions_are_stated(self):
        policy = approved_publication_policy()

        assert policy.required_sources  # (1) requiredness
        assert policy.freshness_limit_days  # (2) limits
        assert policy.unknown_age_blocks is True  # (3) unknown age blocks
        assert policy.static_exceptions_acknowledged is True  # (4) static exceptions
        assert policy.static_sources
        assert policy.override_authority  # (5) override authority
        assert policy.candidate_designation  # (6) candidate designation
        assert policy.approved_by and policy.approved_at

    def test_freshness_limits_carry_a_documented_cadence_and_rationale(self):
        for limit in APPROVED_SOURCE_LIMITS:
            assert limit.limit_days > 0
            # Every limit must name the documented cycle it derives from.
            assert any(
                cycle in limit.cadence.lower() for cycle in ("monthly", "quarterly", "rolling")
            ), limit.source
            assert limit.rationale.strip(), limit.source

        table = approved_source_limit_table()
        assert {row["source"] for row in table} == set(
            approved_publication_policy().required_sources
        )
        limits = {row["source"]: row["limit_days"] for row in table}
        assert limits == {
            "raw_hdb_resale": 45,
            "raw_condo_transactions": 45,
            "raw_hdb_rental": 45,
            "raw_rental_index": 135,
        }

    def test_static_and_optional_sources_are_disjoint_from_required(self):
        policy = approved_publication_policy()

        required = set(policy.required_sources)
        assert required & set(APPROVED_STATIC_SOURCES) == set()
        assert required & set(APPROVED_OPTIONAL_SOURCES) == set()
        assert set(APPROVED_STATIC_SOURCES) & set(APPROVED_OPTIONAL_SOURCES) == set()

    def test_no_override_beyond_authority_is_shipped(self):
        policy = approved_publication_policy()

        assert policy.overrides == APPROVED_OVERRIDES == {}
        assert policy.override_authority == APPROVED_POLICY_OWNER

    def test_approved_policy_requires_owner_and_date(self):
        with pytest.raises(ValueError, match="approved_by"):
            PublicationPolicy(
                approved=True,
                required_sources=("raw_hdb_resale",),
                freshness_limit_days={"raw_hdb_resale": 45},
                unknown_age_blocks=True,
                static_exceptions_acknowledged=True,
                override_authority="owner",
                candidate_designation="gen",
                approved_at="2026-12-04",
            )

    def test_limits_must_belong_to_required_sources(self):
        with pytest.raises(ValueError, match="dangling"):
            PublicationPolicy(
                approved=True,
                required_sources=("raw_hdb_resale",),
                freshness_limit_days={"raw_hdb_resale": 45, "raw_condo_transactions": 45},
                unknown_age_blocks=True,
                static_exceptions_acknowledged=True,
                override_authority="owner",
                candidate_designation="gen",
                approved_by="owner",
                approved_at="2026-12-04",
            )


class TestEnforcementVerdicts:
    def _evaluate(self, sources, candidate=None, overrides=(), problem=None):
        return evaluate_publication(
            approved_publication_policy(),
            sources=sources,
            candidate=(
                candidate
                if candidate is not None or problem
                else CandidateRelease(kind="v2", generation="g", cutoff_month="2026-10")
            ),
            candidate_problem=problem,
            overrides_used=overrides,
        )

    def _all_fresh(self) -> list[SourceHealth]:
        return [
            SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=5.0)
            for limit in APPROVED_SOURCE_LIMITS
        ]

    def test_fresh_candidate_passes(self):
        verdict = self._evaluate(
            [
                SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=5.0)
                for limit in APPROVED_SOURCE_LIMITS
            ]
        )

        assert verdict.verdict == VERDICT_PASS
        assert verdict.mode == MODE_ENFORCING
        assert verdict.candidate == "g"

    def test_stale_required_source_blocks(self):
        sources = [
            SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=limit.limit_days + 10)
            for limit in APPROVED_SOURCE_LIMITS
        ]

        verdict = self._evaluate(sources)

        assert verdict.verdict == VERDICT_BLOCK
        assert len([b for b in verdict.blockers if "exceeds" in b]) == 4

    def test_unknown_age_blocks(self):
        sources = [
            SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=5.0)
            for limit in APPROVED_SOURCE_LIMITS
        ]
        sources[0] = SourceHealth(
            name=sources[0].name, state=STATE_UNKNOWN, age_days=None, problem="future-fetched-at"
        )

        verdict = self._evaluate(sources)

        assert verdict.verdict == VERDICT_BLOCK
        assert any("age unknown" in b for b in verdict.blockers)

    def test_missing_required_source_blocks(self):
        verdict = self._evaluate([])

        assert verdict.verdict == VERDICT_BLOCK
        assert len([b for b in verdict.blockers if "no recorded fetch metadata" in b]) == 4

    def test_static_source_is_exempt_even_when_stale_or_absent(self):
        sources = [
            SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=5.0)
            for limit in APPROVED_SOURCE_LIMITS
        ]
        sources.append(SourceHealth(name="BusStops.parquet", state=STATE_MEASURED, age_days=5000.0))

        verdict = self._evaluate(sources)

        assert verdict.verdict == VERDICT_PASS

    def test_optional_sources_are_not_gated(self):
        sources = [
            SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=5.0)
            for limit in APPROVED_SOURCE_LIMITS
        ]
        sources.append(SourceHealth(name="cpi.parquet", state=STATE_UNKNOWN, age_days=None))

        verdict = self._evaluate(sources)

        assert verdict.verdict == VERDICT_PASS

    def test_undeclared_source_is_reported_not_silently_healthy(self):
        sources = [
            SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=5.0)
            for limit in APPROVED_SOURCE_LIMITS
        ]
        sources.append(SourceHealth(name="raw_new_source", state=STATE_MEASURED, age_days=900.0))

        verdict = self._evaluate(sources)

        assert verdict.verdict == VERDICT_PASS
        assert verdict.undeclared_sources == ("raw_new_source",)
        assert any("undeclared" in o for o in verdict.observations)

    def test_named_override_waives_freshness_blockers_with_attribution(self):
        policy = approved_publication_policy()
        with_override = PublicationPolicy(
            **{
                **policy.__dict__,
                "overrides": {"accept-stale-2026-12": "test-owner 2026-12-04 — incident waiver"},
            }
        )
        sources = [
            SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=limit.limit_days + 10)
            for limit in APPROVED_SOURCE_LIMITS
        ]

        verdict = evaluate_publication(
            with_override,
            sources=sources,
            candidate=CandidateRelease(kind="v2", generation="g", cutoff_month="2026-10"),
            overrides_used=("accept-stale-2026-12",),
        )

        assert verdict.verdict == VERDICT_PASS_WITH_OVERRIDES
        assert verdict.used_overrides == ("accept-stale-2026-12",)
        assert verdict.override_attribution == (
            "accept-stale-2026-12: test-owner 2026-12-04 — incident waiver",
        )
        assert len(verdict.waived) == 4
        assert verdict.blockers == ()

    def test_undeclared_override_is_rejected(self):
        with pytest.raises(UnknownOverrideError, match="not declared"):
            self._evaluate(self._all_fresh(), overrides=("made-up-override",))

    def test_override_cannot_waive_a_missing_candidate(self):
        verdict = evaluate_publication(
            approved_publication_policy(),
            sources=[
                SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=5.0)
                for limit in APPROVED_SOURCE_LIMITS
            ],
            candidate=None,
            overrides_used=(),
        )

        assert verdict.verdict == VERDICT_BLOCK
        assert any("candidate" in b for b in verdict.blockers)

    def test_report_only_default_still_not_evaluated(self):
        verdict = evaluate_publication(
            unapproved_policy(),
            sources=[
                SourceHealth(name=limit.source, state=STATE_MEASURED, age_days=5.0)
                for limit in APPROVED_SOURCE_LIMITS
            ],
            candidate=CandidateRelease(kind="v2", generation="g", cutoff_month="2026-10"),
        )

        assert verdict.mode == MODE_REPORT_ONLY
        assert verdict.verdict == VERDICT_NOT_EVALUATED
        assert set(verdict.missing_prerequisites) == set(UNAPPROVED_DECISIONS)


class TestCandidateDesignation:
    _RELEASES = (
        CandidateRelease(kind="legacy", generation="old-gen", cutoff_month="2026-09"),
        CandidateRelease(kind="v2", generation="new-gen", cutoff_month="2026-10"),
    )

    def test_designation_matches_exactly_one_release(self):
        selection = select_candidate(self._RELEASES, generation="new-gen")

        assert selection.problem is None
        assert selection.candidate is not None
        assert selection.candidate.kind == "v2"
        assert selection.available_generations == ("new-gen", "old-gen")

    def test_blank_designation_is_rejected(self):
        selection = select_candidate(self._RELEASES, generation="  ")

        assert selection.candidate is None
        assert "no candidate generation designated" in str(selection.problem)

    def test_unknown_generation_blocks(self):
        selection = select_candidate(self._RELEASES, generation="missing-gen")

        assert selection.candidate is None
        assert "is not recorded" in str(selection.problem)

    def test_ambiguous_generation_requires_a_kind(self):
        releases = (
            CandidateRelease(kind="legacy", generation="same-gen", cutoff_month="2026-09"),
            CandidateRelease(kind="v2", generation="same-gen", cutoff_month="2026-10"),
        )

        ambiguous = select_candidate(releases, generation="same-gen")
        narrowed = select_candidate(releases, generation="same-gen", kind="v2")

        assert ambiguous.candidate is None
        assert "ambiguous" in str(ambiguous.problem)
        assert narrowed.candidate is not None
        assert narrowed.candidate.kind == "v2"

    def test_historical_release_is_never_evaluated_as_current(self, tmp_path, preflight_module):
        """Designating one generation must not pull in the other recorded release."""
        tree = _tree(tmp_path)

        record = _preflight(preflight_module, tree, generation="legacy-gen")

        assert record["candidate"]["kind"] == "legacy"
        assert record["candidate"]["generation"] == "legacy-gen"
        assert record["candidate"]["cutoff_month"] == "2026-10"
        assert CANDIDATE_GEN in record["candidate"]["available_generations"]


class TestPreflightCommand:
    def test_passing_candidate_exits_zero(self, tmp_path, preflight_module, capsys):
        tree = _tree(tmp_path)

        exit_code = preflight_module.main(
            [
                "--candidate-generation",
                CANDIDATE_GEN,
                "--data",
                str(tree["data_root"]),
                "--app-data",
                str(tree["app_data"]),
                "--now",
                _iso(0),
            ]
        )

        assert exit_code == 0
        out = capsys.readouterr().out
        assert "Verdict: PASS" in out
        assert "2026-12-04-stage-1" in out

    def test_stale_source_blocks_with_exit_one(self, tmp_path, preflight_module, capsys):
        entries = _fresh_required_entries()
        entries["raw_hdb_resale"]["fetched_at"] = _iso(-90)
        tree = _tree(tmp_path, entries)

        exit_code = preflight_module.main(
            [
                "--candidate-generation",
                CANDIDATE_GEN,
                "--data",
                str(tree["data_root"]),
                "--app-data",
                str(tree["app_data"]),
                "--now",
                _iso(0),
            ]
        )

        assert exit_code == 1
        assert "raw_hdb_resale" in capsys.readouterr().out

    def test_unknown_age_blocks(self, tmp_path, preflight_module):
        entries = _fresh_required_entries()
        entries["raw_hdb_resale"]["fetched_at"] = _iso(30)  # implausibly future
        tree = _tree(tmp_path, entries)

        record = _preflight(preflight_module, tree)

        assert record["exit_code"] == 1
        assert any("age unknown" in b for b in record["verdict"]["blockers"])
        assert "raw_hdb_resale" in record["sources"]["unknown_age"]

    def test_missing_required_source_blocks(self, tmp_path, preflight_module):
        tree = _tree(tmp_path, {"cpi.parquet": {"fetched_at": _iso(-1), "source": "x", "rows": 1}})

        record = _preflight(preflight_module, tree)

        assert record["exit_code"] == 1
        assert len([b for b in record["verdict"]["blockers"] if "no recorded fetch" in b]) == 4

    def test_missing_designation_is_a_usage_error(self, preflight_module, capsys):
        exit_code = preflight_module.main(["--json"])

        assert exit_code == 2
        assert "--candidate-generation is required" in capsys.readouterr().err

    def test_unrecorded_generation_blocks(self, tmp_path, preflight_module):
        tree = _tree(tmp_path)

        record = _preflight(preflight_module, tree, generation="does-not-exist")

        assert record["exit_code"] == 1
        assert record["candidate"]["found"] is False
        assert "is not recorded" in record["verdict"]["blockers"][0]

    def test_undeclared_override_is_a_usage_error(self, tmp_path, preflight_module, capsys):
        tree = _tree(tmp_path)

        exit_code = preflight_module.main(
            [
                "--candidate-generation",
                CANDIDATE_GEN,
                "--override",
                "not-declared",
                "--data",
                str(tree["data_root"]),
                "--app-data",
                str(tree["app_data"]),
            ]
        )

        assert exit_code == 2
        assert "not declared" in capsys.readouterr().err

    def test_declared_override_is_honoured(self, tmp_path, preflight_module, monkeypatch):
        entries = _fresh_required_entries()
        entries["raw_hdb_resale"]["fetched_at"] = _iso(-90)
        tree = _tree(tmp_path, entries)
        policy = approved_publication_policy()
        with_override = PublicationPolicy(
            **{
                **policy.__dict__,
                "overrides": {"waiver-1": "test-owner 2026-12-04 — fixture waiver"},
            }
        )
        monkeypatch.setattr(preflight_module, "approved_publication_policy", lambda: with_override)

        record = _preflight(preflight_module, tree, overrides=("waiver-1",))

        assert record["exit_code"] == 0
        assert record["verdict"]["verdict"] == VERDICT_PASS_WITH_OVERRIDES
        assert record["verdict"]["override_attribution"] == [
            "waiver-1: test-owner 2026-12-04 — fixture waiver"
        ]
        assert record["verdict"]["waived"]

    def test_preflight_is_deterministic_under_a_fixed_clock(self, tmp_path, preflight_module):
        tree = _tree(tmp_path)

        first = _preflight(preflight_module, tree)
        second = _preflight(preflight_module, tree)

        assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
        assert first["clock"] == "injected"

    def test_output_carries_no_raw_rows_or_credentials(self, tmp_path, preflight_module):
        tree = _tree(tmp_path)

        payload = json.dumps(_preflight(preflight_module, tree))

        for forbidden in ('"address"', '"street_name"', "api_key", "token", "secret"):
            assert forbidden not in payload.lower()

    def test_preflight_never_writes_to_the_tree(self, tmp_path, preflight_module):
        tree = _tree(tmp_path)
        before = {
            (str(p.relative_to(tmp_path)), p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*")
            if p.is_file()
        }

        _preflight(preflight_module, tree)

        after = {
            (str(p.relative_to(tmp_path)), p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*")
            if p.is_file()
        }
        assert after == before


class TestSourceGathering:
    def test_future_timestamp_is_unknown_not_fresh(self, tmp_path):
        bronze = tmp_path / "01_bronze"
        _write_manifest(
            bronze,
            {"raw_hdb_resale": {"fetched_at": _iso(30), "source": "datagov_api", "rows": 1}},
        )

        signals = gather_source_signals(bronze, now=FIXED_NOW)

        assert signals[0].name == "raw_hdb_resale"
        assert signals[0].state == STATE_UNKNOWN
        assert signals[0].problem == "future-fetched-at"

    def test_missing_manifest_yields_no_signals(self, tmp_path):
        assert gather_source_signals(tmp_path / "absent", now=FIXED_NOW) == ()

    def test_release_identities_are_read_without_payloads(self, tmp_path):
        app_data = tmp_path / "app"
        _write_releases(app_data, legacy="L", v2="V")

        identities = read_release_identities(app_data)

        assert [(i.kind, i.generation) for i in identities] == [("legacy", "L"), ("v2", "V")]
        assert read_release_identities(None) == ()


class TestOptionalFeedVisibility:
    """Optional feeds are recorded and displayed, but never gated (review fix)."""

    def test_json_lists_every_optional_feed_with_state_and_age(self, tmp_path, preflight_module):
        tree = _tree(tmp_path)  # only cpi.parquet is recorded from the optional list

        record = _preflight(preflight_module, tree)
        optional = {row["name"]: row for row in record["sources"]["optional"]}

        assert set(optional) == set(APPROVED_OPTIONAL_SOURCES)
        assert optional["cpi.parquet"]["state"] == STATE_MEASURED
        assert optional["cpi.parquet"]["age_days"] == pytest.approx(40.0, abs=0.1)
        assert optional["cpi.parquet"]["gated"] is False
        missing = optional["gdp.parquet"]
        assert missing["state"] == "missing"
        assert missing["age_days"] is None
        assert missing["gated"] is False

    def test_optional_unknown_and_missing_never_block(self, tmp_path, preflight_module):
        entries = _fresh_required_entries()
        entries["cpi.parquet"] = {"fetched_at": _iso(30), "source": "datagov_api", "rows": 1}
        tree = _tree(tmp_path, entries)

        record = _preflight(preflight_module, tree)
        optional = {row["name"]: row for row in record["sources"]["optional"]}

        assert optional["cpi.parquet"]["state"] == STATE_UNKNOWN
        assert optional["cpi.parquet"]["problem"] == "future-fetched-at"
        assert record["verdict"]["verdict"] == VERDICT_PASS
        assert record["exit_code"] == 0
        assert record["verdict"]["blockers"] == []

    def test_static_and_undeclared_sources_are_reported_too(self, tmp_path, preflight_module):
        entries = _fresh_required_entries()
        entries["raw_new_feed"] = {"fetched_at": _iso(-1), "source": "x", "rows": 1}
        tree = _tree(tmp_path, entries)

        record = _preflight(preflight_module, tree)

        static = {row["name"]: row for row in record["sources"]["static"]}
        assert static["BusStops.parquet"]["gated"] is False
        assert static["raw_income_by_planning_area"]["state"] == "missing"
        assert [row["name"] for row in record["sources"]["undeclared"]] == ["raw_new_feed"]
        assert record["verdict"]["undeclared_sources"] == ["raw_new_feed"]

    def test_human_output_shows_optional_feed_ages(self, tmp_path, preflight_module, capsys):
        tree = _tree(tmp_path)

        exit_code = preflight_module.main(
            [
                "--candidate-generation",
                CANDIDATE_GEN,
                "--data",
                str(tree["data_root"]),
                "--app-data",
                str(tree["app_data"]),
                "--now",
                _iso(0),
            ]
        )
        out = capsys.readouterr().out

        assert exit_code == 0
        assert "optional feeds (recorded, never gated)" in out
        assert "cpi.parquet: 40.0d old (measured)" in out
        assert "gdp.parquet: missing (not recorded in this install)" in out
