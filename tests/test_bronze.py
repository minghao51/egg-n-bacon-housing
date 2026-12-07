"""Tests for bronze layer management (seeding + invalidation + fetch metadata)."""

import json
import logging
import re
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from egg_n_bacon_housing.config import Settings
from egg_n_bacon_housing.utils.bronze import (
    EXPECTED_EXTERNAL_FILES,
    EXTERNAL_FILE_CONSUMERS,
    FUTURE_FETCH_SKEW_DAYS,
    FUTURE_FETCHED_AT,
    MANIFEST_FILENAME,
    NO_MANIFEST_ENTRY,
    STALE_WARN_DAYS,
    UNREADABLE_FETCHED_AT,
    bronze_staleness,
    clear_bronze,
    manifest_age_days,
    manifest_fetch_age,
    record_bronze_fetch,
    refresh_all,
    refresh_bronze,
    seed_bronze_external,
    warn_if_stale,
)

pytestmark = pytest.mark.unit


class TestSeedBronzeExternal:
    """Test seeding of bronze/external static reference files."""

    def test_seeds_from_manual_dir(self, tmp_path):
        bronze_dir = tmp_path / "pipeline" / "01_bronze"
        manual = tmp_path / "manual" / "csv" / "datagov"
        manual.mkdir(parents=True)
        (manual / "BusStops.geojson").write_text('{"type": "FeatureCollection"}')

        missing = seed_bronze_external(bronze_dir, tmp_path)

        assert (bronze_dir / "external" / "BusStops.geojson").is_file()
        assert "BusStops.geojson" not in missing

    def test_prefers_manual_over_raw(self, tmp_path):
        bronze_dir = tmp_path / "pipeline" / "01_bronze"
        manual = tmp_path / "manual" / "csv" / "datagov"
        raw = tmp_path / "raw" / "external" / "datagov"
        manual.mkdir(parents=True)
        raw.mkdir(parents=True)
        (manual / "MRTStations.geojson").write_text('{"source": "manual"}')
        (raw / "MRTStations.geojson").write_text('{"source": "raw"}')

        seed_bronze_external(bronze_dir, tmp_path)

        content = (bronze_dir / "external" / "MRTStations.geojson").read_text()
        assert "manual" in content

    def test_does_not_overwrite_existing_bronze_files(self, tmp_path):
        bronze_dir = tmp_path / "pipeline" / "01_bronze"
        external = bronze_dir / "external"
        external.mkdir(parents=True)
        (external / "sora_rates.parquet").write_bytes(b"existing")

        raw = tmp_path / "raw" / "macro"
        raw.mkdir(parents=True)
        pd.DataFrame([{"rate": 1.0}]).to_parquet(raw / "sora_rates.parquet", index=False)

        seed_bronze_external(bronze_dir, tmp_path)

        assert (external / "sora_rates.parquet").read_bytes() == b"existing"

    def test_reports_missing_files(self, tmp_path):
        bronze_dir = tmp_path / "pipeline" / "01_bronze"

        missing = seed_bronze_external(bronze_dir, tmp_path)

        assert set(missing) == set(EXPECTED_EXTERNAL_FILES)

    def test_seeds_sora_from_raw_macro(self, tmp_path):
        bronze_dir = tmp_path / "pipeline" / "01_bronze"
        raw = tmp_path / "raw" / "macro"
        raw.mkdir(parents=True)
        pd.DataFrame([{"rate": 1.0}]).to_parquet(raw / "sora_rates.parquet", index=False)

        missing = seed_bronze_external(bronze_dir, tmp_path)

        assert (bronze_dir / "external" / "sora_rates.parquet").is_file()
        assert "sora_rates.parquet" not in missing


class TestClearBronze:
    """Test bronze parquet invalidation."""

    def test_clears_all_parquets(self, tmp_path):
        bronze_dir = tmp_path / "01_bronze"
        (bronze_dir / "external").mkdir(parents=True)
        (bronze_dir / "raw_a.parquet").touch()
        (bronze_dir / "raw_b.parquet").touch()
        (bronze_dir / "external" / "cpi.parquet").touch()

        removed = clear_bronze(bronze_dir)

        assert len(removed) == 3
        assert not list(bronze_dir.rglob("*.parquet"))

    def test_clears_by_stem_pattern(self, tmp_path):
        bronze_dir = tmp_path / "01_bronze"
        bronze_dir.mkdir(parents=True)
        (bronze_dir / "raw_hdb_resale.parquet").touch()
        (bronze_dir / "raw_condo_transactions.parquet").touch()

        removed = clear_bronze(bronze_dir, pattern="raw_hdb_*")

        assert [p.name for p in removed] == ["raw_hdb_resale.parquet"]
        assert (bronze_dir / "raw_condo_transactions.parquet").exists()

    def test_clears_external_subdir_pattern(self, tmp_path):
        bronze_dir = tmp_path / "01_bronze"
        (bronze_dir / "external").mkdir(parents=True)
        (bronze_dir / "raw_a.parquet").touch()
        (bronze_dir / "external" / "cpi.parquet").touch()

        removed = clear_bronze(bronze_dir, pattern="external/*")

        assert [p.name for p in removed] == ["cpi.parquet"]
        assert (bronze_dir / "raw_a.parquet").exists()

    def test_no_match_returns_empty(self, tmp_path):
        bronze_dir = tmp_path / "01_bronze"
        bronze_dir.mkdir(parents=True)

        assert clear_bronze(bronze_dir, pattern="nope") == []


