"""Test 04_export component."""

import inspect

import pandas as pd
import pytest

pytestmark = pytest.mark.unit


def _get_export_module():
    """Get the 04_export module."""
    from egg_n_bacon_housing.components import export

    return export


class TestPlatinumLayer:
    """Test platinum layer export functions."""

    def test_unified_dataset_with_empty_input(self, tmp_path):
        """Test that unified_dataset handles empty input."""
        export = _get_export_module()

        transactions_enriched = pd.DataFrame()

        result = export.unified_dataset(transactions_enriched)

        assert isinstance(result, pd.DataFrame)
        assert result.empty

    def test_unified_dataset_requires_contract_columns(self, tmp_path):
        export = _get_export_module()
        with pytest.raises(ValueError, match="missing required columns"):
            export.unified_dataset(pd.DataFrame([{"price": 500000.0}]))


def _unified_row(**overrides) -> dict:
    """A row satisfying the HUnifiedRecord platinum contract."""
    row = {
        "town": "TOA PAYOH",
        "lat": 1.35,
        "lon": 103.8,
        "price": 500000.0,
        "property_type": "hdb",
        "transaction_date": pd.Timestamp("2024-01-01"),
    }
    row.update(overrides)
    return row


class TestUnifiedDatasetPlatinumContract:
    """unified_dataset validates every row against HUnifiedRecord."""

    def test_valid_rows_pass_validation_unchanged(self, tmp_path):
        export = _get_export_module()
        df = pd.DataFrame([_unified_row(price=500000.0), _unified_row(price=600000.0)])

        result = export.unified_dataset(df)

        assert len(result) == 2
        assert "town" in result.columns
        # Materializer owns persistence — the node itself writes nothing.
        assert list(tmp_path.rglob("*.parquet")) == []

    @pytest.mark.parametrize(
        "poison",
        [
            pytest.param({"price": -1.0}, id="negative-price"),
            pytest.param({"lat": float("nan")}, id="nan-required-key"),
        ],
    )
    def test_invalid_row_quarantined_and_absent_from_published_frame(self, tmp_path, poison):
        """A rejected row is dropped from the frame the node returns."""
        export = _get_export_module()
        df = pd.DataFrame([_unified_row(price=500000.0), _unified_row(**poison)])

        result = export.unified_dataset(df)

        # Only the valid row survives, and it keeps its source identity.
        assert list(result.index) == [0]
        assert list(result["price"]) == [500000.0]
        # persist=False — quarantine frames are dropped, not written.
        assert list(tmp_path.rglob("*.parquet")) == []

    def test_default_policy_is_sample(self, tmp_path):
        """Item 22c: the node default flipped from "full" to "sample"; the
        pipeline injects the setting, the signature is the fallback contract."""
        export = _get_export_module()

        default = (
            inspect.signature(export.validate_unified_dataset)
            .parameters["large_table_validation_policy"]
            .default
        )
        assert default == "sample"

    def test_sample_policy_quarantines_sampled_rejects_exactly_once(self, tmp_path):
        """Item 22b/22c: the sample default quarantines a sampled reject exactly
        once and drops it from the published frame (no double-count)."""
        export = _get_export_module()
        rows = [_unified_row(price=500000.0 + i) for i in range(12)]
        # random_state=42 samples positions [10, 9, 0, 8, 5] from 12 rows.
        rows[10] = _unified_row(price=-1.0)
        df = pd.DataFrame(rows)

        result = export.validate_unified_dataset(
            df,
            large_table_validation_policy="sample",
            sample_validation_size=5,
        )

        assert len(result["unified_dataset"]) == 11
        assert list(result["unified_dataset_quarantine"]["_source_index"]) == [10]

        # The node publishes the same frame: the sampled reject is gone from it
        # — never published AND quarantined.
        published = export.unified_dataset(
            df,
            large_table_validation_policy="sample",
            sample_validation_size=5,
        )
        assert len(published) == 11
        assert not (published["price"] < 0).any()
        assert 10 not in published.index

    def test_node_validates_without_copying_input(self, tmp_path):
        """Item 22d: the platinum boundary routes through the same gateway
        without a defensive full-frame copy — and must not mutate its input."""
        export = _get_export_module()
        df = pd.DataFrame([_unified_row(), _unified_row(price=-1.0)])
        expected = df.copy()

        result = export.validate_unified_dataset(df)

        pd.testing.assert_frame_equal(df, expected)
        assert len(result["unified_dataset"]) == 1
        assert len(result["unified_dataset_quarantine"]) == 1
