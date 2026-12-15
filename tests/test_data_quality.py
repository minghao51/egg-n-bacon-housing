"""Tests for data quality monitoring and TrackedWriter integration."""

import sqlite3

import pandas as pd
import pytest

from egg_n_bacon_housing.config import Settings
from egg_n_bacon_housing.utils import data_quality
from egg_n_bacon_housing.utils.layer_writer import TrackedWriter

pytestmark = pytest.mark.unit


def test_collector_init_and_recording(tmp_path):
    db_path = tmp_path / "quality_metrics.db"
    collector = data_quality.get_collector(db_path)

    # Database is initialized on creation
    assert db_path.exists()

    # Check database tables
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = [r[0] for r in cursor.fetchall()]
    assert "run_snapshots" in tables
    assert "historical_baselines" in tables
    conn.close()

    # Record snapshot
    df = pd.DataFrame({"a": [1, 2, 3], "b": [None, 4, 5]})
    snapshot = data_quality.record_dataframe_quality(
        df,
        dataset_name="L1_test_dataset",
        db_path=db_path,
        source="test_runner",
        stage="L1",
        input_rows=3,
    )

    assert snapshot.output_rows == 3
    assert snapshot.null_percentage == pytest.approx(
        16.67, abs=0.1
    )  # 1 null out of 6 elements = 16.67%
    assert snapshot.duplicate_count == 0

    # Retrieve baseline
    baseline = collector.get_baseline("L1_test_dataset", "L1")
    assert baseline is not None
    assert baseline.sample_count == 1
    assert baseline.mean_rows == 3.0
    assert baseline.std_rows == 0.0


def test_welford_incremental_baseline(tmp_path):
    db_path = tmp_path / "quality_metrics.db"
    collector = data_quality.get_collector(db_path)

    # Record multiple snapshots to test welford incremental stats
    # Sample row counts: 100, 110, 90 (mean = 100)
    for rows in [100, 110, 90]:
        df = pd.DataFrame({"col": range(rows)})
        data_quality.record_dataframe_quality(
            df,
            dataset_name="L1_welford_test",
            db_path=db_path,
            stage="L1",
            input_rows=rows,
        )

    baseline = collector.get_baseline("L1_welford_test", "L1")
    assert baseline is not None
    assert baseline.sample_count == 3
    assert baseline.mean_rows == pytest.approx(100.0)
    # Sample std of [100, 110, 90]: sqrt(((0)^2 + (10)^2 + (10)^2) / 2) = 10.
    # The std_* columns must hold the standard deviation itself, not the
    # variance (the historical trap: sqrt was applied at read time instead).
    assert baseline.std_rows == pytest.approx(10.0)


def _snapshot(
    dataset_name: str, *, output_rows: int = 100, null_percentage: float = 0.0
) -> data_quality.QualitySnapshot:
    from datetime import UTC, datetime

    return data_quality.QualitySnapshot(
        timestamp=datetime.now(tz=UTC).strftime("%Y-%m-%d %H:%M:%S"),
        dataset_name=dataset_name,
        input_rows=100,
        output_rows=output_rows,
        duplicate_count=0,
        null_percentage=null_percentage,
        columns=["col"],
        data_types={"col": "int64"},
        source="test",
        stage="L1",
    )


