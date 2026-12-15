"""Tests for the stage-boundary column contract helper (utils/contracts.py)."""

import pandas as pd
import pytest

from egg_n_bacon_housing.utils.contracts import require_columns

pytestmark = pytest.mark.unit


class TestRequireColumns:
    @pytest.mark.parametrize(
        ("df", "required", "dataset"),
        [
            pytest.param(
                pd.DataFrame({"lat": [1.3], "lon": [103.8], "price": [500_000]}),
                {"lat", "lon", "price"},
                "geocoded_validated",
                id="all-present",
            ),
            pytest.param(
                pd.DataFrame({"a": pd.Series([], dtype="float64")}),
                {"a"},
                "no_rows",
                id="column-present-but-zero-rows",
            ),
            pytest.param(pd.DataFrame(), set(), "anything", id="empty-requirement"),
            pytest.param(
                pd.DataFrame({"a": [1], "b": [2], "extra": ["ignored"]}),
                {"a"},
                "with_extra",
                id="extra-columns-allowed",
            ),
        ],
    )
    def test_satisfied_contracts_return_none(self, df, required, dataset):
        """A satisfied column contract returns None: row count and extra columns
        are irrelevant, and an empty requirement is trivially satisfied."""
        assert require_columns(df, required, dataset) is None

    @pytest.mark.parametrize(
        ("df", "required", "dataset", "expected"),
        [
            pytest.param(
                pd.DataFrame({"transaction_date": pd.Series([], dtype="object")}),
                {"price", "lat", "lon"},
                "transactions_enriched",
                "transactions_enriched is missing required columns: ['lat', 'lon', 'price']",
                id="sorted-regardless-of-set-order",
            ),
            pytest.param(
                pd.DataFrame({"lat": [1.3], "lon": [103.8]}),
                {"lat", "lon", "price"},
                "geocoded_validated",
                "geocoded_validated is missing required columns: ['price']",
                id="single-missing-column",
            ),
            pytest.param(
                pd.DataFrame(),
                {"b", "a"},
                "empty_frame",
                "empty_frame is missing required columns: ['a', 'b']",
                id="zero-row-frame-still-checked",
            ),
            pytest.param(
                pd.DataFrame({"keep": [1]}),
                {"keep", "x", "y", "z"},
                "my_dataset",
                "my_dataset is missing required columns: ['x', 'y', 'z']",
                id="present-columns-never-listed",
            ),
        ],
    )
    def test_missing_columns_raise_with_dataset_and_sorted_list(
        self, df, required, dataset, expected
    ):
        """The message names the dataset and lists exactly the sorted missing
        columns — present columns are never reported, and zero-row frames are
        not exempt from the contract."""
        with pytest.raises(ValueError) as excinfo:
            require_columns(df, required, dataset)

        assert str(excinfo.value) == expected
