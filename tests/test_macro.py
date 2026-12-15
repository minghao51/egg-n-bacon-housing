"""Unit tests for macro ingestion transform guards (WS12).

Focus: the GDP preferred-series fallback warning and the unified
first-non-``_id``-column rule for pivot frames lacking a ``DataSeries``
header (CPI / GDP / SORA / wage growth all share ``_label_column``).
"""

import logging

import pandas as pd
import pytest

from egg_n_bacon_housing.components.ingestion import macro

pytestmark = pytest.mark.unit

_MACRO_LOGGER = "egg_n_bacon_housing.components.ingestion.macro"


class TestGdpFallback:
    def test_preferred_label_present_uses_that_series(self):
        # The preferred series is deliberately NOT the first row: selecting it
        # (rather than falling back to the first label) is visible in the values.
        raw = pd.DataFrame(
            [
                {
                    "DataSeries": "Percent Change Over Same Period Previous Year",
                    "20261Q": "3.1",
                    "20262Q": "3.2",
                },
                {
                    "DataSeries": "GDP In Chained (2015) Dollars",
                    "20261Q": "100.0",
                    "20262Q": "110.0",
                },
            ]
        )

        result = macro._transform_gdp(raw)

        assert result["gdp"].tolist() == [100.0, 110.0]
        assert result["quarter"].dt.strftime("%Y-%m-%d").tolist() == ["2026-03-31", "2026-06-30"]

    def test_preferred_label_absent_falls_back_to_first_series(self):
        raw = pd.DataFrame(
            [
                {"DataSeries": "Fallback GDP Label", "20261Q": "100.0", "20262Q": "110.0"},
                {
                    "DataSeries": "Percent Change Over Same Period Previous Year",
                    "20261Q": "3.1",
                    "20262Q": "3.2",
                },
            ]
        )

        result = macro._transform_gdp(raw)

        # First series of the frame is melted; the result is not empty.
        assert result["gdp"].tolist() == [100.0, 110.0]
        assert result["quarter"].dt.strftime("%Y-%m-%d").tolist() == ["2026-03-31", "2026-06-30"]

    def test_preferred_label_absent_and_empty_frame_degrades_to_empty(self):
        """Fallback path with a preferred-label-less frame that melts to nothing
        (no parseable quarters) degrades to an empty frame instead of crashing."""
        raw = pd.DataFrame([{"DataSeries": "GDP In Chained (2015) Dollars", "junk": "x"}])

        result = macro._transform_gdp(raw)

        assert result.empty
        assert list(result.columns) == ["quarter", "gdp"]


class TestLabelColumnFallback:
    def test_monthly_melt_uses_first_non_id_column_on_header_drift(self):
        # A distractor column sits between the label and the period columns: a
        # last-column label choice would melt no 'All Items' rows.
        raw = pd.DataFrame([{"_id": 0, "Indicator": "All Items", "Notes": "x", "2026Jan": "101.0"}])

        result = macro._melt_pivot_monthly(raw, "All Items", "cpi")

        assert result["cpi"].tolist() == [101.0]
        assert result["date"].dt.strftime("%Y-%m-%d").tolist() == ["2026-01-01"]
        assert list(result.columns) == ["date", "cpi"]

    def test_quarterly_melt_uses_first_non_id_column_on_header_drift(self):
        raw = pd.DataFrame(
            [
                {
                    "_id": 0,
                    "Series": "Total Unemployment Rate",
                    "Notes": "x",
                    "20261Q": "2.0",
                }
            ]
        )

        result = macro._melt_pivot_quarterly(raw, "Total Unemployment Rate", "unemployment_rate")

        assert result["unemployment_rate"].tolist() == [2.0]
        assert result["quarter"].dt.strftime("%Y-%m-%d").tolist() == ["2026-03-31"]
        assert list(result.columns) == ["quarter", "unemployment_rate"]

    @pytest.mark.parametrize(
        "raw",
        [
            # Canonical layout: the label column IS 'DataSeries'.
            pd.DataFrame([{"metric": "ignored", "DataSeries": "Overall Economy", "2025": "4.5"}]),
            # Schema drift: no 'DataSeries', so the label is the first non-_id column.
            pd.DataFrame([{"_id": 0, "Indicator": "Overall Economy", "2025": "4.5"}]),
        ],
        ids=["dataseries-header", "dataseries-missing"],
    )
    def test_wage_growth_uses_first_non_id_column_not_last(self, raw):
        """Unified rule: the label is the first non-``_id`` column (position 1).

        The pre-WS12 wage-growth code used the LAST column, which on a frame
        without ``DataSeries`` would pick the period column '2025' as the
        label and melt garbage (an empty melt raises DatasetFetchError).
        """
        result = macro._transform_wage_growth(raw)

        assert result["wage_growth"].tolist() == [4.5, 4.5, 4.5, 4.5]
        assert result["quarter"].dt.strftime("%Y-%m-%d").tolist() == [
            "2025-03-31",
            "2025-06-30",
            "2025-09-30",
            "2025-12-31",
        ]

    def test_gdp_resolves_label_column_once_when_header_missing(self, caplog):
        """GDP's two melts share one resolved label column: exactly one
        column-fallback warning, not one per melt."""
        raw = pd.DataFrame([{"_id": 0, "Indicator": "Fallback GDP Label", "20261Q": "100.0"}])

        with caplog.at_level(logging.WARNING, logger=_MACRO_LOGGER):
            result = macro._transform_gdp(raw)

        assert result["gdp"].tolist() == [100.0]
        fallbacks = [r for r in caplog.records if "DataSeries" in r.getMessage()]
        series_fallbacks = [r for r in caplog.records if "not found" in r.getMessage()]
        assert len(fallbacks) == 1
        assert len(series_fallbacks) == 1