class TestRefreshAll:
    """Test full cache invalidation across layers."""

    def test_clears_bronze_hamilton_and_api_cache(self, tmp_path):
        settings = Settings(data_path=str(tmp_path))

        bronze_dir = tmp_path / "pipeline" / "01_bronze"
        bronze_dir.mkdir(parents=True)
        (bronze_dir / "raw_a.parquet").touch()
        hamilton_cache = tmp_path / "cache" / "hamilton"
        hamilton_cache.mkdir(parents=True)
        (hamilton_cache / "entry.bin").touch()
        api_cache = tmp_path / "cache"
        api_cache.mkdir(exist_ok=True)
        (api_cache / "stale.json").write_text("{}")

        removed = refresh_all(settings)

        assert len(removed) == 1
        assert not list(bronze_dir.rglob("*.parquet"))
        assert not hamilton_cache.exists()
        assert list(api_cache.glob("*")) == []


class TestTargetedRefresh:
    def test_clears_matching_bronze_and_hamilton_but_keeps_api_cache(self, tmp_path):
        settings = Settings(data_path=str(tmp_path))
        bronze_dir = settings.bronze_dir
        bronze_dir.mkdir(parents=True)
        target = bronze_dir / "raw_condo_transactions.parquet"
        retained = bronze_dir / "raw_hdb_resale.parquet"
        target.touch()
        retained.touch()
        hamilton_cache = settings.data_dir / "cache" / "hamilton"
        hamilton_cache.mkdir(parents=True)
        (hamilton_cache / "cache.db").touch()
        api_entry = settings.data_dir / "cache" / "api-entry.json"
        api_entry.parent.mkdir(exist_ok=True)
        api_entry.write_text("{}")

        removed = refresh_bronze(settings, "raw_condo_transactions")

        assert removed == [target]
        assert not target.exists()
        assert retained.exists()
        assert not hamilton_cache.exists()
        assert api_entry.exists()

    def test_failing_hamilton_cache_cleanup_does_not_abort_refresh(
        self, tmp_path, caplog, monkeypatch
    ):
        settings = Settings(data_path=str(tmp_path))
        bronze_dir = settings.bronze_dir
        bronze_dir.mkdir(parents=True)
        target = bronze_dir / "raw_demo.parquet"
        target.touch()
        hamilton_cache = settings.data_dir / "cache" / "hamilton"
        hamilton_cache.mkdir(parents=True)

        def fail_rmtree(_path: Path) -> None:
            raise OSError("permission denied")

        monkeypatch.setattr("egg_n_bacon_housing.utils.bronze.shutil.rmtree", fail_rmtree)

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            removed = refresh_bronze(settings, "raw_demo")

        assert removed == [target]
        assert not target.exists()
        assert hamilton_cache.exists()
        assert "Could not clear Hamilton DAG cache" in caplog.text


def _read_manifest(bronze_dir: Path) -> dict:
    return json.loads((bronze_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))


def _write_manifest(bronze_dir: Path, manifest: dict) -> None:
    bronze_dir.mkdir(parents=True, exist_ok=True)
    (bronze_dir / MANIFEST_FILENAME).write_text(json.dumps(manifest), encoding="utf-8")


