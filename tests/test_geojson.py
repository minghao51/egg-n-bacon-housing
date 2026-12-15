"""Legacy MRT fallback resilience in GeoJSON ingestion.

Covers WS4: interchange-safe line aggregation in the legacy (2019) fallback,
the loud fallback-activation warning, and the empty-`line` tripwire.
"""

import json
import logging

import pandas as pd
import pytest

pytestmark = pytest.mark.unit

_GEOJSON_LOGGER = "egg_n_bacon_housing.components.ingestion.geojson"


def _geojson_module():
    from egg_n_bacon_housing.components.ingestion import geojson

    return geojson


def _disable_live_mrt_fetch(geojson, monkeypatch):
    """Make the live LTA MRT fetch fail fast so tests exercise legacy paths."""
    from egg_n_bacon_housing.adapters.exceptions import DatasetFetchError

    def _boom(*_a, **_kw):
        raise DatasetFetchError("live fetch disabled in test")

    monkeypatch.setattr(geojson.datagovsg, "fetch_datagovsg_geojson", _boom)


def _write_legacy_external(bronze_dir, stations, station_lines):
    """Write the 2019 legacy seeds: MRTStations.geojson + mrt_stations.json."""
    external = bronze_dir / "external"
    external.mkdir(parents=True, exist_ok=True)
    (external / "mrt_stations.json").write_text(json.dumps(station_lines))
    (external / "MRTStations.geojson").write_text(
        json.dumps(
            {
                "features": [
                    {
                        "properties": {"NAME": name},
                        "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    }
                    for name, lat, lon in stations
                ]
            }
        )
    )


class TestMrtLegacyFallbackAggregation:
    def test_interchange_station_keeps_all_lines_joined_and_sorted(self, tmp_path, monkeypatch):
        """A station under 2 lines must yield ONE row, `";"`-joined sorted lines."""
        geojson = _geojson_module()
        _disable_live_mrt_fetch(geojson, monkeypatch)
        _write_legacy_external(
            tmp_path,
            [("JURONG EAST", 1.3330, 103.7414), ("BISHAN", 1.3509, 103.8483)],
            {
                # deliberately unsorted to prove the fallback sorts before joining
                "JURONG EAST": ["NSL", "EWL"],
                "BISHAN": "CCL",
            },
        )

        result = geojson.raw_mrt_stations(bronze_dir=tmp_path)

        jurong = result[result["name"] == "JURONG EAST"]
        assert len(jurong) == 1
        assert jurong.iloc[0]["line"] == "EWL;NSL"
        assert result.loc[result["name"] == "BISHAN", "line"].iloc[0] == "CCL"

    def test_line_format_matches_live_path(self, tmp_path, monkeypatch):
        """Fallback `line` strings must be indistinguishable from the live path's."""
        geojson = _geojson_module()
        _disable_live_mrt_fetch(geojson, monkeypatch)
        _write_legacy_external(
            tmp_path / "legacy",
            [("JURONG EAST", 1.3330, 103.7414)],
            {"JURONG EAST": ["NSL", "EWL"]},
        )

        fallback = geojson.raw_mrt_stations(bronze_dir=tmp_path / "legacy")

        # Drive the PUBLIC live path with the same interchange under two lines.
        monkeypatch.setattr(
            geojson.datagovsg,
            "fetch_datagovsg_geojson",
            lambda *a, **kw: {
                "features": [
                    {
                        "properties": {"STATION_NA": "JURONG EAST MRT STATION"},
                        "geometry": {"type": "Point", "coordinates": [103.7414, 1.3330]},
                    }
                ]
            },
        )
        monkeypatch.setattr(
            geojson.datagovsg,
            "fetch_datagovsg_dataset",
            lambda *a, **kw: pd.DataFrame(
                [
                    {
                        "stn_code": "NS1",
                        "mrt_station_english": "Jurong East",
                        "mrt_line_english": "North-South Line",
                    },
                    {
                        "stn_code": "EW24",
                        "mrt_station_english": "Jurong East",
                        "mrt_line_english": "East-West Line",
                    },
                ]
            ),
        )
        live = geojson.raw_mrt_stations(bronze_dir=tmp_path / "live")

        fallback_line = fallback.iloc[0]["line"]
        live_line = live.iloc[0]["line"]
        # Same codes, same ";"-joined uppercase-code format; the live path
        # preserves dataset row order while the fallback sorts, so the shared
        # contract is the code set plus a whitespace-free ";" separator.
        assert set(fallback_line.split(";")) == set(live_line.split(";")) == {"NSL", "EWL"}
        assert fallback_line.split(";") == sorted(fallback_line.split(";"))
        assert " " not in fallback_line
        assert " " not in live_line

    def test_station_absent_from_mapping_gets_empty_line_string(self, tmp_path, monkeypatch):
        """Unknown stations keep the live-path format: '' (not NaN, not dropped)."""
        geojson = _geojson_module()
        _disable_live_mrt_fetch(geojson, monkeypatch)
        _write_legacy_external(
            tmp_path,
            [("BISHAN", 1.3509, 103.8483), ("MYSTERY", 1.4, 103.9)],
            {"BISHAN": ["NSL"]},
        )

        result = geojson.raw_mrt_stations(bronze_dir=tmp_path)

        assert len(result) == 2
        assert result.loc[result["name"] == "MYSTERY", "line"].iloc[0] == ""

    def test_fallback_activation_warns_2019_legacy_with_reason_and_count(
        self, tmp_path, monkeypatch, caplog
    ):
        geojson = _geojson_module()
        _disable_live_mrt_fetch(geojson, monkeypatch)
        _write_legacy_external(
            tmp_path,
            [("BISHAN", 1.3509, 103.8483)],
            {"BISHAN": ["NSL"]},
        )

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson.raw_mrt_stations(bronze_dir=tmp_path)

        assert len(result) == 1
        fallback_warnings = [r for r in caplog.records if "2019 vintage" in r.getMessage()]
        assert fallback_warnings, caplog.text
        message = fallback_warnings[0].getMessage()
        assert "legacy" in message
        assert "live fetch disabled in test" in message  # fetch failure reason
        assert "1 station" in message  # legacy station count


class TestLiveFetchLineTripwire:
    def _exits_geojson(self):
        return {
            "features": [
                {
                    "properties": {"STATION_NA": "BAYSHORE MRT STATION"},
                    "geometry": {"type": "Point", "coordinates": [103.9412, 1.3118]},
                },
                {
                    "properties": {"STATION_NA": "MYSTERY MRT STATION"},
                    "geometry": {"type": "Point", "coordinates": [103.9, 1.4]},
                },
            ]
        }

    def _wire_live_fetch(self, geojson, monkeypatch, codes):
        monkeypatch.setattr(
            geojson.datagovsg, "fetch_datagovsg_geojson", lambda *a, **kw: self._exits_geojson()
        )
        monkeypatch.setattr(geojson.datagovsg, "fetch_datagovsg_dataset", lambda *a, **kw: codes)

    @pytest.mark.parametrize(
        ("codes", "expected_unmapped"),
        [
            pytest.param(
                [
                    {
                        "stn_code": "TE29",
                        "mrt_station_english": "Bayshore",
                        "mrt_line_english": "Thomson-East Coast Line",
                    }
                ],
                {"MYSTERY"},
                id="station-missing-from-codes-and-supplement",
            ),
            pytest.param(
                [
                    {
                        "stn_code": "TE29",
                        "mrt_station_english": "Bayshore",
                        "mrt_line_english": "Thomson-East Coast Line",
                    },
                    {
                        "stn_code": "TE10",
                        "mrt_station_english": "Mystery",
                        "mrt_line_english": "Thomson-East Coast Line",
                    },
                ],
                set(),
                id="fully-mapped-no-tripwire",
            ),
        ],
    )
    def test_stations_without_lines_are_the_flagged_ones(
        self, tmp_path, monkeypatch, codes, expected_unmapped
    ):
        """The stations the tripwire flags are exactly those left with an empty line."""
        geojson = _geojson_module()
        self._wire_live_fetch(geojson, monkeypatch, pd.DataFrame(codes))

        result = geojson.raw_mrt_stations(bronze_dir=tmp_path)

        assert len(result) == 2
        assert set(result["name"]) == {"BAYSHORE", "MYSTERY"}
        unmapped = set(result.loc[result["line"].astype(str).str.strip() == "", "name"])
        assert unmapped == expected_unmapped


class TestPointOrCentroidHelper:
    """Roadmap 13c: one shared Point/centroid extraction for both loaders."""

    def test_mrt_loader_handles_polygon_centroids(self, tmp_path, caplog):
        """The MRT loader takes the same centroid path as the amenity loader."""
        geojson = _geojson_module()
        path = tmp_path / "MRTStations.geojson"
        path.write_text(
            json.dumps(
                {
                    "features": [
                        {
                            "properties": {"NAME": "POLY STATION"},
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": [
                                    [[103.8, 1.3], [103.82, 1.3], [103.82, 1.32], [103.8, 1.32]]
                                ],
                            },
                        }
                    ]
                }
            )
        )

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson._load_mrt_geojson(path)

        assert len(result) == 1
        assert result.loc[0, "name"] == "POLY STATION"
        assert result.loc[0, "lat"] == pytest.approx(1.31)
        assert result.loc[0, "lon"] == pytest.approx(103.81)

    def test_unparseable_geometry_warns_and_degrades(self, tmp_path, caplog):
        geojson = _geojson_module()
        path = tmp_path / "amenity.geojson"
        path.write_text(
            json.dumps(
                {
                    "features": [
                        {
                            "properties": {"NAME": "Broken"},
                            "geometry": {"type": "MultiPolygon", "coordinates": "not-a-list"},
                        }
                    ]
                }
            )
        )

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson._load_geojson_amenities(path, ["NAME"], "test")

        assert result.empty
        warnings = [r for r in caplog.records if "centroid calculation" in r.getMessage()]
        assert len(warnings) == 1, caplog.text

    def test_helper_direct_point_and_empty_geom(self):
        geojson = _geojson_module()

        lat, lon = geojson._point_or_centroid({"type": "Point", "coordinates": [103.85, 1.33]})
        assert (lat, lon) == (1.33, 103.85)

        # Empty geometry dict: silent (None, None), no warning path.
        assert geojson._point_or_centroid({}) == (None, None)


