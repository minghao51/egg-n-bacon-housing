"""Tests for the candidate-bearing publication evidence contract (R10d wiring).

Two halves: the stdlib tool that packages/verifies freshness evidence, and the
workflow shape that consumes it in the publication path. Hermetic: temporary
data roots and release metadata, a fixed clock, no network, no build.
"""

import importlib.util
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from egg_n_bacon_housing.config import LayerDirs
from egg_n_bacon_housing.utils.bronze import MANIFEST_FILENAME
from egg_n_bacon_housing.utils.layer_writer import resolve_layer_paths
from egg_n_bacon_housing.utils.publication_health import (
    APPROVED_SOURCE_LIMITS,
    VERDICT_PASS,
    approved_publication_policy,
)

pytestmark = pytest.mark.unit

TOOL_PATH = Path(__file__).parents[1] / "scripts" / "tools" / "publication_evidence.py"
DEPLOY_PATH = Path(__file__).parents[1] / ".github" / "workflows" / "deploy.yml"
FIXED_NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
CANDIDATE_GEN = "candidate-generation-2026-10"
COUNTED_SHA = "a" * 40


@pytest.fixture(scope="module")
def evidence_module() -> Any:
    spec = importlib.util.spec_from_file_location("publication_evidence", TOOL_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _iso(days_from_now: float) -> str:
    return (FIXED_NOW + timedelta(days=days_from_now)).isoformat()


def _fresh_entries() -> dict[str, dict[str, Any]]:
    return {
        limit.source: {"fetched_at": _iso(-5), "source": "datagov_api", "rows": 10}
        for limit in APPROVED_SOURCE_LIMITS
    }


def _tree(tmp_path: Path, entries: dict[str, dict[str, Any]] | None = None) -> dict[str, Path]:
    data_root = tmp_path / "data"
    bronze_dir = resolve_layer_paths(LayerDirs(), data_root / "pipeline")["bronze"]
    bronze_dir.mkdir(parents=True, exist_ok=True)
    (bronze_dir / MANIFEST_FILENAME).write_text(
        json.dumps(_fresh_entries() if entries is None else entries), encoding="utf-8"
    )
    app_data = tmp_path / "app" / "public" / "data"
    app_data.mkdir(parents=True, exist_ok=True)
    (app_data / "dashboard-release.json").write_text(
        json.dumps(
            {
                "generation": "legacy-gen",
                "generatedAt": "2026-11-03T14:27:33Z",
                "observationRange": {"startMonth": "1990-01", "endMonth": "2026-10"},
                "trailingMonth": {"lastCompleteMonth": "2026-10", "resolvedFrom": "declared"},
                "assets": [{"path": "dashboard_overview.json.gz"}],
            }
        ),
        encoding="utf-8",
    )
    (app_data / "dashboard-release-v2.json").write_text(
        json.dumps(
            {
                "generation": CANDIDATE_GEN,
                "generatedAt": None,
                "cutoffMonth": "2026-10",
                "cutoffSource": "declared",
                "methodVersion": "observed-aggregates-2",
                "assets": [{"path": "observed/gen/periods.json.gz"}],
            }
        ),
        encoding="utf-8",
    )
    # The recorded release assets must exist for the evidence to be publishable.
    for asset in (
        "dashboard_overview.json.gz",
        "observed/gen/periods.json.gz",
    ):
        target = app_data / asset
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fixture-asset")
    return {"data_root": data_root, "app_data": app_data, "bronze": bronze_dir}


def _package(
    evidence_module: Any,
    tree: dict[str, Path],
    sha: str = COUNTED_SHA,
    generation: str = CANDIDATE_GEN,
) -> dict[str, Any]:
    return evidence_module.package_evidence(
        sha=sha,
        generation=generation,
        data_root=tree["data_root"],
        app_data_dir=tree["app_data"],
        now=FIXED_NOW,
    )


class TestPackage:
    def test_bundle_records_binding_candidate_and_rows(self, tmp_path, evidence_module):
        bundle = _package(evidence_module, _tree(tmp_path))

        assert bundle["kind"] == "publication-candidate-evidence"
        assert bundle["schemaVersion"] == 1
        assert bundle["sourceSha"] == COUNTED_SHA
        assert bundle["candidate"]["generation"] == CANDIDATE_GEN
        assert bundle["candidate"]["kind"] == "v2"
        assert bundle["candidate"]["cutoffMonth"] == "2026-10"
        assert bundle["verdict"]["verdict"] == VERDICT_PASS
        assert {row["name"] for row in bundle["sources"]} >= set(
            approved_publication_policy().required_sources
        )
        assert bundle["policy"]["version"] == "2026-12-04-stage-1"
        assert bundle["withheld"]

    def test_bundle_carries_no_raw_rows_addresses_or_credentials(self, tmp_path, evidence_module):
        payload = json.dumps(_package(evidence_module, _tree(tmp_path))).lower()

        for forbidden in ('"address"', '"street_name"', "api_key", "token", "secret"):
            assert forbidden not in payload

    def test_package_reports_a_blocked_bundle_for_a_stale_source(self, tmp_path, evidence_module):
        entries = _fresh_entries()
        entries["raw_hdb_resale"]["fetched_at"] = _iso(-90)

        bundle = _package(evidence_module, _tree(tmp_path, entries))

        assert bundle["verdict"]["verdict"] == "block"
        assert any("raw_hdb_resale" in b for b in bundle["verdict"]["blockers"])

    def test_package_requires_a_designated_generation(self, tmp_path, evidence_module):
        """An unrecorded designation yields a bundle verify must refuse."""
        bundle = _package(evidence_module, _tree(tmp_path), generation="not-recorded")

        assert bundle["candidate"]["found"] is False
        assert bundle["candidate"]["generation"] is None
        assert bundle["candidate"]["designationProblem"]
        with pytest.raises(evidence_module.EvidenceError, match="no candidate generation"):
            evidence_module.verify_evidence(
                bundle_path=_write_bundle(tmp_path, bundle),
                sha=COUNTED_SHA,
                artifact_dir=tmp_path / "app" / "public" / "data",
            )


def _write_bundle(tmp_path: Path, bundle: dict[str, Any]) -> Path:
    path = tmp_path / "bundle.json"
    path.write_text(json.dumps(bundle), encoding="utf-8")
    return path


class TestVerify:
    def _verify(
        self,
        evidence_module,
        tmp_path,
        bundle,
        *,
        sha=COUNTED_SHA,
        verified_at=FIXED_NOW,
    ):
        return evidence_module.verify_evidence(
            bundle_path=_write_bundle(tmp_path, bundle),
            sha=sha,
            artifact_dir=tmp_path / "app" / "public" / "data",
            verified_at=verified_at,
        )

    def test_valid_bound_evidence_passes(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)

        result = self._verify(evidence_module, tmp_path, _package(evidence_module, tree))

        assert result["verified"] is True
        assert result["sourceSha"] == COUNTED_SHA
        assert result["candidate"]["generation"] == CANDIDATE_GEN
        assert result["verdict"] == VERDICT_PASS
        assert len(result["requiredSources"]) == len(APPROVED_SOURCE_LIMITS)

    def test_wrong_sha_fails(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)

        with pytest.raises(evidence_module.EvidenceError, match="different commit"):
            self._verify(evidence_module, tmp_path, _package(evidence_module, tree), sha="b" * 40)

    def test_missing_evidence_fails_closed_with_owner_action(self, tmp_path, evidence_module):
        with pytest.raises(evidence_module.EvidenceError) as excinfo:
            evidence_module.verify_evidence(
                bundle_path=tmp_path / "absent.json",
                sha=COUNTED_SHA,
                artifact_dir=tmp_path / "app" / "public" / "data",
            )

        message = str(excinfo.value)
        assert "fails closed" in message
        assert "publication_evidence.py package" in message

    def test_wrong_generation_fails(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)
        bundle = _package(evidence_module, tree)
        bundle["candidate"]["generation"] = "not-in-artifact"

        with pytest.raises(evidence_module.EvidenceError, match="not uniquely present"):
            self._verify(evidence_module, tmp_path, bundle)

    def test_kind_mismatch_fails(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)
        bundle = _package(evidence_module, tree)
        bundle["candidate"]["kind"] = "legacy"  # generation belongs to v2

        with pytest.raises(evidence_module.EvidenceError, match="not uniquely present"):
            self._verify(evidence_module, tmp_path, bundle)

    def test_cutoff_mismatch_fails(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)
        bundle = _package(evidence_module, tree)
        bundle["candidate"]["cutoffMonth"] = "2026-09"

        with pytest.raises(evidence_module.EvidenceError, match="cutoffMonth"):
            self._verify(evidence_module, tmp_path, bundle)

    def test_stale_source_recorded_in_bundle_blocks(self, tmp_path, evidence_module):
        entries = _fresh_entries()
        entries["raw_rental_index"]["fetched_at"] = _iso(-400)
        bundle = _package(evidence_module, _tree(tmp_path, entries))
        assert bundle["verdict"]["verdict"] == "block"

        with pytest.raises(evidence_module.EvidenceError, match="re-derived verdict blocks"):
            self._verify(evidence_module, tmp_path, bundle)

    def test_tampered_pass_over_stale_rows_is_rejected(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)
        bundle = _package(evidence_module, tree)
        for row in bundle["sources"]:
            if row["name"] == "raw_hdb_resale":
                row["ageDays"] = 400.0
        bundle["verdict"] = {"verdict": "pass", "blockers": [], "usedOverrides": []}

        with pytest.raises(evidence_module.EvidenceError, match="re-derived verdict blocks"):
            self._verify(evidence_module, tmp_path, bundle)

    def test_unknown_age_blocks(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)
        bundle = _package(evidence_module, tree)
        for row in bundle["sources"]:
            if row["name"] == "raw_hdb_resale":
                row["state"] = "unknown"
                row["ageDays"] = None
                row["problem"] = "future-fetched-at"
        bundle["verdict"] = {"verdict": "pass", "blockers": [], "usedOverrides": []}

        with pytest.raises(evidence_module.EvidenceError, match="age unknown"):
            self._verify(evidence_module, tmp_path, bundle)

    def test_missing_artifact_fails(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)
        bundle = _package(evidence_module, tree)

        with pytest.raises(evidence_module.EvidenceError, match="artifact directory"):
            evidence_module.verify_evidence(
                bundle_path=_write_bundle(tmp_path, bundle),
                sha=COUNTED_SHA,
                artifact_dir=tmp_path / "no-dist",
            )

    def test_unsupported_schema_fails(self, tmp_path, evidence_module):
        tree = _tree(tmp_path)
        bundle = _package(evidence_module, tree)
        bundle["schemaVersion"] = 99

        with pytest.raises(evidence_module.EvidenceError, match="unsupported kind/schema"):
            self._verify(evidence_module, tmp_path, bundle)


class TestEvidenceAgeing:
    """A bundle must not stay "pass" after its sources age past a limit."""

    def _near_limit_bundle(self, evidence_module, tmp_path):
        """Package a source just inside its 45 d limit, with a pass verdict."""
        entries = _fresh_entries()
        entries["raw_hdb_resale"]["fetched_at"] = _iso(-40)  # 40 d at package time
        bundle = _package(evidence_module, _tree(tmp_path, entries))
        assert bundle["verdict"]["verdict"] == VERDICT_PASS
        return bundle

    def test_just_inside_limit_passes_at_package_time(self, tmp_path, evidence_module):
        bundle = self._near_limit_bundle(evidence_module, tmp_path)

        result = evidence_module.verify_evidence(
            bundle_path=_write_bundle(tmp_path, bundle),
            sha=COUNTED_SHA,
            artifact_dir=tmp_path / "app" / "public" / "data",
            verified_at=FIXED_NOW,
        )

        assert result["evidenceAgeDays"] == 0.0
        row = next(r for r in result["requiredSources"] if r["name"] == "raw_hdb_resale")
        assert row["ageDays"] == pytest.approx(40.0, abs=0.1)
        assert row["limitDays"] == 45

    def test_delayed_evidence_crosses_the_limit_and_fails(self, tmp_path, evidence_module):
        blueprint = self._near_limit_bundle(evidence_module, tmp_path)

        # Ten days later the recorded 40 d source is effectively 50 d old.
        with pytest.raises(evidence_module.EvidenceError, match="exceeds 45 day"):
            evidence_module.verify_evidence(
                bundle_path=_write_bundle(tmp_path, blueprint),
                sha=COUNTED_SHA,
                artifact_dir=tmp_path / "app" / "public" / "data",
                verified_at=FIXED_NOW + timedelta(days=10),
            )

    def test_ageing_applies_the_same_elapsed_time_to_every_source(self, tmp_path, evidence_module):
        """Still inside the limit, but every required row advances by the elapsed time."""
        blueprint = self._near_limit_bundle(evidence_module, tmp_path)

        result = evidence_module.verify_evidence(
            bundle_path=_write_bundle(tmp_path, blueprint),
            sha=COUNTED_SHA,
            artifact_dir=tmp_path / "app" / "public" / "data",
            verified_at=FIXED_NOW + timedelta(days=1, hours=12),
        )

        assert result["evidenceAgeDays"] == pytest.approx(1.5, abs=0.01)
        rows = {row["name"]: row for row in result["requiredSources"]}
        assert rows["raw_hdb_resale"]["ageDays"] == pytest.approx(41.5, abs=0.01)
        # A source recorded at 5 d advances by the same 1.5 d.
        assert rows["raw_condo_transactions"]["ageDays"] == pytest.approx(6.5, abs=0.01)

    def test_clock_predating_the_bundle_is_rejected(self, tmp_path, evidence_module):
        bundle = _package(evidence_module, _tree(tmp_path))

        with pytest.raises(evidence_module.EvidenceError, match="predates"):
            evidence_module.verify_evidence(
                bundle_path=_write_bundle(tmp_path, bundle),
                sha=COUNTED_SHA,
                artifact_dir=tmp_path / "app" / "public" / "data",
                verified_at=FIXED_NOW - timedelta(days=1),
            )

    def test_bundle_without_produced_at_cannot_be_aged(self, tmp_path, evidence_module):
        bundle = _package(evidence_module, _tree(tmp_path))
        bundle.pop("producedAt")

        with pytest.raises(evidence_module.EvidenceError, match="no producedAt"):
            evidence_module.verify_evidence(
                bundle_path=_write_bundle(tmp_path, bundle),
                sha=COUNTED_SHA,
                artifact_dir=tmp_path / "app" / "public" / "data",
                verified_at=FIXED_NOW,
            )

    def test_cli_verified_at_controls_the_clock(self, tmp_path, evidence_module, capsys):
        entries = _fresh_entries()
        entries["raw_hdb_resale"]["fetched_at"] = _iso(-40)
        tree = _tree(tmp_path, entries)
        bundle_path = tmp_path / "evidence.json"
        assert (
            evidence_module.main(
                [
                    "package",
                    "--sha",
                    COUNTED_SHA,
                    "--candidate-generation",
                    CANDIDATE_GEN,
                    "--data",
                    str(tree["data_root"]),
                    "--app-data",
                    str(tree["app_data"]),
                    "--now",
                    _iso(0),
                    "--out",
                    str(bundle_path),
                ]
            )
            == 0
        )

        later = (FIXED_NOW + timedelta(days=10)).isoformat()
        exit_code = evidence_module.main(
            [
                "verify",
                "--bundle",
                str(bundle_path),
                "--sha",
                COUNTED_SHA,
                "--artifact",
                str(tree["app_data"]),
                "--verified-at",
                later,
            ]
        )

        assert exit_code == 1
        assert "exceeds 45 day" in capsys.readouterr().err


class TestCli:
    def test_package_then_verify_round_trip(self, tmp_path, evidence_module, capsys):
        tree = _tree(tmp_path)
        bundle_path = tmp_path / "evidence.json"

        assert (
            evidence_module.main(
                [
                    "package",
                    "--sha",
                    COUNTED_SHA,
                    "--candidate-generation",
                    CANDIDATE_GEN,
                    "--data",
                    str(tree["data_root"]),
                    "--app-data",
                    str(tree["app_data"]),
                    "--now",
                    _iso(0),
                    "--out",
                    str(bundle_path),
                ]
            )
            == 0
        )
        assert "Wrote" in capsys.readouterr().out

        assert (
            evidence_module.main(
                [
                    "verify",
                    "--bundle",
                    str(bundle_path),
                    "--sha",
                    COUNTED_SHA,
                    "--artifact",
                    str(tree["app_data"]),
                ]
            )
            == 0
        )
        assert "Publication evidence verified" in capsys.readouterr().out

    def test_verify_exits_one_when_evidence_is_missing(self, tmp_path, evidence_module, capsys):
        exit_code = evidence_module.main(
            [
                "verify",
                "--bundle",
                str(tmp_path / "absent.json"),
                "--sha",
                COUNTED_SHA,
                "--artifact",
                str(tmp_path),
            ]
        )

        assert exit_code == 1
        assert "fails closed" in capsys.readouterr().err


class TestWorkflowWiring:
    """The gate lives in the existing build job, before upload, and cannot be skipped."""

    @staticmethod
    def _deploy() -> str:
        return DEPLOY_PATH.read_text(encoding="utf-8")

    def test_verify_step_runs_immediately_before_the_upload(self):
        text = self._deploy()
        verify_at = text.index("Verify publication freshness evidence")
        upload_at = text.index("actions/upload-pages-artifact@v3")

        assert verify_at < upload_at

    def test_verify_step_follows_the_r08_inventory_scan(self):
        text = self._deploy()

        assert text.index("Inventory and scan the publication surface") < text.index(
            "Verify publication freshness evidence"
        )

    def test_verify_step_is_unconditional_and_binds_the_exact_sha(self):
        text = self._deploy()
        block = text[
            text.index("Verify publication freshness evidence") : text.index("Upload artifact")
        ]

        assert "publication_evidence.py verify" in block
        assert '"${GITHUB_SHA}"' in block
        assert "publication-evidence/candidate.json" in block
        # Evidence must bind to the artifact being uploaded, not the source tree.
        assert "--artifact ./app/dist/data" in block
        assert "app/public/data" not in block
        assert "continue-on-error" not in block
        assert not re.search(r"^\s+if:", block, re.MULTILINE)

    def test_no_new_job_name_and_graph_unchanged(self):
        doc = yaml.safe_load(self._deploy())

        assert list(doc["jobs"]) == ["policy", "validate", "build", "deploy"]

    def test_manual_dispatch_rejection_and_sha_assertion_survive(self):
        text = self._deploy()

        assert "refs/heads/main" in text
        assert "git rev-parse HEAD" in text
        assert "GITHUB_SHA" in text
        assert "workflow_dispatch" in text
