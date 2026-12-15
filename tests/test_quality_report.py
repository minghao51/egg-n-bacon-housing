"""Tests for scripts/tools/quality_report.py (read-only quality report CLI).

Builds a tmp quality DB through the production write path
(``record_dataframe_quality``), tmp layer dirs with quarantine parquets and a
bronze manifest via ``record_bronze_fetch``, then asserts every report section:
anomaly flags, row-count deltas (incl. collapse-to-zero), quarantine parsing,
bronze freshness, JSON mode, read-only behavior, and exit codes.
"""

import importlib.util
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from egg_n_bacon_housing.config import LayerDirs
from egg_n_bacon_housing.utils.bronze import MANIFEST_FILENAME, record_bronze_fetch
from egg_n_bacon_housing.utils.data_quality import record_dataframe_quality
from egg_n_bacon_housing.utils.layer_writer import SimpleWriter, resolve_layer_paths
from egg_n_bacon_housing.utils.publication_health import PublicationPolicy

pytestmark = pytest.mark.unit

SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "tools" / "quality_report.py"


@pytest.fixture(scope="module")
def report_module() -> Any:
    """Load quality_report.py as a module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("quality_report", SCRIPT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def quality_tree(tmp_path: Path) -> dict[str, Any]:
    """Tmp data root with quality DB, quarantine parquets, and bronze manifest."""
    data_root = tmp_path / "data"
    pipeline = data_root / "pipeline"
    db_path = data_root / "quality_metrics.db"

    # Stable dataset: 5 identical snapshots → no anomaly, zero delta.
    for _ in range(5):
        record_dataframe_quality(
            pd.DataFrame({"a": range(100)}),
            dataset_name="stable",
            db_path=db_path,
            source="test",
            stage="L_silver",
        )

    # Collapse dataset: 100 rows then an empty (0-row) write.
    record_dataframe_quality(
        pd.DataFrame({"a": range(100)}), dataset_name="collapser", db_path=db_path, stage="L_silver"
    )
    record_dataframe_quality(
        pd.DataFrame({"a": pd.Series([], dtype="int64")}),
        dataset_name="collapser",
        db_path=db_path,
        stage="L_silver",
    )

    # Outlier dataset: 5×100-row baseline, then a 1000-row snapshot injected via
    # raw SQL so the stored baseline (mean=100, std=0) stays untouched — the
    # report must flag it (>50% row change against the stored baseline).
    for _ in range(5):
        record_dataframe_quality(
            pd.DataFrame({"a": range(100)}),
            dataset_name="outlier",
            db_path=db_path,
            source="test",
            stage="L_gold",
        )
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO run_snapshots "
            "(timestamp, dataset_name, stage, input_rows, output_rows, "
            "duplicate_count, null_percentage, column_count, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("2099-01-01 00:00:00", "outlier", "L_gold", 1000, 1000, 0, 0.0, 1, "test"),
        )
        conn.commit()
    finally:
        conn.close()

    # Quarantine parquets with the gateway's `_quarantine/<entity>_<ts>` naming.
    writer = SimpleWriter(data_dir=pipeline)
    writer.write(
        pd.DataFrame({"town": [f"T{i}" for i in range(10)]}),
        "_quarantine/HDB_20260101_120000",
        "silver",
        track_quality=False,
    )
    writer.write(
        pd.DataFrame({"town": [f"U{i}" for i in range(5)]}),
        "_quarantine/HDB_20260102_130000",
        "silver",
        track_quality=False,
    )
    writer.write(
        pd.DataFrame({"x": [1, 2]}),
        "_quarantine/Condo_sample_20260101_090000",
        "gold",
        track_quality=False,
    )
    writer.write(pd.DataFrame({"x": [1]}), "_quarantine/unparsed_name", "gold", track_quality=False)

    # Bronze manifest: one stale rolling dataset, one missing-with-parquet, one
    # threshold-free entry.
    bronze_dir = pipeline / "01_bronze"
    record_bronze_fetch(bronze_dir, "raw_hdb_resale", "datagov_api", 100)
    manifest_path = bronze_dir / "bronze_manifest.json"
    manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["raw_hdb_resale"]["fetched_at"] = (
        datetime.now(tz=UTC) - timedelta(days=40)
    ).isoformat()
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    record_bronze_fetch(bronze_dir, "external/MRTStations.geojson", "seed", 0)
    pd.DataFrame({"id": pd.Series([], dtype="int64")}).to_parquet(
        bronze_dir / "raw_condo_transactions.parquet", index=False
    )

    return {
        "data_root": data_root,
        "pipeline": pipeline,
        "db_path": db_path,
        "layer_paths": resolve_layer_paths(LayerDirs(), pipeline),
    }


@pytest.fixture()
def report(quality_tree: dict[str, Any], report_module: Any) -> dict[str, Any]:
    return report_module.build_report(quality_tree["db_path"], quality_tree["layer_paths"])


def _find(entries: list[dict[str, Any]], **match: Any) -> dict[str, Any]:
    hits = [e for e in entries if all(e[k] == v for k, v in match.items())]
    assert len(hits) == 1, f"expected exactly one match for {match}, got {hits}"
    return hits[0]


class TestTrends:
    def test_outlier_dataset_is_flagged(self, report: dict[str, Any]) -> None:
        trend = _find(report["trends"], dataset="outlier")
        assert trend["flagged"] is True
        assert trend["latest"]["rows"] == 1000
        assert trend["baseline"]["mean_rows"] == pytest.approx(100.0)
        assert any("Row count: 1000" in a for a in trend["anomalies"])
        assert "outlier [L_gold]" in report["flags"]["anomalous_datasets"]

    def test_stable_dataset_is_not_flagged(self, report: dict[str, Any]) -> None:
        trend = _find(report["trends"], dataset="stable")
        assert trend["flagged"] is False
        assert trend["latest"]["rows"] == 100
        assert trend["baseline"]["sample_count"] == 5
        assert trend["anomalies"] == []


class TestDeltas:
    def test_collapse_to_zero_detected(self, report: dict[str, Any]) -> None:
        delta = _find(report["deltas"], dataset="collapser")
        assert delta["previous_rows"] == 100
        assert delta["latest_rows"] == 0
        assert delta["row_delta"] == -100
        assert delta["pct_change"] == -100.0
        assert delta["collapse_to_zero"] is True
        assert "collapser [L_silver]" in report["flags"]["collapsed_datasets"]

        # A zero delta is not a collapse: the flag must not fire on a stable dataset.
        stable = _find(report["deltas"], dataset="stable")
        assert stable["row_delta"] == 0
        assert stable["collapse_to_zero"] is False


class TestQuarantine:
    def test_counts_parsed_per_entity(self, report: dict[str, Any]) -> None:
        entities = report["quarantine"]["entities"]
        hdb = _find(entities, entity="HDB")
        assert hdb["layer"] == "silver"
        assert hdb["files"] == 2
        assert hdb["rows"] == 15
        assert hdb["newest"] == "20260102_130000"

        condo = _find(entities, entity="Condo_sample")
        assert condo["files"] == 1
        assert condo["rows"] == 2

        unparsed = _find(entities, entity="unparsed_name")
        assert unparsed["newest"] == ""  # timestamp unparseable → sorts last

    def test_newest_first_ordering_and_totals(self, report: dict[str, Any]) -> None:
        entities = report["quarantine"]["entities"]
        newest = [e["newest"] for e in entities]
        assert newest == sorted(newest, reverse=True)
        assert newest[-1] == ""
        assert report["quarantine"]["total_files"] == 4
        assert report["quarantine"]["total_rows"] == 18
        assert report["flags"]["quarantine_files"] == 4

    def test_top_limits_entities(self, quality_tree: dict[str, Any], report_module: Any) -> None:
        report = report_module.build_report(
            quality_tree["db_path"], quality_tree["layer_paths"], top=1
        )
        assert report["quarantine"]["shown"] == 1
        assert report["quarantine"]["total_entities"] == 3


class TestFreshness:
    def test_stale_entry_flagged(self, report: dict[str, Any]) -> None:
        entry = _find(report["freshness"]["entries"], name="raw_hdb_resale")
        assert entry["flagged"] is True
        assert entry["status"] == "stale"
        assert entry["threshold_days"] == 35
        assert entry["age_days"] > 35
        assert "raw_hdb_resale" in report["flags"]["stale_bronze"]

    def test_missing_manifest_entry_flagged_when_parquet_present(
        self, report: dict[str, Any]
    ) -> None:
        entry = _find(report["freshness"]["entries"], name="raw_condo_transactions")
        assert entry["flagged"] is True
        assert entry["status"] == "missing manifest entry (parquet present)"

    def test_threshold_free_entry_not_flagged(self, report: dict[str, Any]) -> None:
        entry = _find(report["freshness"]["entries"], name="external/MRTStations.geojson")
        assert entry["flagged"] is False
        assert entry["status"] == "ok"
        assert entry["threshold_days"] is None


class TestCli:
    def test_json_mode_is_valid_and_consistent(
        self, quality_tree: dict[str, Any], report_module: Any, capsys: pytest.CaptureFixture[str]
    ) -> None:
        exit_code = report_module.main(["--json", "--data", str(quality_tree["data_root"])])
        out = capsys.readouterr().out
        assert exit_code == 0
        parsed = json.loads(out)

        direct = report_module.build_report(quality_tree["db_path"], quality_tree["layer_paths"])
        assert parsed["flags"] == direct["flags"]
        assert parsed["quarantine"]["entities"] == direct["quarantine"]["entities"]
        outlier = _find(parsed["trends"], dataset="outlier")
        assert outlier["flagged"] is True
        assert _find(parsed["freshness"]["entries"], name="raw_hdb_resale")["status"] == "stale"

    def test_human_report_read_only_and_exit_zero(
        self,
        tmp_path: Path,
        quality_tree: dict[str, Any],
        report_module: Any,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def tree_state() -> set[tuple[str, int]]:
            return {
                (str(p.relative_to(tmp_path)), p.stat().st_mtime_ns)
                for p in tmp_path.rglob("*")
                if p.is_file()
            }

        before = tree_state()
        exit_code = report_module.main(["--data", str(quality_tree["data_root"])])
        out = capsys.readouterr().out
        assert exit_code == 0
        for section in ("Snapshot trends", "Row-count deltas", "Quarantine", "Bronze freshness"):
            assert section in out
        assert "COLLAPSE TO ZERO" in out
        assert tree_state() == before  # nothing written, no mtime touched

    def test_missing_db_and_manifest_exit_zero(
        self, tmp_path: Path, report_module: Any, capsys: pytest.CaptureFixture[str]
    ) -> None:
        exit_code = report_module.main(["--json", "--data", str(tmp_path / "empty")])
        out = capsys.readouterr().out
        assert exit_code == 0
        parsed = json.loads(out)
        assert parsed["quality_db"]["exists"] is False
        assert parsed["quality_db"]["snapshot_count"] == 0
        assert parsed["freshness"]["manifest_exists"] is False
        assert any("manifest not found" in note for note in parsed["freshness"]["notes"])
        assert parsed["flags"] == {
            "anomalous_datasets": [],
            "collapsed_datasets": [],
            "stale_bronze": [],
            "quarantine_files": 0,
            "quarantine_rows": 0,
        }

    def test_unreadable_db_exit_one(
        self, tmp_path: Path, report_module: Any, capsys: pytest.CaptureFixture[str]
    ) -> None:
        bad_root = tmp_path / "bad"
        bad_root.mkdir()
        (bad_root / "quality_metrics.db").write_bytes(b"this is not a sqlite database")
        exit_code = report_module.main(["--json", "--data", str(bad_root)])
        assert exit_code == 1
        assert "unreadable" in capsys.readouterr().err

    def test_dataset_filter_narrows_all_sections(
        self, quality_tree: dict[str, Any], report_module: Any
    ) -> None:
        report = report_module.build_report(
            quality_tree["db_path"], quality_tree["layer_paths"], dataset="hdb"
        )
        assert [t["dataset"] for t in report["trends"]] == []
        assert [e["entity"] for e in report["quarantine"]["entities"]] == ["HDB"]
        assert all("hdb" in e["name"].lower() for e in report["freshness"]["entries"])


# ---------------------------------------------------------------------------
# R10c / R10d: publication health (report-only)
# ---------------------------------------------------------------------------

FIXED_NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)


def _iso(days_from_now: float) -> str:
    return (FIXED_NOW + timedelta(days=days_from_now)).isoformat()


@pytest.fixture()
def health_tree(tmp_path: Path) -> dict[str, Any]:
    """Tmp data root + app releases exercising every health signal state."""
    data_root = tmp_path / "data"
    pipeline = data_root / "pipeline"
    db_path = data_root / "quality_metrics.db"

    # Two snapshots so the report has a real row delta; one has nulls.
    record_dataframe_quality(
        pd.DataFrame({"a": range(100)}),
        dataset_name="unified_dataset",
        db_path=db_path,
        stage="L_platinum",
    )
    record_dataframe_quality(
        pd.DataFrame({"a": [None] * 25 + list(range(75))}),
        dataset_name="unified_dataset",
        db_path=db_path,
        stage="L_platinum",
    )

    writer = SimpleWriter(data_dir=pipeline)
    # Current gateway layout: _quarantine/<dataset>/<run_id>.parquet
    writer.write(
        pd.DataFrame({"town": [f"T{i}" for i in range(4)]}),
        "_quarantine/unified_dataset/20261114T044533540830Z_deadbeef",
        "platinum",
        track_quality=False,
    )
    # Legacy flat layout must still be counted.
    writer.write(
        pd.DataFrame({"town": [f"U{i}" for i in range(2)]}),
        "_quarantine/HDB_20260102_130000",
        "silver",
        track_quality=False,
    )
    # Published output rows form the quarantine-rate denominator.
    writer.write(pd.DataFrame({"x": range(100)}), "published", "gold", track_quality=False)

    bronze_dir = pipeline / "01_bronze"
    bronze_dir.mkdir(parents=True, exist_ok=True)
    (bronze_dir / MANIFEST_FILENAME).write_text(
        json.dumps(
            {
                "raw_hdb_resale": {"fetched_at": _iso(-40), "source": "datagov_api", "rows": 5},
                "raw_condo_transactions": {"fetched_at": _iso(-2), "source": "ura_api", "rows": 7},
                "raw_hdb_rental": {"fetched_at": _iso(3), "source": "datagov_api", "rows": 3},
                "raw_rental_index": {"fetched_at": "not-a-date", "source": "datagov_api"},
                "external/BusStops.parquet": {"fetched_at": _iso(-1), "source": "r2_external"},
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    app_data = tmp_path / "app" / "public" / "data"
    (app_data / "observed" / "gen1").mkdir(parents=True)
    (app_data / "observed" / "gen1" / "periods.json.gz").write_bytes(b"payload-not-read")
    (app_data / "dashboard-release.json").write_text(
        json.dumps(
            {
                "schemaVersion": "1.0.0",
                "generation": "legacy-generation",
                "generatedAt": "2026-11-03T14:27:33Z",
                "observationRange": {
                    "startMonth": "1990-01",
                    "endMonth": "2026-10",
                    "completeYear": 2025,
                },
                "trailingMonth": {"lastCompleteMonth": "2026-10", "resolvedFrom": "declared"},
                "assets": [{"path": "dashboard_overview.json.gz"}],
                # Column lists name person-level fields; the report must never echo them.
                "provenance": {
                    "sources": [
                        {
                            "name": "unified_dataset",
                            "rows": 1_234_854,
                            "columns": ["address", "block", "street_name"],
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (app_data / "dashboard-release-v2.json").write_text(
        json.dumps(
            {
                "schemaVersion": "2.1.0",
                "generation": "v2-generation",
                "generatedAt": None,
                "cutoffMonth": "2026-10",
                "cutoffSource": "declared",
                "methodVersion": "observed-aggregates-2",
                "assets": [
                    {"path": "observed/gen1/periods.json.gz"},
                    {"path": "observed/gen1/missing.json.gz"},
                ],
                "identity": {"cutoffMonth": "2026-10", "inputs": {"unified_dataset": "sha"}},
            }
        ),
        encoding="utf-8",
    )

    return {
        "data_root": data_root,
        "db_path": db_path,
        "layer_paths": resolve_layer_paths(LayerDirs(), pipeline),
        "app_data": app_data,
    }


def _health(quality_tree: dict[str, Any], report_module: Any, **kwargs: Any) -> dict[str, Any]:
    report = report_module.build_report(
        quality_tree["db_path"],
        quality_tree["layer_paths"],
        now=kwargs.pop("now", FIXED_NOW),
        app_data_dir=kwargs.pop("app_data_dir", quality_tree.get("app_data")),
        **kwargs,
    )
    return report["publication_health"]


class TestPublicationHealthSignals:
    def test_source_states_separate_fresh_stale_and_unknown(self, health_tree, report_module):
        health = _health(health_tree, report_module)

        assert health["sources"]["measured"] is True
        assert "raw_condo_transactions" in health["sources"]["fresh"]
        assert "raw_hdb_resale" in health["sources"]["stale"]
        # A future timestamp and an unreadable one are unknown — never fresh.
        assert "raw_hdb_rental" in health["sources"]["unknown"]
        assert "raw_rental_index" in health["sources"]["unknown"]

    def test_every_source_entry_carries_its_threshold_kind_and_undeclared_requiredness(
        self, health_tree, report_module
    ):
        entries = {e["name"]: e for e in _health(health_tree, report_module)["sources"]["entries"]}

        assert entries["raw_hdb_resale"]["threshold_days"] == 35
        assert entries["raw_hdb_resale"]["threshold_kind"] == "observability"
        assert entries["external/BusStops.parquet"]["threshold_days"] is None
        assert all(entry["required"] is None for entry in entries.values())

    def test_future_timestamp_reports_unknown_state_and_problem(self, health_tree, report_module):
        entries = {e["name"]: e for e in _health(health_tree, report_module)["sources"]["entries"]}

        rental = entries["raw_hdb_rental"]
        assert rental["state"] == "unknown"
        assert rental["problem"] == "future-fetched-at"
        assert rental["age_days"] is None

    def test_observation_cutoff_and_generation_come_from_release_metadata(
        self, health_tree, report_module
    ):
        health = _health(health_tree, report_module)

        observation = health["observation"]
        assert observation["measured"] is True
        assert observation["cutoff_month"] == "2026-10"
        assert observation["cutoff_source"] == "declared"
        assert observation["start_month"] == "1990-01"
        assert observation["complete_year"] == 2025
        assert observation["reason"] is None
        assert [r["kind"] for r in observation["per_release"]] == ["legacy", "v2"]
        assert {r["cutoff_month"] for r in observation["per_release"]} == {"2026-10"}
        assert {r["cutoff_source"] for r in observation["per_release"]} == {"declared"}

        generations = {g["kind"]: g for g in health["generation"]["generations"]}
        assert generations["legacy"]["generation"] == "legacy-generation"
        assert generations["v2"]["generation"] == "v2-generation"
        assert generations["v2"]["assets"] == {
            "count": 2,
            "missing": ["observed/gen1/missing.json.gz"],
        }

    def test_row_counts_and_missingness_come_from_the_quality_db(self, health_tree, report_module):
        health = _health(health_tree, report_module)

        dataset = next(
            d for d in health["row_counts"]["datasets"] if d["dataset"] == "unified_dataset"
        )
        assert dataset["output_rows"] == 100
        assert dataset["input_rows"] == 100
        assert dataset["row_delta"] == 0
        assert health["row_counts"]["collapsed"] == []
        missingness = next(
            m for m in health["missingness"]["datasets"] if m["dataset"] == "unified_dataset"
        )
        assert missingness["null_pct"] == pytest.approx(25.0)

    def test_nested_quarantine_layout_is_counted(self, health_tree, report_module):
        """Regression: the flat-only scan reported 0 quarantined files for real data."""
        health = _health(health_tree, report_module)

        assert health["quarantine"]["files"] == 2
        assert health["quarantine"]["rows"] == 6
        layers = {layer["layer"]: layer for layer in health["quarantine"]["by_layer"]}
        assert layers["platinum"]["quarantine_files"] == 1
        assert layers["platinum"]["quarantine_rows"] == 4
        assert layers["silver"]["quarantine_rows"] == 2  # legacy flat naming still counted

    def test_quarantine_rates_are_per_layer_never_a_cross_layer_sum(
        self, health_tree, report_module
    ):
        """The medallion layers repeat the same data, so totals are not a denominator."""
        health = _health(health_tree, report_module)
        layers = {layer["layer"]: layer for layer in health["quarantine"]["by_layer"]}

        # gold has published rows and no quarantine → a real measured 0.0 rate.
        assert layers["gold"]["published_rows"] == 100
        assert layers["gold"]["rate_measured"] is True
        assert layers["gold"]["quarantine_rate"] == 0.0
        assert layers["gold"]["denominator_rows"] == 100
        # platinum holds quarantine but no published parquet in this tree.
        assert layers["platinum"]["rate_measured"] is False
        assert layers["platinum"]["quarantine_rate"] is None
        assert layers["platinum"]["rate_reason"] == "no-published-rows"
        # No single aggregate rate is published, and the basis is stated.
        assert "quarantine_rate" not in health["quarantine"]
        assert "per layer only" in health["quarantine"]["rate_basis"]

    def test_unreadable_quarantine_file_makes_the_rate_unknown(self, tmp_path, report_module):
        """An incomplete numerator must never look measured."""
        pipeline = tmp_path / "pipeline"
        writer = SimpleWriter(data_dir=pipeline)
        writer.write(pd.DataFrame({"x": range(100)}), "published", "gold", track_quality=False)
        quarantine = pipeline / "03_gold" / "_quarantine" / "unified_dataset"
        quarantine.mkdir(parents=True)
        (quarantine / "20261114T044533540830Z_broken.parquet").write_bytes(b"not a parquet file")

        report = report_module.build_report(
            tmp_path / "absent.db",
            resolve_layer_paths(LayerDirs(), pipeline),
            now=FIXED_NOW,
            app_data_dir=None,
        )
        gold = next(layer for layer in report["quarantine"]["layers"] if layer["layer"] == "gold")

        assert gold["unreadable_quarantine_files"] == 1
        assert gold["published_rows"] == 100
        assert gold["rate_measured"] is False
        assert gold["quarantine_rate"] is None
        assert gold["rate_reason"] == "unreadable-quarantine-files"

    def test_unreadable_published_file_makes_the_rate_unknown(self, tmp_path, report_module):
        pipeline = tmp_path / "pipeline"
        writer = SimpleWriter(data_dir=pipeline)
        writer.write(
            pd.DataFrame({"x": [1, 2, 3]}),
            "_quarantine/unified_dataset/20261114T044533540830Z_run",
            "gold",
            track_quality=False,
        )
        (pipeline / "03_gold" / "broken.parquet").write_bytes(b"not a parquet file")

        report = report_module.build_report(
            tmp_path / "absent.db",
            resolve_layer_paths(LayerDirs(), pipeline),
            now=FIXED_NOW,
            app_data_dir=None,
        )
        gold = next(layer for layer in report["quarantine"]["layers"] if layer["layer"] == "gold")

        assert gold["unreadable_published_files"] == 1
        assert gold["rate_measured"] is False
        assert gold["rate_reason"] == "unreadable-published-files"

    def test_dataset_filter_scopes_both_sides_of_the_rate(self, tmp_path, report_module):
        pipeline = tmp_path / "pipeline"
        writer = SimpleWriter(data_dir=pipeline)
        writer.write(
            pd.DataFrame({"x": range(100)}), "unified_dataset", "gold", track_quality=False
        )
        writer.write(pd.DataFrame({"x": range(50)}), "other_dataset", "gold", track_quality=False)
        writer.write(
            pd.DataFrame({"x": range(4)}),
            "_quarantine/unified_dataset/20261114T044533540830Z_run",
            "gold",
            track_quality=False,
        )
        writer.write(
            pd.DataFrame({"x": range(10)}),
            "_quarantine/other_dataset/20261114T044533540830Z_run",
            "gold",
            track_quality=False,
        )
        layer_paths = resolve_layer_paths(LayerDirs(), pipeline)

        scoped = report_module.build_report(
            tmp_path / "absent.db", layer_paths, dataset="unified", now=FIXED_NOW, app_data_dir=None
        )
        unscoped = report_module.build_report(
            tmp_path / "absent.db", layer_paths, now=FIXED_NOW, app_data_dir=None
        )

        gold = next(layer for layer in scoped["quarantine"]["layers"] if layer["layer"] == "gold")
        assert gold["quarantine_rows"] == 4
        assert gold["published_rows"] == 100  # other_dataset excluded from the denominator
        assert gold["quarantine_rate"] == pytest.approx(4 / 104)

        gold_all = next(
            layer for layer in unscoped["quarantine"]["layers"] if layer["layer"] == "gold"
        )
        assert gold_all["quarantine_rows"] == 14
        assert gold_all["published_rows"] == 150
        assert gold_all["quarantine_rate"] == pytest.approx(14 / 164)

    def test_join_coverage_is_unknown_not_healthy(self, health_tree, report_module):
        join = _health(health_tree, report_module)["join_coverage"]

        assert join["measured"] is False
        assert join["value"] is None
        assert "no persisted" in str(join["reason"])

    def test_unmeasured_signals_are_listed_as_unknown(self, health_tree, report_module):
        health = _health(health_tree, report_module)

        assert any("requiredness" in u for u in health["unknowns"])
        assert any("freshness limits" in u for u in health["unknowns"])
        assert any("fetch ages" in u for u in health["unknowns"])

    def test_missing_inputs_are_named_as_prerequisites(self, tmp_path, report_module):
        health = _health(
            {
                "db_path": tmp_path / "absent.db",
                "layer_paths": resolve_layer_paths(LayerDirs(), tmp_path / "pipeline"),
            },
            report_module,
            app_data_dir=None,
        )

        assert health["sources"]["measured"] is False
        assert health["generation"]["measured"] is False
        assert any("quality_metrics.db missing" in p for p in health["prerequisites"])
        assert any("bronze manifest missing" in p for p in health["prerequisites"])
        assert any("no release metadata" in p for p in health["prerequisites"])
        assert all(layer["rate_measured"] is False for layer in health["quarantine"]["by_layer"])


class TestPublicationHealthPolicyView:
    def test_report_only_verdict_is_never_evaluated_or_pass(self, health_tree, report_module):
        policies = _health(health_tree, report_module)["policies"]

        assert len(policies) == 2
        for policy in policies:
            assert policy["mode"] == "report-only"
            assert policy["approved"] is False
            assert policy["verdict"] == "not-evaluated"
            assert policy["blockers"] == []
            assert policy["missing_prerequisites"]

    def test_approved_policy_blocks_a_stale_candidate(self, health_tree, report_module):
        """The enforcement path is exercised only through an explicit test policy."""
        health = _health(
            health_tree,
            report_module,
            publication_policy=PublicationPolicy(
                approved=True,
                required_sources=("raw_hdb_resale",),
                freshness_limit_days={"raw_hdb_resale": 35},
                unknown_age_blocks=True,
                static_exceptions_acknowledged=True,
                override_authority="data-owner",
                candidate_designation="v2-generation",
                approved_by="test-owner",
                approved_at="2026-12-04",
            ),
        )

        assert {p["verdict"] for p in health["policies"]} == {"block"}
        assert any(
            "raw_hdb_resale" in blocker
            for policy in health["policies"]
            for blocker in policy["blockers"]
        )


class TestPublicationHealthSafety:
    def test_report_is_deterministic_under_a_fixed_clock(self, health_tree, report_module):
        first = report_module.build_report(
            health_tree["db_path"],
            health_tree["layer_paths"],
            now=FIXED_NOW,
            app_data_dir=health_tree["app_data"],
        )
        second = report_module.build_report(
            health_tree["db_path"],
            health_tree["layer_paths"],
            now=FIXED_NOW,
            app_data_dir=health_tree["app_data"],
        )

        assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)

    def test_ages_change_with_the_clock_but_the_clock_is_recorded(self, health_tree, report_module):
        later = FIXED_NOW + timedelta(days=40)
        first = _health(health_tree, report_module)
        second = _health(health_tree, report_module, now=later)

        assert first["clock"] == {"now": _iso(0), "injected": True}
        assert second["clock"] == {"now": later.isoformat(timespec="seconds"), "injected": True}
        assert "raw_hdb_resale" in first["sources"]["stale"]
        assert "raw_condo_transactions" in second["sources"]["stale"]

    def test_no_raw_rows_addresses_or_credentials_are_emitted(self, health_tree, report_module):
        payload = json.dumps(_health(health_tree, report_module))

        # Recorded column lists name person-level fields; only identity/size survive.
        assert '"columns"' not in payload
        assert '"street_name"' not in payload
        assert '"address"' not in payload
        assert "payload-not-read" not in payload
        for secret_hint in ("api_key", "token", "secret", "password"):
            assert secret_hint not in payload.lower()

    def test_report_only_building_never_writes_or_refreshes(
        self, tmp_path, health_tree, report_module
    ):
        before = {
            (str(p.relative_to(tmp_path)), p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*")
            if p.is_file()
        }

        _health(health_tree, report_module)
        report_module.main(
            [
                "--json",
                "--data",
                str(health_tree["data_root"]),
                "--app-data",
                str(health_tree["app_data"]),
                "--now",
                _iso(0),
            ]
        )

        after = {
            (str(p.relative_to(tmp_path)), p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*")
            if p.is_file()
        }
        assert after == before


class TestPublicationHealthCli:
    def test_cli_json_includes_the_health_section(
        self, health_tree, report_module, capsys: pytest.CaptureFixture[str]
    ):
        exit_code = report_module.main(
            [
                "--json",
                "--data",
                str(health_tree["data_root"]),
                "--app-data",
                str(health_tree["app_data"]),
                "--now",
                _iso(0),
            ]
        )

        assert exit_code == 0
        parsed = json.loads(capsys.readouterr().out)
        assert parsed["generated_at"] == _iso(0)
        assert parsed["publication_health"]["observation"]["cutoff_month"] == "2026-10"
        assert parsed["publication_health"]["policies"][0]["verdict"] == "not-evaluated"

    def test_human_report_shows_health_and_unknowns(
        self, health_tree, report_module, capsys: pytest.CaptureFixture[str]
    ):
        exit_code = report_module.main(
            [
                "--data",
                str(health_tree["data_root"]),
                "--app-data",
                str(health_tree["app_data"]),
                "--now",
                _iso(0),
            ]
        )

        assert exit_code == 0
        out = capsys.readouterr().out
        assert "Publication health" in out
        assert "not-evaluated (mode report-only" in out
        # Match the label and its value, not the column padding between them.
        assert re.search(r"join coverage\s*:\s*unknown", out)
        assert re.search(r"needs approval\s*:", out)

    def test_invalid_now_is_a_usage_error(self, report_module):
        with pytest.raises(SystemExit) as excinfo:
            report_module.main(["--json", "--now", "not-a-timestamp"])

        assert excinfo.value.code == 2