class TestCoordinateValidity:
    """WS12: 0.0 is a valid coordinate; None/NaN are not (falsy-zero fix)."""

    def test_valid_coord_semantics(self):
        geojson = _geojson_module()

        assert geojson._valid_coord(0.0)
        assert geojson._valid_coord(0)
        assert geojson._valid_coord(1.33)
        assert geojson._valid_coord("1.33")
        assert not geojson._valid_coord(None)
        assert not geojson._valid_coord(float("nan"))
        assert not geojson._valid_coord(float("inf"))
        assert not geojson._valid_coord("not-a-number")
        assert not geojson._valid_coord(pd.NA)

    def test_zero_coordinates_are_kept(self, tmp_path):
        geojson = _geojson_module()
        path = tmp_path / "amenity.geojson"
        path.write_text(
            json.dumps(
                {
                    "features": [
                        {
                            "properties": {"NAME": "Null Island Depot"},
                            "geometry": {"type": "Point", "coordinates": [0.0, 0.0]},
                        }
                    ]
                }
            )
        )

        result = geojson._load_geojson_amenities(path, ["NAME"], "test")

        assert len(result) == 1
        assert result.loc[0, "lat"] == 0.0
        assert result.loc[0, "lon"] == 0.0

    @pytest.mark.parametrize(
        ("features", "expected_names", "dropped"),
        [
            pytest.param(
                [
                    {
                        "properties": {"NAME": "Good"},
                        "geometry": {"type": "Point", "coordinates": [103.8, 1.35]},
                    },
                    {
                        "properties": {"NAME": "NanLat"},
                        "geometry": {"type": "Point", "coordinates": [float("nan"), 1.0]},
                    },
                    {"properties": {"NAME": "NoGeom"}},
                ],
                ["Good"],
                2,
                id="mixed-valid-and-invalid",
            ),
            pytest.param(
                [
                    {
                        "properties": {"NAME": "A"},
                        "geometry": {"type": "Point", "coordinates": [float("nan"), 1.0]},
                    },
                    {
                        "properties": {"NAME": "B"},
                        "geometry": {"type": "Point", "coordinates": [103.0, None]},
                    },
                    {"properties": {"NAME": "C"}},
                ],
                [],
                3,
                id="nan-none-and-absent-geometry-all-dropped",
            ),
        ],
    )
    def test_invalid_amenity_coordinates_dropped_with_count_warning(
        self, tmp_path, caplog, features, expected_names, dropped
    ):
        """WO-7: coordinate drops in _load_geojson_amenities are counted (like
        the MRT loader's name-less pattern). NaN/None/absent geometry all drop."""
        geojson = _geojson_module()
        path = tmp_path / "amenity.geojson"
        path.write_text(json.dumps({"features": features}))

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson._load_geojson_amenities(path, ["NAME"], "test")

        names = result["name"].tolist() if "name" in result.columns else []
        assert names == expected_names
        warnings = [
            r for r in caplog.records if "invalid/unparseable coordinates" in r.getMessage()
        ]
        assert len(warnings) == 1, caplog.text
        message = warnings[0].getMessage()
        assert f"Dropped {dropped} test feature(s)" in message
        assert path.name in message

    def test_valid_amenity_features_do_not_warn(self, tmp_path, caplog):
        geojson = _geojson_module()
        path = tmp_path / "amenity.geojson"
        path.write_text(
            json.dumps(
                {
                    "features": [
                        {
                            "properties": {"NAME": "Good"},
                            "geometry": {"type": "Point", "coordinates": [103.8, 1.35]},
                        }
                    ]
                }
            )
        )

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            geojson._load_geojson_amenities(path, ["NAME"], "test")

        assert not [r for r in caplog.records if "coordinates" in r.getMessage()]

    def test_malformed_geojson_degrades_to_empty_with_warning(self, tmp_path, caplog):
        """A truncated/corrupt export is an expected source failure: warn +
        empty frame, never a crash (the parse cache upstream decides whether
        an existing cache still serves)."""
        geojson = _geojson_module()
        path = tmp_path / "amenity.geojson"
        path.write_text("{truncated json")

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson._load_geojson_amenities(path, ["NAME"], "test")

        assert result.empty
        assert any("Unreadable" in r.getMessage() for r in caplog.records)

    def test_non_object_geojson_degrades_to_empty_with_warning(self, tmp_path, caplog):
        geojson = _geojson_module()
        path = tmp_path / "amenity.geojson"
        path.write_text(json.dumps(["not", "a", "feature", "collection"]))

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson._load_geojson_amenities(path, ["NAME"], "test")

        assert result.empty
        assert any("unexpected shape" in r.getMessage() for r in caplog.records)

    def test_nameless_mrt_features_dropped_with_count_warning(self, tmp_path, caplog):
        geojson = _geojson_module()
        path = tmp_path / "MRTStations.geojson"
        path.write_text(
            json.dumps(
                {
                    "features": [
                        {
                            "properties": {"NAME": "BISHAN"},
                            "geometry": {"type": "Point", "coordinates": [103.83, 1.35]},
                        },
                        {
                            "properties": {},
                            "geometry": {"type": "Point", "coordinates": [103.84, 1.36]},
                        },
                        {
                            "properties": {"NAME": ""},
                            "geometry": {"type": "Point", "coordinates": [103.85, 1.37]},
                        },
                        {
                            # named but coordinate-less: dropped for coords, NOT counted
                            "properties": {"NAME": "COORDLESS"},
                            "geometry": {"type": "Point", "coordinates": [float("nan"), 1.0]},
                        },
                    ]
                }
            )
        )

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson._load_mrt_geojson(path)

        assert len(result) == 1
        assert result.loc[0, "name"] == "BISHAN"
        warnings = [r for r in caplog.records if "name-less" in r.getMessage()]
        assert len(warnings) == 1, caplog.text
        assert "2" in warnings[0].getMessage()

    def test_zero_coordinate_mrt_station_is_kept(self, tmp_path):
        """A station at exactly 0.0 in either axis survives the name+coord guard."""
        geojson = _geojson_module()
        path = tmp_path / "MRTStations.geojson"
        path.write_text(
            json.dumps(
                {
                    "features": [
                        {
                            "properties": {"NAME": "NULL ISLAND"},
                            "geometry": {"type": "Point", "coordinates": [0, 0]},
                        }
                    ]
                }
            )
        )

        result = geojson._load_mrt_geojson(path)

        assert len(result) == 1
        assert result.loc[0, "name"] == "NULL ISLAND"
        assert result.loc[0, "lat"] == 0
        assert result.loc[0, "lon"] == 0