class TestBronzeCacheHelpers:
    """The single bronze cache I/O choke point used by every ingestion node."""

    def test_round_trip(self, tmp_path):
        from egg_n_bacon_housing.utils.bronze import read_bronze_cache, write_bronze_cache

        df = pd.DataFrame([{"a": 1}, {"a": 2}])

        assert write_bronze_cache(tmp_path, df, "raw_demo", "datagov_api") is True

        cached = read_bronze_cache(tmp_path, "raw_demo")
        assert cached is not None
        pd.testing.assert_frame_equal(cached, df)

    def test_read_missing_cache_returns_none(self, tmp_path):
        from egg_n_bacon_housing.utils.bronze import read_bronze_cache

        assert read_bronze_cache(tmp_path, "raw_absent") is None

    def test_empty_frame_refused_no_file_no_manifest(self, tmp_path):
        from egg_n_bacon_housing.utils.bronze import read_bronze_cache, write_bronze_cache

        assert write_bronze_cache(tmp_path, pd.DataFrame(), "raw_demo", "datagov_api") is False

        assert not (tmp_path / "raw_demo.parquet").exists()
        assert read_bronze_cache(tmp_path, "raw_demo") is None
        assert not (tmp_path / MANIFEST_FILENAME).exists()

    def test_allow_empty_writes_zero_row_file_and_records(self, tmp_path):
        from egg_n_bacon_housing.utils.bronze import read_bronze_cache, write_bronze_cache

        df = pd.DataFrame({"a": pd.Series([], dtype="int64")})

        assert write_bronze_cache(tmp_path, df, "raw_demo", "datagov_api", allow_empty=True)

        cached = read_bronze_cache(tmp_path, "raw_demo")
        assert cached is not None
        assert len(cached) == 0
        assert _read_manifest(tmp_path)["raw_demo"]["rows"] == 0

    def test_write_records_manifest_entry(self, tmp_path):
        from egg_n_bacon_housing.utils.bronze import write_bronze_cache

        write_bronze_cache(tmp_path, pd.DataFrame([{"a": 1}]), "raw_demo", "ura_api+manual_csv")

        entry = _read_manifest(tmp_path)["raw_demo"]
        assert entry["source"] == "ura_api+manual_csv"
        assert entry["rows"] == 1
        assert datetime.fromisoformat(entry["fetched_at"]).tzinfo is not None

    def test_rows_override_preserves_nonstandard_manifest_semantics(self, tmp_path):
        """e.g. geocode writes record geocoded-coordinate counts, not len(df)."""
        from egg_n_bacon_housing.utils.bronze import write_bronze_cache

        df = pd.DataFrame([{"lat": 1.3}, {"lat": None}])

        write_bronze_cache(tmp_path, df, "raw_geo", "onemap_geocode", rows=1)

        assert _read_manifest(tmp_path)["raw_geo"]["rows"] == 1

    def test_subdir_external_filename_contract(self, tmp_path):
        """Macro-style caches live under external/ keyed by full filename."""
        from egg_n_bacon_housing.utils.bronze import read_bronze_cache, write_bronze_cache

        df = pd.DataFrame([{"date": "2026-01-01", "cpi": 101.0}])

        assert write_bronze_cache(tmp_path, df, "cpi.parquet", "datagov_api", subdir="external")

        assert (tmp_path / "external" / "cpi.parquet").exists()
        assert _read_manifest(tmp_path)["cpi.parquet"]["rows"] == 1
        cached = read_bronze_cache(tmp_path, "cpi.parquet", subdir="external")
        assert cached is not None
        pd.testing.assert_frame_equal(cached, df)

    def test_atomic_write_leaves_no_tmp_file(self, tmp_path):
        from egg_n_bacon_housing.utils.bronze import write_bronze_cache

        write_bronze_cache(tmp_path, pd.DataFrame([{"a": 1}]), "raw_demo", "datagov_api")

        assert list(tmp_path.rglob("*.tmp")) == []