class TestStrictQuarterParsing:
    """Roadmap 13b regression fixture: the retired lenient parser turned
    malformed quarter headers like ``"2024Q"`` into year 202. The strict
    parser must return NaT instead, and the quarterly melt must drop those
    rows rather than crash."""

    @pytest.mark.parametrize(
        ("value", "description"),
        [
            ("2024Q", "missing quarter digit (formerly parsed to year 202)"),
            ("Q12024", "quarter first, year last"),
            ("2024Q5", "out-of-range quarter"),
            ("2024QQ", "double Q"),
            ("24Q1", "two-digit year"),
            ("2024", "bare year"),
            ("2026Apr", "monthly header leaked into a quarterly frame"),
            ("", "empty string"),
            ("junk", "free text"),
        ],
    )
    def test_malformed_quarters_parse_to_nat(self, value, description):
        result = macro._parse_datagov_quarter(pd.Series([value]))
        assert pd.isna(result.iloc[0]), description

    def test_both_supported_layouts_still_parse(self):
        result = macro._parse_datagov_quarter(pd.Series(["20261Q", "2026Q2", "2026-Q3"]))

        assert result.iloc[0] == pd.Timestamp("2026-03-31")
        assert result.iloc[1] == pd.Timestamp("2026-06-30")
        assert result.iloc[2] == pd.Timestamp("2026-09-30")

    def test_quarterly_melt_drops_malformed_quarters_without_crashing(self, caplog):
        """A '2024Q' column melts to a dropped row (NOT year 202); the
        well-formed columns next to it survive."""
        raw = pd.DataFrame(
            [
                {
                    "_id": 0,
                    "DataSeries": "Total Unemployment Rate",
                    "20261Q": "2.0",
                    "2024Q": "9.9",
                    "20262Q": "2.1",
                }
            ]
        )

        with caplog.at_level(logging.WARNING, logger=_MACRO_LOGGER):
            result = macro._melt_pivot_quarterly(
                raw, "Total Unemployment Rate", "unemployment_rate"
            )

        assert result["quarter"].dt.strftime("%Y-%m-%d").tolist() == [
            "2026-03-31",
            "2026-06-30",
        ]
        assert result["unemployment_rate"].tolist() == [2.0, 2.1]
        assert not (result["quarter"].dt.year == 202).any()

    def test_quarterly_melt_all_malformed_degrades_to_empty(self):
        raw = pd.DataFrame([{"_id": 0, "DataSeries": "Total Unemployment Rate", "2024Q": "9.9"}])

        result = macro._melt_pivot_quarterly(raw, "Total Unemployment Rate", "unemployment_rate")

        assert result.empty
        assert list(result.columns) == ["quarter", "unemployment_rate"]


class TestWageGrowthYearBoundary:
    """The `int()` boundary must translate bad source years, not hide them."""

    def test_non_finite_year_raises_dataset_fetch_error(self):
        # pd.to_numeric('inf') is finite-check-free: it survives dropna and
        # int(inf) raises OverflowError at the year-parsing boundary.
        raw = pd.DataFrame([{"DataSeries": "Overall Economy", "inf": "4.5"}])

        with pytest.raises(macro.DatasetFetchError, match="invalid wage-growth year"):
            macro._transform_wage_growth(raw)

    def test_source_worker_degrades_with_a_named_failure(self, tmp_path, monkeypatch):
        raw = pd.DataFrame([{"DataSeries": "Overall Economy", "inf": "4.5"}])
        monkeypatch.setattr(macro, "read_bronze_cache", lambda *a, **kw: None)
        monkeypatch.setattr(macro.datagovsg, "fetch_datagovsg_dataset", lambda *a, **kw: raw)
        source = next(s for s in macro._MACRO_SOURCES if s.key == "wage_growth")

        frame, failure = macro._load_macro_source(tmp_path, tmp_path / "external", source)

        assert frame.empty
        assert failure is not None
        assert failure.startswith("wage_growth: DatasetFetchError: invalid wage-growth year")
