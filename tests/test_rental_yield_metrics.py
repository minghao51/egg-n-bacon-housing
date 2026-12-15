"""Tests for components/05_metrics.py — rental yield in pa_monthly_metrics."""

import logging
import re

import pandas as pd
import pytest

pytestmark = pytest.mark.unit

_RENTAL_LOGGER = "egg_n_bacon_housing.components.feature_rental"


def _get_metrics_module():
    from egg_n_bacon_housing.components import metrics

    return metrics


class TestRentalYieldInPaMonthly:
    def test_computes_expected_columns(self, tmp_path):
        metrics = _get_metrics_module()

        df = pd.DataFrame(
            [
                {
                    "planning_area": "Toa Payoh",
                    "price": 500000.0,
                    "rental_yield_pct": 4.5,
                    "transaction_date": pd.Timestamp("2024-01-15"),
                },
                {
                    "planning_area": "Toa Payoh",
                    "price": 520000.0,
                    "rental_yield_pct": 5.0,
                    "transaction_date": pd.Timestamp("2024-01-20"),
                },
            ]
        )

        result = metrics.pa_monthly_metrics(df)

        assert not result.empty
        assert "median_rental_yield" in result.columns
        assert "avg_rental_yield" in result.columns
        assert result.iloc[0]["median_rental_yield"] == pytest.approx(4.75)
        assert result.iloc[0]["avg_rental_yield"] == pytest.approx(4.75)

        # A single data point still yields exactly one metric row.
        single = metrics.pa_monthly_metrics(
            pd.DataFrame(
                [
                    {
                        "planning_area": "Bishan",
                        "price": 600000.0,
                        "rental_yield_pct": 3.8,
                        "transaction_date": pd.Timestamp("2024-06-01"),
                    }
                ]
            )
        )
        assert len(single) == 1
        assert single.iloc[0]["median_rental_yield"] == pytest.approx(3.8)

    def test_without_rental_yield_column(self, tmp_path):
        metrics = _get_metrics_module()

        df = pd.DataFrame(
            [
                {
                    "planning_area": "Toa Payoh",
                    "price": 500000.0,
                    "transaction_date": pd.Timestamp("2024-01-01"),
                },
            ]
        )

        result = metrics.pa_monthly_metrics(df)
        assert not result.empty
        assert "median_rental_yield" not in result.columns

    def test_multiple_areas_grouped_separately(self, tmp_path):
        metrics = _get_metrics_module()

        df = pd.DataFrame(
            [
                {
                    "planning_area": "Toa Payoh",
                    "price": 500000.0,
                    "rental_yield_pct": 4.0,
                    "transaction_date": pd.Timestamp("2024-01-01"),
                },
                {
                    "planning_area": "Bishan",
                    "price": 800000.0,
                    "rental_yield_pct": 3.0,
                    "transaction_date": pd.Timestamp("2024-01-01"),
                },
                {
                    "planning_area": "Toa Payoh",
                    "price": 550000.0,
                    "rental_yield_pct": 5.0,
                    "transaction_date": pd.Timestamp("2024-01-01"),
                },
            ]
        )

        result = metrics.pa_monthly_metrics(df)
        assert len(result) == 2

        tp = result[result["planning_area"] == "Toa Payoh"]
        assert tp.iloc[0]["median_rental_yield"] == pytest.approx(4.5)


class TestRentalYieldMergeCoverageWarning:
    """WO-7: the sales×rents inner-merge drop warns with coverage numbers."""

    @staticmethod
    def _sales(towns: list[str]) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "town": town,
                    "price": 500000.0 - 100000.0 * i,
                    "flat_type": "4 ROOM",
                    "transaction_date": pd.Timestamp("2024-01-15"),
                }
                for i, town in enumerate(towns)
            ]
        )

    _RENTS = pd.DataFrame(
        [
            {
                "town": "TOA PAYOH",
                "flat_type": "4-ROOM",
                "monthly_rent": "3500",
                "rent_approval_date": "2024-01",
            }
        ]
    )

    @pytest.mark.parametrize(
        ("towns", "expect_warning"),
        [
            pytest.param(["TOA PAYOH", "BEDOK"], True, id="unmatched-sales-group-dropped"),
            pytest.param(["TOA PAYOH"], False, id="fully-matched-no-warning"),
        ],
    )
    def test_merge_drop_warning_includes_group_coverage(self, caplog, towns, expect_warning):
        from egg_n_bacon_housing.components.feature_rental import rental_yield

        hdb_validated = self._sales(towns)

        with caplog.at_level(logging.WARNING, logger=_RENTAL_LOGGER):
            result = rental_yield(hdb_validated, self._RENTS.copy(), pd.DataFrame())

        # Only the matched town survives the inner merge (BEDOK has no rents).
        assert list(result["town"].unique()) == ["TOA PAYOH"]

        merge_warnings = [r for r in caplog.records if "Rental yield join" in r.getMessage()]
        if not expect_warning:
            assert merge_warnings == []
            return
        assert len(merge_warnings) == 1, caplog.text
        assert merge_warnings[0].levelno == logging.WARNING
        # Loose: the dropped-of-total groups and their coverage are reported,
        # without pinning the exact wording around the numbers.
        message = merge_warnings[0].getMessage()
        assert re.search(r"\b1\b\D+\b2\b", message)
        assert re.search(r"coverage\D+50", message)