class TestConcurrentBronzeWrites:
    """Overlapping writers of one bronze key must not share a temp path.

    ``_MANIFEST_LOCK`` is process-local, so ``main.py`` and
    ``scripts/40_refresh_rolling.py`` (or two threads) can write the same
    bronze key at once. A fixed ``<name>.tmp`` let the second writer consume
    the first writer's temp file, so one of the two ``os.replace`` calls
    published a truncated parquet or failed outright.
    """

    def test_atomic_tmp_path_is_unique_per_writer(self, tmp_path):
        from egg_n_bacon_housing.utils.bronze import _atomic_tmp_path

        target = tmp_path / "raw_demo.parquet"
        names: list[str] = []
        lock = threading.Lock()

        def record() -> None:
            path = _atomic_tmp_path(target)
            with lock:
                names.append(path.name)

        threads = [threading.Thread(target=record) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        assert len(names) == 8
        assert len(set(names)) == 8  # no shared temp path
        assert all(name.startswith("raw_demo.parquet.") and name.endswith(".tmp") for name in names)
        assert all((tmp_path / name).parent == tmp_path for name in names)

    def test_two_writers_same_key_cannot_collide(self, tmp_path, monkeypatch):
        from egg_n_bacon_housing.utils.bronze import read_bronze_cache, write_bronze_cache

        tmp_paths: list[Path] = []
        tmp_paths_lock = threading.Lock()
        both_inside_write = threading.Barrier(2, timeout=30)
        real_to_parquet = pd.DataFrame.to_parquet

        def overlapping_to_parquet(self, path, *args, **kwargs):
            # Hold both writers inside their write so a shared temp path would
            # be observable before either publishes it.
            with tmp_paths_lock:
                tmp_paths.append(Path(path))
            both_inside_write.wait()
            return real_to_parquet(self, path, *args, **kwargs)

        monkeypatch.setattr(pd.DataFrame, "to_parquet", overlapping_to_parquet)

        errors: list[BaseException] = []

        def write(value: int) -> None:
            try:
                write_bronze_cache(
                    tmp_path, pd.DataFrame([{"a": value}]), "raw_demo", "datagov_api"
                )
            except BaseException as exc:
                # Collected, not swallowed: asserted empty below.
                errors.append(exc)

        threads = [threading.Thread(target=write, args=(value,)) for value in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert errors == []
        assert len(tmp_paths) == 2
        assert len(set(tmp_paths)) == 2  # two distinct temp files, not one shared
        cached = read_bronze_cache(tmp_path, "raw_demo")
        assert cached is not None
        assert len(cached) == 1  # a complete parquet, from one of the two writers
        assert list(tmp_path.rglob("*.tmp")) == []


class TestRecordBronzeFetch:
    """The bronze manifest upsert used at every fetch-and-write point."""

    def test_creates_manifest_with_entry(self, tmp_path):
        record_bronze_fetch(tmp_path, "raw_condo_transactions", "ura_api+manual_csv", 42)

        manifest = _read_manifest(tmp_path)
        assert set(manifest) == {"raw_condo_transactions"}
        entry = manifest["raw_condo_transactions"]
        assert entry["source"] == "ura_api+manual_csv"
        assert entry["rows"] == 42
        fetched_at = datetime.fromisoformat(entry["fetched_at"])
        assert fetched_at.tzinfo is not None  # ISO-8601 UTC
        assert abs(fetched_at - datetime.now(UTC)) < timedelta(minutes=1)

    def test_second_record_upserts_and_preserves_other_entries(self, tmp_path):
        record_bronze_fetch(tmp_path, "raw_hdb_resale", "datagov_api", 10)
        record_bronze_fetch(tmp_path, "cpi.parquet", "datagov_api", 5)

        record_bronze_fetch(tmp_path, "raw_hdb_resale", "datagov_api+manual_csv", 99)

        manifest = _read_manifest(tmp_path)
        assert set(manifest) == {"raw_hdb_resale", "cpi.parquet"}
        assert manifest["raw_hdb_resale"]["rows"] == 99
        assert manifest["raw_hdb_resale"]["source"] == "datagov_api+manual_csv"
        assert manifest["cpi.parquet"]["rows"] == 5  # untouched

    def test_tolerates_corrupt_manifest(self, tmp_path, caplog):
        (tmp_path / MANIFEST_FILENAME).write_text("{not json", encoding="utf-8")

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            record_bronze_fetch(tmp_path, "raw_condo_transactions", "ura_api", 1)

        assert "Unreadable" in caplog.text
        manifest = _read_manifest(tmp_path)
        assert set(manifest) == {"raw_condo_transactions"}  # recreated with just this entry

    def test_tolerates_malformed_manifest(self, tmp_path, caplog):
        _write_manifest(tmp_path, {"not": "a dict of dicts"})

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            record_bronze_fetch(tmp_path, "raw_condo_transactions", "ura_api", 1)

        assert "unexpected shape" in caplog.text
        assert set(_read_manifest(tmp_path)) == {"raw_condo_transactions"}

    def test_atomic_write_leaves_no_tmp_file(self, tmp_path):
        record_bronze_fetch(tmp_path, "raw_condo_transactions", "ura_api", 1)

        assert list(tmp_path.glob("*.tmp")) == []


class TestWarnIfStale:
    """Rolling-source staleness warnings (observability only)."""

    def test_stale_entry_warns_with_age_source_and_refresh_command(self, tmp_path, caplog):
        old = datetime.now(UTC) - timedelta(days=40)
        _write_manifest(
            tmp_path,
            {
                "raw_condo_transactions": {
                    "fetched_at": old.isoformat(),
                    "source": "ura_api+manual_csv",
                    "rows": 100,
                }
            },
        )

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, "raw_condo_transactions", max_age_days=35)

        stale_warnings = [r for r in caplog.records if "is stale" in r.getMessage()]
        assert len(stale_warnings) == 1
        message = stale_warnings[0].getMessage()
        assert "raw_condo_transactions" in message
        assert "40 day" in message
        assert "ura_api+manual_csv" in message
        assert "main.py --refresh raw_condo_transactions" in message

    def test_fresh_entry_is_silent(self, tmp_path, caplog):
        record_bronze_fetch(tmp_path, "raw_condo_transactions", "ura_api", 1)

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, "raw_condo_transactions", max_age_days=35)

        assert caplog.records == []

    def test_missing_entry_with_existing_parquet_warns_once(self, tmp_path, caplog):
        (tmp_path / "raw_hdb_resale.parquet").touch()
        _write_manifest(tmp_path, {"other_dataset": {"fetched_at": "2020-01-01T00:00:00+00:00"}})

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, "raw_hdb_resale", max_age_days=35)

        warnings = [r for r in caplog.records if "raw_hdb_resale" in r.getMessage()]
        assert len(warnings) == 1
        assert "no manifest entry" in warnings[0].getMessage()
        assert "main.py --refresh raw_hdb_resale" in warnings[0].getMessage()

    def test_missing_entry_and_no_parquet_is_silent(self, tmp_path, caplog):
        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, "raw_condo_transactions", max_age_days=35)

        assert caplog.records == []

    def test_unreadable_fetched_at_warns(self, tmp_path, caplog):
        _write_manifest(
            tmp_path,
            {"raw_condo_transactions": {"fetched_at": "not-a-date", "source": "ura_api"}},
        )

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, "raw_condo_transactions", max_age_days=35)

        assert any("unreadable fetched_at" in r.getMessage() for r in caplog.records)