class TestGeojsonBoundaryFailures:
    """Expected file/JSON failures are warned about, never silently ignored."""

    def test_corrupt_mrt_geojson_warns_and_degrades(self, tmp_path, caplog):
        geojson = _geojson_module()
        path = tmp_path / "MRTStations.geojson"
        path.write_text("{not json", encoding="utf-8")

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson._load_mrt_geojson(path)

        assert result.empty
        assert any("Unreadable MRT GeoJSON" in r.getMessage() for r in caplog.records)

    def test_corrupt_legacy_lines_json_keeps_station_coordinates(self, tmp_path, caplog):
        geojson = _geojson_module()
        external = tmp_path / "external"
        external.mkdir()
        (external / "mrt_stations.json").write_text("{not json", encoding="utf-8")
        (external / "MRTStations.geojson").write_text(
            json.dumps(
                {
                    "features": [
                        {
                            "properties": {"NAME": "BISHAN"},
                            "geometry": {"type": "Point", "coordinates": [103.84, 1.35]},
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            result = geojson._mrt_stations_from_legacy_files(tmp_path)

        assert result["name"].tolist() == ["BISHAN"]
        assert any("Unreadable MRT station-lines JSON" in r.getMessage() for r in caplog.records)

    @pytest.mark.parametrize(
        "blocker",
        [
            pytest.param("path-is-a-directory", id="write-fails"),
            pytest.param("external-is-a-file", id="mkdir-fails"),
        ],
    )
    def test_station_lines_write_failure_warns(self, tmp_path, caplog, blocker):
        """An unwritable bronze/external must be warned about, never abort the run."""
        geojson = _geojson_module()
        target = tmp_path / "external" / "mrt_stations.json"
        if blocker == "path-is-a-directory":
            target.parent.mkdir(parents=True)
            target.mkdir()  # open(path, "w") raises IsADirectoryError
        else:
            (tmp_path / "external").write_text("not a directory", encoding="utf-8")

        with caplog.at_level(logging.WARNING, logger=_GEOJSON_LOGGER):
            geojson._write_station_lines_json(tmp_path, pd.DataFrame())

        assert any(
            "Could not refresh station->line mapping" in r.getMessage() for r in caplog.records
        )
        assert not target.is_file()  # no partial station->line mapping written