class TestRentalYieldNodeMaterialization:
    """rental_yield validates (persist=False); materialize_rental_yield persists.

    Mirrors the old inline-gateway contract: the persisted frame contains only
    schema-valid rows, under the PUBLISHED_LAYERS name/layer pair.
    """

    @staticmethod
    def _node_inputs(monthly_rent: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        hdb_validated = pd.DataFrame(
            [
                {
                    "town": "TOA PAYOH",
                    "price": 500000.0,
                    "flat_type": "4 ROOM",
                    "transaction_date": pd.Timestamp("2024-01-15"),
                },
                {
                    "town": "TOA PAYOH",
                    "price": 520000.0,
                    "flat_type": "4 ROOM",
                    "transaction_date": pd.Timestamp("2024-01-28"),
                },
            ]
        )
        raw_hdb_rental = pd.DataFrame(
            [
                {
                    "town": "TOA PAYOH",
                    "flat_type": "4-ROOM",
                    "monthly_rent": monthly_rent,
                    "rent_approval_date": "2024-01",
                }
            ]
        )
        raw_rental_index = pd.DataFrame(
            [{"quarter": "2024-Q1", "locality": "Whole Island", "index": "108.2"}]
        )
        return hdb_validated, raw_hdb_rental, raw_rental_index

    def test_node_writes_nothing_and_materializer_persists_gold(self, tmp_path):
        from egg_n_bacon_housing.components.feature_rental import rental_yield
        from egg_n_bacon_housing.components.materialization import materialize_rental_yield
        from egg_n_bacon_housing.utils.layer_writer import PUBLISHED_LAYERS, SimpleWriter

        writer = SimpleWriter(tmp_path)

        df = rental_yield(*self._node_inputs(monthly_rent="3500"))

        assert not df.empty
        assert not list(tmp_path.rglob("*.parquet"))

        path = materialize_rental_yield(df, writer)

        assert path is not None
        layer = PUBLISHED_LAYERS["rental_yield"]
        assert path == writer.resolve_path("rental_yield", layer, tmp_path)
        pd.testing.assert_frame_equal(pd.read_parquet(path), df)

        # pa_monthly_metrics persists under the same published name/layer contract.
        from egg_n_bacon_housing.components.materialization import materialize_pa_monthly_metrics

        metrics = _get_metrics_module()
        pa_monthly = metrics.pa_monthly_metrics(
            pd.DataFrame(
                [
                    {
                        "planning_area": "Toa Payoh",
                        "price": 500000.0,
                        "rental_yield_pct": 4.5,
                        "transaction_date": pd.Timestamp("2024-01-15"),
                    }
                ]
            )
        )
        pa_path = materialize_pa_monthly_metrics(pa_monthly, writer)

        assert pa_path is not None
        assert pa_path == writer.resolve_path(
            "pa_monthly_metrics", PUBLISHED_LAYERS["pa_monthly_metrics"], tmp_path
        )
        pd.testing.assert_frame_equal(pd.read_parquet(pa_path), pa_monthly)

    def test_quarantined_rows_warn_and_write_nothing(self, tmp_path, caplog):
        """A computed row violating HRentalYieldRecord is dropped with a warning."""
        import logging

        from egg_n_bacon_housing.components.feature_rental import rental_yield

        # yield = 20000*12/510000*100 ~ 47% violates rental_yield_pct <= 20.
        with caplog.at_level(
            logging.WARNING, logger="egg_n_bacon_housing.components.feature_rental"
        ):
            df = rental_yield(*self._node_inputs(monthly_rent="20000"))

        assert df.empty
        assert any(
            "rental_yield: 1 row(s) quarantined at the gold boundary" in record.getMessage()
            for record in caplog.records
        )
        assert not list(tmp_path.rglob("*.parquet"))


class TestRentalIndexSeriesSelection:
    """The rental index is one series per month, not one per property type.

    RS02 found `rental_yield.parquet` carrying 3,623 rows for 1,749 town-months:
    the source has three property-type series per quarter under the same
    locality, and merging them on `month` alone multiplied every row. These
    tests pin the selection and the no-fan-out guard.
    """

    @staticmethod
    def _sales() -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "town": "TOA PAYOH",
                    "price": 500000.0,
                    "flat_type": "4 ROOM",
                    "transaction_date": pd.Timestamp("2024-02-15"),
                }
            ]
        )

    @staticmethod
    def _rents() -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "town": "TOA PAYOH",
                    "flat_type": "4-ROOM",
                    "monthly_rent": 3000.0,
                    "rent_approval_date": "2024-02",
                }
            ]
        )

    def test_three_property_type_series_produce_one_row_per_town_month(self):
        from egg_n_bacon_housing.components.feature_rental import rental_yield

        raw_rental_index = pd.DataFrame(
            [
                {
                    "quarter": "2024-Q1",
                    "locality": "Whole Island",
                    "property_type": "Landed",
                    "index": "64.0",
                },
                {
                    "quarter": "2024-Q1",
                    "locality": "Whole Island",
                    "property_type": "Non-Landed",
                    "index": "66.4",
                },
                {
                    "quarter": "2024-Q1",
                    "locality": "Whole Island",
                    "property_type": "All Residential",
                    "index": "63.4",
                },
            ]
        )

        df = rental_yield(self._sales(), self._rents(), raw_rental_index)

        assert len(df) == 1
        assert df[["town", "month"]].duplicated().sum() == 0
        # Non-Landed is preferred: it is the continuous, HDB-relevant series.
        assert df["rental_index"].tolist() == [66.4]

    def test_all_residential_is_used_only_when_nothing_else_exists(self):
        from egg_n_bacon_housing.components.feature_rental import rental_yield

        raw_rental_index = pd.DataFrame(
            [
                {
                    "quarter": "2024-Q1",
                    "locality": "Whole Island",
                    "property_type": "All Residential",
                    "index": "63.4",
                }
            ]
        )

        df = rental_yield(self._sales(), self._rents(), raw_rental_index)

        assert len(df) == 1
        assert df["rental_index"].tolist() == [63.4]

    def test_a_source_without_property_type_still_works(self):
        from egg_n_bacon_housing.components.feature_rental import rental_yield

        raw_rental_index = pd.DataFrame(
            [{"quarter": "2024-Q1", "locality": "Whole Island", "index": "108.2"}]
        )

        df = rental_yield(self._sales(), self._rents(), raw_rental_index)

        assert len(df) == 1
        assert df["rental_index"].tolist() == [108.2]

    def test_a_duplicated_quarter_does_not_fan_out(self):
        from egg_n_bacon_housing.components.feature_rental import rental_yield

        raw_rental_index = pd.DataFrame(
            [
                {
                    "quarter": "2024-Q1",
                    "locality": "Whole Island",
                    "property_type": "All Residential",
                    "index": "63.4",
                },
                {
                    "quarter": "2024-Q1",
                    "locality": "Whole Island",
                    "property_type": "All Residential",
                    "index": "63.4",
                },
            ]
        )

        df = rental_yield(self._sales(), self._rents(), raw_rental_index)

        assert len(df) == 1
        assert df["rental_index"].tolist() == [63.4]

    def test_no_chosen_series_leaves_the_context_column_out(self):
        from egg_n_bacon_housing.components.feature_rental import rental_yield

        # Only the "Landed" series exists for this quarter. The index is
        # context, so the build proceeds without it rather than borrowing a
        # segment that does not describe HDB flats.
        raw_rental_index = pd.DataFrame(
            [
                {
                    "quarter": "2024-Q1",
                    "locality": "Whole Island",
                    "property_type": "Landed",
                    "index": "64.0",
                }
            ]
        )

        df = rental_yield(self._sales(), self._rents(), raw_rental_index)

        assert len(df) == 1
        assert "rental_index" not in df.columns
