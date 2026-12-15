"""Tests for utils/geo.py — the shared haversine implementation.

Roadmap item 13a: the scalar ``haversine_distance`` and the vectorized
``haversine_metres`` must stay numerically identical — the vectorized path is
the single implementation and the scalar is a thin wrapper.
"""

import math

import numpy as np
import pytest

from egg_n_bacon_housing.utils.geo import haversine_distance, haversine_metres

pytestmark = pytest.mark.unit

# Singapore-ish reference pair (Marina Bay Sands -> Changi Airport): the
# great-circle distance is ~16.9 km; tolerance is loose because the exact
# figure depends on the earth-radius convention.
_MBS = (1.2834, 103.8607)
_CHANGI = (1.3644, 103.9915)


def _spherical_law_of_cosines(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Independent oracle: spherical law of cosines on a 6371km sphere.

    Deliberately a different formula from the haversine under test so the
    comparison cannot succeed just because both sides call the same function.
    """
    p1, l1, p2, l2 = (math.radians(v) for v in (lat1, lon1, lat2, lon2))
    cos_c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(l2 - l1)
    return 6_371_000 * math.acos(max(-1.0, min(1.0, cos_c)))


class TestHaversineMetres:
    def test_known_distance_is_in_the_right_range(self):
        dist = haversine_metres(*_MBS, *_CHANGI)
        assert 15_000 < float(dist) < 19_000

    @pytest.mark.parametrize(
        "point",
        [
            pytest.param((1.3521, 103.8198), id="singapore"),
            pytest.param((1.2, 103.6), id="sg-grid-corner"),
            pytest.param((0.0, 0.0), id="null-island"),
            pytest.param((90.0, 0.0), id="north-pole"),
            pytest.param((-90.0, 0.0), id="south-pole"),
        ],
    )
    def test_identical_points_are_zero(self, point):
        dist = haversine_metres(*point, *point)
        assert float(dist) == pytest.approx(0.0, abs=1.0)
        # Never negative, even for a point against itself.
        assert float(dist) >= 0.0

    @pytest.mark.parametrize(
        "coords",
        [
            pytest.param((0.0, 0.0, 0.0, 180.0), id="float-antipodal"),
            pytest.param((0, 0, 0, 180), id="int-antipodal"),
        ],
    )
    def test_antipodal_half_circumference(self, coords):
        dist = haversine_metres(*coords)
        # Half circumference of a 6371km sphere.
        assert float(dist) == pytest.approx(np.pi * 6_371_000, rel=1e-9)

    def test_vectorized_matches_elementwise_scalars(self):
        # Rows are per-element (MBS, some point south-east, some point north).
        rows = [
            (1.30, 103.85, 1.31, 103.84),
            (1.35, 103.82, 1.40, 103.99),
            (1.44, 103.77, 1.25, 103.82),
        ]
        lats1 = np.array([r[0] for r in rows])
        lons1 = np.array([r[1] for r in rows])
        lats2 = np.array([r[2] for r in rows])
        lons2 = np.array([r[3] for r in rows])

        result = haversine_metres(lats1, lons1, lats2, lons2)

        # Element-wise result, not a scalar or a broadcast of one value.
        assert isinstance(result, np.ndarray)
        assert result.shape == (3,)
        assert len(set(result.tolist())) == 3
        for i, (la1, lo1, la2, lo2) in enumerate(rows):
            expected = _spherical_law_of_cosines(la1, lo1, la2, lo2)
            assert result[i] == pytest.approx(expected, rel=1e-6)

        # Plain python lists are coerced to the same element-wise ndarray.
        as_lists = haversine_metres(list(lats1), list(lons1), list(lats2), list(lons2))
        assert as_lists.shape == (3,)
        np.testing.assert_allclose(as_lists, result, rtol=1e-12)


class TestHaversineDistanceScalarWrapper:
    @pytest.mark.parametrize(
        "coords",
        [
            pytest.param((*_MBS, *_CHANGI), id="mbs-changi"),
            pytest.param((1.30, 103.85, 1.44, 103.77), id="sg-south-to-north"),
            pytest.param((0.0, 0.0, 0.0, 180.0), id="antipodal-equator"),
            pytest.param((-90.0, 0.0, 90.0, 0.0), id="pole-to-pole"),
            pytest.param((-60.0, 179.9, 75.0, -40.0), id="cross-antimeridian"),
        ],
    )
    def test_symmetry(self, coords):
        """Swapping the argument pair must not change the distance, and no pair
        (including globe-spanning ones) may come back negative."""
        lat1, lon1, lat2, lon2 = coords
        forward = haversine_distance(lat1, lon1, lat2, lon2)
        backward = haversine_distance(lat2, lon2, lat1, lon1)
        assert forward == pytest.approx(backward, abs=0.1)
        assert forward >= 0.0

    def test_returns_python_float(self):
        assert isinstance(haversine_distance(1.3, 103.8, 1.31, 103.81), float)