class TestManifestAgeDays:
    """Shared manifest-age arithmetic behind warn_if_stale and 40_refresh_rolling."""

    def test_readable_entry_returns_fractional_days(self, tmp_path):
        old = datetime.now(UTC) - timedelta(days=40, hours=12)
        _write_manifest(
            tmp_path,
            {"raw_condo_transactions": {"fetched_at": old.isoformat(), "source": "x", "rows": 1}},
        )

        age = manifest_age_days(tmp_path, "raw_condo_transactions")

        assert age is not None
        assert 40.4 < age < 40.6

    def test_missing_entry_returns_none(self, tmp_path):
        assert manifest_age_days(tmp_path, "raw_absent") is None

    def test_unreadable_fetched_at_returns_none(self, tmp_path):
        _write_manifest(
            tmp_path,
            {"raw_condo_transactions": {"fetched_at": "not-a-date", "source": "ura_api"}},
        )

        assert manifest_age_days(tmp_path, "raw_condo_transactions") is None

    def test_stale_warning_threshold_matches_helper_age(self, tmp_path, caplog):
        """warn_if_stale warns exactly when the shared helper's age exceeds the threshold."""
        age_days = 40
        old = datetime.now(UTC) - timedelta(days=age_days)
        _write_manifest(
            tmp_path,
            {"raw_condo_transactions": {"fetched_at": old.isoformat(), "source": "x", "rows": 1}},
        )
        helper_age = manifest_age_days(tmp_path, "raw_condo_transactions")

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, "raw_condo_transactions", max_age_days=35)

        assert helper_age is not None and helper_age > 35
        assert any("is stale" in r.getMessage() for r in caplog.records)

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, "raw_condo_transactions", max_age_days=int(age_days) + 5)

        assert caplog.records == []