@pytest.mark.parametrize(
    ("dataset_name", "baseline_rows", "baseline_null_pcts", "benign", "extreme"),
    [
        # Low-variance baseline (std_rows <= 0.01): the percentage-change branch
        # decides, so +40% is quiet and +200% fires exactly one anomaly.
        pytest.param(
            "L1_low_var_test",
            [100] * 4,
            [0.0] * 4,
            {"output_rows": 140},
            {"output_rows": 300},
            id="pct-change-branch",
        ),
        # Baseline with variance (mean 101, std ~1.05): the 3-sigma z-score branch
        # decides, so ~1 sigma is quiet and ~46 sigma fires exactly one anomaly.
        pytest.param(
            "L1_high_var_test",
            [100] * 5 + [102] * 5,
            [0.0] * 10,
            {"output_rows": 102},
            {"output_rows": 150},
            id="z-score-branch",
        ),
        # Null-percentage baseline (mean 11%, std ~1.05%): same z-score rule on the
        # null metric, so 11% is quiet and 50% (~37 sigma) fires exactly one anomaly.
        pytest.param(
            "L1_null_var_test",
            [100] * 10,
            [10.0] * 5 + [12.0] * 5,
            {"null_percentage": 11.0},
            {"null_percentage": 50.0},
            id="null-percentage-z-score",
        ),
    ],
)
def test_anomaly_detection(
    tmp_path, dataset_name, baseline_rows, baseline_null_pcts, benign, extreme
):
    """Each anomaly branch fires only past its own threshold and not before."""
    db_path = tmp_path / "quality_metrics.db"
    collector = data_quality.get_collector(db_path)

    for rows, null_pct in zip(baseline_rows, baseline_null_pcts, strict=True):
        collector.record_snapshot(
            _snapshot(dataset_name, output_rows=rows, null_percentage=null_pct)
        )

    # Inside the threshold: no anomaly at all.
    assert collector.check_anomaly(_snapshot(dataset_name, **benign)) == []

    # Past the threshold: exactly one metric is reported.
    anomalies = collector.check_anomaly(_snapshot(dataset_name, **extreme))
    assert len(anomalies) == 1


def test_duplicate_logging_is_strict(tmp_path, caplog):
    """Any duplicate warns — no per-dataset exceptions remain."""
    df = pd.DataFrame({"a": [1, 1, 2]})
    with caplog.at_level("INFO", logger="egg_n_bacon_housing.utils.data_quality"):
        snapshot = data_quality.record_dataframe_quality(
            df,
            dataset_name="strict_duplicates",
            db_path=tmp_path / "quality_metrics.db",
        )

    # No stage supplied — the snapshot defaults to "unknown".
    assert snapshot.stage == "unknown"
    assert snapshot.duplicate_count == 1
    # Loose: the warning text may change, the warning must not go away.
    assert any("duplicat" in record.getMessage().lower() for record in caplog.records)


def test_tracked_writer_integration(tmp_path):
    # Configure settings with temp directory as data_dir
    settings = Settings(data_path=str(tmp_path))
    settings.pipeline.parquet_compression = "snappy"

    writer = TrackedWriter(data_dir=tmp_path, settings=settings)

    df = pd.DataFrame({"col1": [1, 2, 2], "col2": [None, "foo", "bar"]})

    # Write df using TrackedWriter
    written_path = writer.write(df, "cleaned_test_hdb", "silver")
    assert written_path.exists()

    # The quality database should be initialized and have recorded the entry
    db_path = settings.data_dir / "quality_metrics.db"
    assert db_path.exists()

    collector = data_quality.get_collector(db_path)
    baseline = collector.get_baseline("cleaned_test_hdb", "L_silver")
    assert baseline is not None
    assert baseline.sample_count == 1
    assert baseline.mean_rows == 3


def test_duplicate_scan_samples_above_row_limit(tmp_path):
    """Above _DUPLICATE_SCAN_ROW_LIMIT the duplicate scan uses a deterministic
    head sample (flagged on the snapshot); below it the count stays exact."""
    n = data_quality._DUPLICATE_SCAN_ROW_LIMIT + 10
    # Rows repeat every 1000, so a head sample cannot count them all.
    df = pd.DataFrame({"a": pd.Series(range(n)) % 1000})

    snapshot = data_quality.record_dataframe_quality(
        df,
        dataset_name="sampled_duplicates",
        db_path=tmp_path / "quality_metrics.db",
    )

    assert snapshot.duplicate_count_sampled is True
    assert snapshot.output_rows == n
    # A sampled count must not be presented as the exact full-frame total.
    assert 0 < snapshot.duplicate_count < n


def test_duplicate_scan_exact_below_row_limit(tmp_path):
    small = pd.DataFrame({"a": [1, 1, 2]})

    snapshot = data_quality.record_dataframe_quality(
        small,
        dataset_name="exact_duplicates",
        db_path=tmp_path / "quality_metrics.db",
    )

    assert snapshot.duplicate_count_sampled is False
    assert snapshot.duplicate_count == 1
