"""Property-based tests using hypothesis."""

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from egg_n_bacon_housing.utils.geo import haversine_distance

pytestmark = pytest.mark.unit


sg_lat = st.floats(min_value=1.2, max_value=1.5, allow_nan=False, allow_infinity=False)
sg_lon = st.floats(min_value=103.6, max_value=104.1, allow_nan=False, allow_infinity=False)


class TestHaversineProperties:
    @given(
        lat1=sg_lat,
        lon1=sg_lon,
        lat2=sg_lat,
        lon2=sg_lon,
        lat3=sg_lat,
        lon3=sg_lon,
    )
    @settings(max_examples=30)
    def test_triangle_inequality(self, lat1, lon1, lat2, lon2, lat3, lon3):
        d12 = haversine_distance(lat1, lon1, lat2, lon2)
        d13 = haversine_distance(lat1, lon1, lat3, lon3)
        d23 = haversine_distance(lat2, lon2, lat3, lon3)
        assert d12 <= d13 + d23 + 1.0


class TestValidationPreservesColumns:
    @pytest.mark.parametrize(
        ("price", "lat", "lon", "property_type"),
        [
            pytest.param(1.0, -90.0, -180.0, "hdb", id="lower-bounds"),
            pytest.param(500_000.0, 1.35, 103.82, "hdb", id="typical-hdb"),
            pytest.param(100_000_000.0, 90.0, 180.0, "condo", id="upper-bounds"),
        ],
    )
    def test_validate_schema_preserves_extra_columns(self, price, lat, lon, property_type):
        from egg_n_bacon_housing.schemas.clean_models import HCleanTransactionBase
        from egg_n_bacon_housing.utils.validation import validate_schema

        df = pd.DataFrame(
            [
                {
                    "transaction_date": "2024-01-15",
                    "price": price,
                    "lat": lat,
                    "lon": lon,
                    "property_type": property_type,
                    "enriched_col": "should_survive",
                    "another_extra": 42,
                }
            ]
        )

        valid_df, quarantine_df = validate_schema(df, HCleanTransactionBase, "test")

        assert quarantine_df.empty
        assert not valid_df.empty
        assert "enriched_col" in valid_df.columns
        assert "another_extra" in valid_df.columns
        assert valid_df.iloc[0]["enriched_col"] == "should_survive"
        assert valid_df.iloc[0]["another_extra"] == 42