class TestStaleWarnDaysGates:
    """STALE_WARN_DAYS defines which bronze datasets are staleness-gated.

    Keys are bronze parquet stems (what ``--refresh`` matches), not node
    names. Thresholds follow each source's update cadence (docs/data-sources.md,
    "Refresh Cadence"): monthly rolling sources at 35d, the quarterly rental
    index at 100d.
    """

    _GATED_STEMS = {
        "raw_condo_transactions": 35,
        "raw_hdb_resale": 35,
        "raw_hdb_rental": 35,
        "raw_rental_index": 100,
    }

    def test_stale_warn_days_maps_exactly_the_rolling_sources(self):
        import egg_n_bacon_housing.components.ingestion.datagov as datagov
        import egg_n_bacon_housing.components.ingestion.ura_csv as ura_csv

        # Exact dict: the gated set must not silently grow to static
        # references (see _GATED_STEMS above for the expected membership).
        assert STALE_WARN_DAYS == self._GATED_STEMS
        # Cadence-consistent thresholds: the quarterly index gets more
        # headroom than the monthly-rolling sources.
        assert STALE_WARN_DAYS["raw_rental_index"] > STALE_WARN_DAYS["raw_hdb_rental"]

        # Every mapped name must correspond to a bronze parquet an ingestion
        # node actually reads/writes through the centralized bronze cache
        # helpers — keeps the warning's refresh hint actionable.
        ura_src = Path(ura_csv.__file__).read_text(encoding="utf-8")
        datagov_src = Path(datagov.__file__).read_text(encoding="utf-8")
        for source_text, name in (
            (ura_src, "raw_condo_transactions"),
            (datagov_src, "raw_hdb_resale"),
        ):
            assert re.search(rf"(?:read|write)_bronze_cache\([^()]*\"{name}\"", source_text), (
                f"{name} is no longer read/written via a bronze cache helper"
            )
        # raw_hdb_rental / raw_rental_index are produced by @parameterize on
        # the raw_dataset node: their bronze parquet stems are wired through
        # the node's cache_filenames, not a literal cache-helper call.
        for name in ("raw_hdb_rental", "raw_rental_index"):
            assert f'"{name}.parquet"' in datagov_src, (
                f"{name} is no longer a bronze cache filename in the datagov nodes"
            )

    @pytest.mark.parametrize("name", sorted(STALE_WARN_DAYS))
    def test_gated_stem_warns_at_its_threshold(self, tmp_path, caplog, name):
        threshold = STALE_WARN_DAYS[name]
        old = datetime.now(UTC) - timedelta(days=threshold + 5)
        _write_manifest(tmp_path, {name: {"fetched_at": old.isoformat(), "source": "x", "rows": 1}})

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, name, STALE_WARN_DAYS[name])

        stale = [r for r in caplog.records if "is stale" in r.getMessage()]
        assert len(stale) == 1
        message = stale[0].getMessage()
        assert name in message
        assert f"threshold {threshold} days" in message
        assert f"main.py --refresh {name}" in message

    @pytest.mark.parametrize("name", sorted(STALE_WARN_DAYS))
    def test_gated_stem_is_silent_when_fresh(self, tmp_path, caplog, name):
        record_bronze_fetch(tmp_path, name, "datagov_api", 1)

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, name, STALE_WARN_DAYS[name])

        assert caplog.records == []

    @pytest.mark.parametrize(
        "name",
        [
            "raw_school_directory",
            "raw_hdb_property_info",
            "raw_income_by_planning_area",
            "sora_rates",
        ],
    )
    def test_non_gated_static_references_are_not_staleness_gated(self, name):
        """Static/snapshot references carry no cadence and never enter the gate."""
        assert name not in STALE_WARN_DAYS


class TestExternalFileRegistry:
    """EXPECTED_EXTERNAL_FILES must stay in sync with ingestion module references."""

    _AMENITY_CALL_RE = re.compile(r"_load_external_amenity\(\s*bronze_dir,\s*\"([^\"]+)\"")

    # Seeded external files referenced OUTSIDE the _load_external_amenity
    # wrapper. mrt_stations.json is deliberately absent: it is runtime-written
    # with an in-code fallback (see the comment on EXPECTED_EXTERNAL_FILES).
    _NON_AMENITY_EXTERNAL_FILES = {"MRTStations.geojson", "sora_rates.parquet"}

    @classmethod
    def _referenced_external_files(cls) -> set[str]:
        import egg_n_bacon_housing.components.ingestion.geojson as geojson

        source = Path(geojson.__file__).read_text(encoding="utf-8")
        return set(cls._AMENITY_CALL_RE.findall(source)) | cls._NON_AMENITY_EXTERNAL_FILES

    def test_expected_external_files_match_ingestion_references(self):
        referenced = self._referenced_external_files()
        expected = set(EXPECTED_EXTERNAL_FILES)
        assert expected == referenced, (
            "EXPECTED_EXTERNAL_FILES is out of sync with the external files the ingestion "
            "modules reference. Update BOTH sides: (1) EXPECTED_EXTERNAL_FILES in "
            "src/egg_n_bacon_housing/utils/bronze.py, and (2) the filename reference in "
            "src/egg_n_bacon_housing/components/ingestion/geojson.py or macro.py "
            "(_load_external_amenity call, MRTStations.geojson legacy read, or "
            "sora_rates.parquet in raw_macro_data). Only-in-registry: "
            f"{sorted(expected - referenced)}; only-in-modules: {sorted(referenced - expected)}."
        )

    def test_registry_check_fails_loudly_on_one_sided_addition(self):
        """A filename added to one side only must break the sync test above."""
        # Side 1: a new _load_external_amenity call in geojson.py is picked up
        # by extraction but is absent from EXPECTED_EXTERNAL_FILES.
        synthetic_call = (
            "return _load_external_amenity(\n"
            "        bronze_dir,\n"
            '        "NewAmenitySource.geojson",\n'
            '        ["NAME"],\n'
            '        "new_amenity",\n'
            "    )"
        )
        extracted = set(self._AMENITY_CALL_RE.findall(synthetic_call))
        assert extracted == {"NewAmenitySource.geojson"}
        assert extracted - set(EXPECTED_EXTERNAL_FILES) == {"NewAmenitySource.geojson"}

        # Side 2: adding to EXPECTED_EXTERNAL_FILES only leaves it absent from
        # the referenced set, which the equality assertion above also catches.
        assert "NewAmenitySource.geojson" not in self._referenced_external_files()


class TestFutureFetchTimestamp:
    """R10a / F12: a future ``fetched_at`` must never read as fresh.

    Before the fix a future timestamp produced a negative age, which compares
    "fresh" against every threshold and silently suppressed both the cache-hit
    warning and ``--stale-only`` selection. Observations are made through the
    injected clock so every case is deterministic.
    """

    _NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
    _NAME = "raw_hdb_resale"

    def _manifest(self, fetched_at: datetime) -> dict:
        return {
            self._NAME: {"fetched_at": fetched_at.isoformat(), "source": "datagov_api", "rows": 9}
        }

    def test_age_is_measured_against_the_injected_clock(self, tmp_path):
        _write_manifest(tmp_path, self._manifest(self._NOW - timedelta(days=2)))

        age = manifest_age_days(tmp_path, self._NAME, now=self._NOW)

        assert age == pytest.approx(2.0)

    def test_implausible_future_timestamp_yields_unknown_not_negative(self, tmp_path):
        ahead = self._NOW + timedelta(days=3)
        _write_manifest(tmp_path, self._manifest(ahead))

        age = manifest_fetch_age(tmp_path, self._NAME, now=self._NOW)

        assert age.age_days is None
        assert age.problem == FUTURE_FETCHED_AT
        assert age.ahead_days == pytest.approx(3.0)
        assert manifest_age_days(tmp_path, self._NAME, now=self._NOW) is None

    def test_tolerated_clock_skew_is_zero_not_negative(self, tmp_path):
        """A timestamp inside the documented tolerance keeps a usable age."""
        _write_manifest(tmp_path, self._manifest(self._NOW + timedelta(hours=6)))

        age = manifest_fetch_age(tmp_path, self._NAME, now=self._NOW)

        assert age.problem is None
        assert age.age_days == 0.0
        assert age.known is True

    def test_skew_boundary_is_the_documented_constant(self, tmp_path):
        inside = self._NOW + timedelta(days=FUTURE_FETCH_SKEW_DAYS - 0.01)
        outside = self._NOW + timedelta(days=FUTURE_FETCH_SKEW_DAYS + 0.01)
        _write_manifest(tmp_path, self._manifest(inside))
        assert manifest_age_days(tmp_path, self._NAME, now=self._NOW) == 0.0

        _write_manifest(tmp_path, self._manifest(outside))
        assert manifest_age_days(tmp_path, self._NAME, now=self._NOW) is None

    def test_staleness_states_fresh_stale_and_unknown(self, tmp_path):
        cases = {
            "fresh": (self._NOW - timedelta(days=2), "fresh", None),
            "stale": (self._NOW - timedelta(days=40), "stale", None),
            "future": (self._NOW + timedelta(days=3), "unknown", FUTURE_FETCHED_AT),
        }
        for label, (fetched_at, expected_state, expected_problem) in cases.items():
            _write_manifest(tmp_path, self._manifest(fetched_at))
            staleness = bronze_staleness(
                tmp_path, self._NAME, STALE_WARN_DAYS[self._NAME], now=self._NOW
            )
            assert staleness.state == expected_state, label
            assert staleness.problem == expected_problem, label
            assert staleness.needs_refresh is (expected_state != "fresh"), label

    def test_unreadable_timestamp_is_unknown_and_needs_refresh(self, tmp_path):
        _write_manifest(tmp_path, {self._NAME: {"fetched_at": "not-a-date"}})

        staleness = bronze_staleness(tmp_path, self._NAME, 35, now=self._NOW)

        assert staleness.state == "unknown"
        assert staleness.problem == UNREADABLE_FETCHED_AT
        assert staleness.needs_refresh is True

    def test_missing_entry_needs_refresh_only_when_parquet_exists(self, tmp_path):
        without_parquet = bronze_staleness(tmp_path, self._NAME, 35, now=self._NOW)
        assert without_parquet.state == "unknown"
        assert without_parquet.problem == NO_MANIFEST_ENTRY
        assert without_parquet.needs_refresh is False  # empty install, not staleness

        (tmp_path / f"{self._NAME}.parquet").touch()
        with_parquet = bronze_staleness(tmp_path, self._NAME, 35, now=self._NOW)
        assert with_parquet.needs_refresh is True

    def test_warning_names_the_future_timestamp_and_unknown_age(self, tmp_path, caplog):
        _write_manifest(tmp_path, self._manifest(self._NOW + timedelta(days=3)))

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, self._NAME, STALE_WARN_DAYS[self._NAME], now=self._NOW)

        warnings = [r.getMessage() for r in caplog.records if "in the future" in r.getMessage()]
        assert len(warnings) == 1
        assert "3.0 day(s) in the future" in warnings[0]
        assert "unknown rather than fresh" in warnings[0]
        assert "main.py --refresh raw_hdb_resale" in warnings[0]
        # The defect signature (a negative age) must not reappear anywhere.
        assert not any("-3 day" in r.getMessage() for r in caplog.records)

    def test_tolerated_skew_does_not_warn(self, tmp_path, caplog):
        _write_manifest(tmp_path, self._manifest(self._NOW + timedelta(hours=6)))

        with caplog.at_level(logging.WARNING, logger="egg_n_bacon_housing.utils.bronze"):
            warn_if_stale(tmp_path, self._NAME, STALE_WARN_DAYS[self._NAME], now=self._NOW)

        assert caplog.records == []

    def test_no_network_or_refetch_is_attempted(self, tmp_path, monkeypatch):
        """The future case is observational: nothing is deleted, nothing fetched."""
        _write_manifest(tmp_path, self._manifest(self._NOW + timedelta(days=3)))
        (tmp_path / f"{self._NAME}.parquet").touch()
        before = {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()}

        warn_if_stale(tmp_path, self._NAME, STALE_WARN_DAYS[self._NAME], now=self._NOW)
        bronze_staleness(tmp_path, self._NAME, 35, now=self._NOW)

        assert {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()} == before


class TestExternalFileConsumers:
    """R10b / F21: seed only the reference files the executed graph can read."""

    def test_every_expected_file_declares_at_least_one_consumer(self):
        assert set(EXTERNAL_FILE_CONSUMERS) == set(EXPECTED_EXTERNAL_FILES)
        assert all(consumers for consumers in EXTERNAL_FILE_CONSUMERS.values())

    def test_declared_consumers_exist_in_the_ingestion_modules(self):
        import egg_n_bacon_housing.components.ingestion.geojson as geojson
        import egg_n_bacon_housing.components.ingestion.macro as macro

        declared = {name for names in EXTERNAL_FILE_CONSUMERS.values() for name in names}
        available = set(geojson.__all__) | set(macro.__all__)
        assert declared <= available

    def test_none_seeds_every_expected_file(self, tmp_path):
        """Stage runs keep the previous behaviour: report everything missing."""
        missing = seed_bronze_external(tmp_path / "bronze", tmp_path / "data")

        assert set(missing) == set(EXPECTED_EXTERNAL_FILES)

    def test_narrow_node_set_reports_only_its_own_files(self, tmp_path):
        """A run that cannot read the amenity GeoJSONs must not report them missing."""
        missing = seed_bronze_external(
            tmp_path / "bronze", tmp_path / "data", required_nodes={"raw_macro_data"}
        )

        assert missing == ["sora_rates.parquet"]

    def test_narrow_run_does_not_copy_unrelated_sources(self, tmp_path):
        """Seeding stays proportional to the graph: unrelated files are untouched."""
        manual = tmp_path / "data" / "manual" / "csv" / "datagov"
        manual.mkdir(parents=True)
        (manual / "BusStops.geojson").write_text('{"type": "FeatureCollection"}')
        (manual / "HawkerCentresGEOJSON.geojson").write_text('{"type": "FeatureCollection"}')

        missing = seed_bronze_external(
            tmp_path / "bronze", tmp_path / "data", required_nodes={"raw_bus_stops"}
        )

        external = tmp_path / "bronze" / "external"
        assert (external / "BusStops.geojson").is_file()
        assert not (external / "HawkerCentresGEOJSON.geojson").exists()
        assert missing == []

    def test_geojson_and_macro_consumers_select_their_own_file(self, tmp_path):
        geojson_missing = seed_bronze_external(
            tmp_path / "bronze", tmp_path / "data", required_nodes={"raw_chas_clinics"}
        )
        assert geojson_missing == ["CHASClinics.geojson"]

        macro_missing = seed_bronze_external(
            tmp_path / "bronze2", tmp_path / "data", required_nodes={"raw_macro_data"}
        )
        assert macro_missing == ["sora_rates.parquet"]

    def test_no_consumers_selects_nothing(self, tmp_path):
        """Empty upstream (or only unrelated nodes) seeds and reports nothing."""
        for required in (set(), frozenset(), {"cleaned_hdb_transactions"}):
            missing = seed_bronze_external(
                tmp_path / "bronze", tmp_path / "data", required_nodes=required
            )
            assert missing == []
            assert list((tmp_path / "bronze" / "external").iterdir()) == []

    def test_existing_files_are_never_overwritten_for_narrow_runs(self, tmp_path):
        external = tmp_path / "bronze" / "external"
        external.mkdir(parents=True)
        (external / "sora_rates.parquet").write_bytes(b"existing")

        seed_bronze_external(
            tmp_path / "bronze", tmp_path / "data", required_nodes={"raw_macro_data"}
        )

        assert (external / "sora_rates.parquet").read_bytes() == b"existing"
