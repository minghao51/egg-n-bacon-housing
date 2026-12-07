"""Bronze layer management: external seeding and cache invalidation.

Two responsibilities:
- ``seed_bronze_external``: materialize the static reference files the DAG
  expects under ``01_bronze/external/`` (amenity GeoJSONs, MRT config JSONs,
  school tiers, SORA parquet) from local source directories (R2-synced
  ``data/manual/`` and git-tracked ``data/raw/``). A fresh clone without this
  step would silently produce empty amenity/macro frames.
- ``clear_bronze`` / ``refresh_bronze`` / ``refresh_all``: invalidate bronze outputs and pipeline
  caches so a run actually re-fetches instead of short-circuiting on
  never-expiring bronze parquets.
- Bronze fetch metadata: every fetch-and-write point upserts into a single
  ``bronze_manifest.json`` per bronze directory (``record_bronze_fetch``), and
  rolling-window datasets warn on the cache-hit path when their last fetch is
  too old (``manifest_age_days`` + ``warn_if_stale`` + ``STALE_WARN_DAYS``).
  Observability only — the manifest never invalidates anything; ``--refresh``
  stays the only mechanism.
- Shared bronze cache I/O (``read_bronze_cache`` / ``write_bronze_cache``):
  the single choke point every ingestion node uses for its parquet cache.
  Writes are empty-guarded (an empty or partial source response must never
  replace a valid cache), atomic (unique tmp + os.replace), and
  manifest-integrated.
"""

import fnmatch
import json
import logging
import os
import shutil
import threading
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from egg_n_bacon_housing.config import Settings

logger = logging.getLogger(__name__)

# Static reference files required under bronze/external/ by ingestion and
# feature nodes. Keep in sync with components/ingestion/geojson.py and
# components/ingestion/macro.py. MRT station/line JSONs and school_tiers.json
# are intentionally absent: they have in-code fallbacks (mrt_line_mapping.py,
# school_features.py CSV path), and the malls source is fetched at runtime via
# the datagovsg GeoJSON adapter (see components/ingestion/datagov.py).
EXPECTED_EXTERNAL_FILES: tuple[str, ...] = (
    # Amenity GeoJSONs (components/ingestion/geojson.py)
    "MRTStations.geojson",
    "HawkerCentresGEOJSON.geojson",
    "SupermarketsGEOJSON.geojson",
    "NParksParksandNatureReserves.geojson",
    "ChildCareServices.geojson",
    "PreSchoolsLocation.geojson",
    "BusStops.geojson",
    "CHASClinics.geojson",
    "SportSGFacilities.geojson",
    "CommunityClubs.geojson",
    # Macro (components/ingestion/macro.py)
    "sora_rates.parquet",
)

# Declared DAG consumers of each expected external file. Only these nodes read
# ``bronze/external/`` (grep-verified across ``components/``): geojson.py's
# amenity nodes and macro.py's ``raw_macro_data``. ``run_pipeline`` intersects
# this map with the executed graph's upstream so a narrow ``--final-var`` run
# seeds (and reports missing) only what it can actually read (F21); a normal
# stage run reaches every node below and therefore keeps seeding everything.
EXTERNAL_FILE_CONSUMERS: dict[str, tuple[str, ...]] = {
    "MRTStations.geojson": ("raw_mrt_stations",),
    "HawkerCentresGEOJSON.geojson": ("raw_hawker_centres",),
    "SupermarketsGEOJSON.geojson": ("raw_supermarkets",),
    "NParksParksandNatureReserves.geojson": ("raw_parks",),
    "ChildCareServices.geojson": ("raw_childcare",),
    "PreSchoolsLocation.geojson": ("raw_kindergartens",),
    "BusStops.geojson": ("raw_bus_stops",),
    "CHASClinics.geojson": ("raw_chas_clinics",),
    "SportSGFacilities.geojson": ("raw_sports_facilities",),
    "CommunityClubs.geojson": ("raw_community_clubs",),
    "sora_rates.parquet": ("raw_macro_data",),
}

# Single JSON manifest per bronze directory recording when each dataset was
# last fetched-and-written, from where, and with how many rows.
MANIFEST_FILENAME = "bronze_manifest.json"

# Serializes the manifest's read-modify-write cycle in ``record_bronze_fetch``:
# fetch-and-write points can run concurrently (e.g. macro's bounded fetch
# pool), and an unlocked overlapping upsert could lose one source's entry.
_MANIFEST_LOCK = threading.Lock()

# Opt-in staleness warnings for rolling-window bronze datasets. Keys are
# bronze parquet stems (not node names) so each warning's `main.py --refresh
# <name>` hint matches what clear_bronze actually deletes. Thresholds follow
# each source's update cadence (docs/data-sources.md, "Refresh Cadence"):
# - raw_condo_transactions (35d): URA API serves a rolling ~5-year window
#   (node raw_condo_transactions).
# - raw_hdb_resale (35d): data.gov.sg API serves Jan 2017+ only (node
#   raw_hdb_resale_transactions; parquet stem differs from the node name).
# - raw_hdb_rental (35d): data.gov.sg HDB rental medians update monthly
#   (raw_dataset node, resource d_c9f57187485a850908655db0e8cfe651) — same
#   monthly-rolling regime as raw_hdb_resale, so the same threshold.
# - raw_rental_index (100d): quarterly URA rental index via data.gov.sg
#   (raw_dataset node, resource d_8e4c50283fb7052a391dfb746a05c853;
#   docs/data-sources.md: coverage "through 2026-Q1"). A quarterly series
#   is only ever up to ~one quarter old at fetch time, so the threshold is
#   one quarter (~92d) plus headroom rather than the monthly 35d.
# Datasets absent from this map (static references seeded under external/,
# snapshots like income-by-planning-area or the planning-area polygons) are
# never stale-gated and never warn.
STALE_WARN_DAYS: dict[str, int] = {
    "raw_condo_transactions": 35,
    "raw_hdb_resale": 35,
    "raw_hdb_rental": 35,
    "raw_rental_index": 100,
}

# Tolerated clock skew for a manifest ``fetched_at`` ahead of the local clock.
# Clocks drift by minutes to hours (laptop/source VM), so a small future
# timestamp must not become permanent "unknown" churn. Anything beyond this
# tolerance is treated as an unusable timestamp with an unknown age instead of
# a negative age: a negative age compares as "fresh" against every threshold
# and silently suppresses both the cache-hit staleness warning and the
# ``--stale-only`` refresh selection (F12). Unknown is never reported as fresh.
FUTURE_FETCH_SKEW_DAYS: float = 1.0

# Reasons a manifest entry cannot yield an age. They are stable identifiers so
# warnings, the refresh script and read-only reports format the same facts.
NO_MANIFEST_ENTRY = "no-manifest-entry"
UNREADABLE_FETCHED_AT = "unreadable-fetched-at"
FUTURE_FETCHED_AT = "future-fetched-at"

_SECONDS_PER_DAY = 86400.0


def record_bronze_fetch(bronze_dir: Path, name: str, source: str, rows: int) -> None:
    """Upsert fetch metadata for one bronze dataset into the bronze manifest.

    Called at fetch-and-write points only (never the cache-hit path). Writes
    ``{name: {"fetched_at": <iso8601-utc>, "source": <id>, "rows": N}}`` into
    ``bronze_dir / bronze_manifest.json`` atomically (tmp file + os.replace).
    A missing or corrupt manifest is tolerated: a warning is logged and the
    manifest is recreated with just this entry. Observability only — a failure
    to update the manifest must never fail the data write, so OS errors are
    logged and swallowed.

    Args:
        bronze_dir: Bronze directory holding the dataset (the manifest lives there).
        name: Bronze artifact name (parquet stem, or the external filename for
            seeded static files).
        source: Short source id, e.g. "datagov_api", "ura_api+manual_csv".
        rows: Row count of the fetched frame.
    """
    with _MANIFEST_LOCK:
        manifest = _load_manifest(bronze_dir)
        manifest[name] = {
            "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source": source,
            "rows": rows,
        }
        path = bronze_dir / MANIFEST_FILENAME
        tmp_path = _atomic_tmp_path(path)
        try:
            bronze_dir.mkdir(parents=True, exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2, sort_keys=True)
                f.write("\n")
            os.replace(tmp_path, path)
        except OSError as exc:
            logger.warning("Could not update bronze manifest %s: %s", path, exc)
        finally:
            _unlink_best_effort(tmp_path)


@dataclass(frozen=True)
class ManifestFetchAge:
    """One bronze manifest entry's fetch age, or why its age is unusable.

    ``age_days`` is ``None`` whenever the timestamp cannot be trusted as a
    measurement: no entry (data predates the manifest), an unreadable
    ``fetched_at``, or a ``fetched_at`` further in the future than
    :data:`FUTURE_FETCH_SKEW_DAYS`. ``problem`` names which of those applies so
    callers can phrase the same fact consistently instead of re-deriving it.
    """

    name: str
    fetched_at: datetime | None
    age_days: float | None
    problem: str | None
    source: str | None
    ahead_days: float | None = None

    @property
    def known(self) -> bool:
        """Whether the entry yields a usable age measurement."""
        return self.age_days is not None


def manifest_fetch_age(
    bronze_dir: Path, name: str, *, now: datetime | None = None
) -> ManifestFetchAge:
    """Resolve one manifest entry's fetch age and any reason it is unusable.

    The single reader every staleness consumer shares (``warn_if_stale``,
    ``bronze_staleness``, ``scripts/40_refresh_rolling.py`` and the read-only
    quality report), so the arithmetic and the unknown-age rule cannot drift.

    Args:
        bronze_dir: Bronze directory holding ``<name>.parquet`` and the manifest.
        name: Bronze parquet stem (or ``external/<file>`` manifest key).
        now: Clock override for deterministic tests; defaults to the current
            UTC time. Production callers never pass it.

    Returns:
        The entry's age when measurable; otherwise ``age_days=None`` plus the
        ``problem`` that makes it unknown.
    """
    entry = _load_manifest(bronze_dir).get(name)
    if entry is None:
        return ManifestFetchAge(
            name=name, fetched_at=None, age_days=None, problem=NO_MANIFEST_ENTRY, source=None
        )
    source = entry.get("source")
    fetched_at = _parse_fetched_at(str(entry.get("fetched_at", "")))
    if fetched_at is None:
        return ManifestFetchAge(
            name=name,
            fetched_at=None,
            age_days=None,
            problem=UNREADABLE_FETCHED_AT,
            source=str(source) if source is not None else None,
        )
    reference = now or datetime.now(UTC)
    age_days = (reference - fetched_at).total_seconds() / _SECONDS_PER_DAY
    if age_days < -FUTURE_FETCH_SKEW_DAYS:
        return ManifestFetchAge(
            name=name,
            fetched_at=fetched_at,
            age_days=None,
            problem=FUTURE_FETCHED_AT,
            source=str(source) if source is not None else None,
            ahead_days=-age_days,
        )
    return ManifestFetchAge(
        name=name,
        fetched_at=fetched_at,
        age_days=max(age_days, 0.0),
        problem=None,
        source=str(source) if source is not None else None,
    )


def manifest_age_days(bronze_dir: Path, name: str, *, now: datetime | None = None) -> float | None:
    """Age in days of a bronze dataset's last fetch, or ``None`` when unknown.

    Reads ``bronze_manifest.json`` in ``bronze_dir`` and returns how long ago
    ``name``'s ``fetched_at`` timestamp is, in (fractional) days. Returns
    ``None`` when the age is unknown: the dataset has no manifest entry (its
    data predates the manifest), its ``fetched_at`` is unreadable, or the
    timestamp is more than :data:`FUTURE_FETCH_SKEW_DAYS` ahead of the clock.
    A tolerated (small) future timestamp yields ``0.0`` — never a negative age.

    Shared staleness arithmetic for ``warn_if_stale`` (the pipeline's
    cache-hit warnings), ``bronze_staleness`` and
    ``scripts/40_refresh_rolling.py``'s ``--stale-only`` selection, so they can
    never drift apart.

    Args:
        bronze_dir: Bronze directory holding ``<name>.parquet`` and the manifest.
        name: Bronze parquet stem.
        now: Clock override for deterministic tests; defaults to current UTC.

    Returns:
        Age in days, or ``None`` when the manifest carries no usable timestamp.
    """
    return manifest_fetch_age(bronze_dir, name, now=now).age_days


@dataclass(frozen=True)
class BronzeStaleness:
    """Classification of one rolling-window source against its threshold.

    ``state`` is ``fresh``, ``stale`` or ``unknown``; ``unknown`` carries the
    ``problem`` from :func:`manifest_fetch_age` and is deliberately distinct
    from ``fresh`` so no consumer can mistake an unmeasured age for a healthy
    one.
    """

    name: str
    threshold_days: int
    state: str
    age_days: float | None
    problem: str | None
    fetched_at: datetime | None
    source: str | None
    parquet_present: bool
    ahead_days: float | None = None

    @property
    def needs_refresh(self) -> bool:
        """Whether a refresh should re-fetch (and re-record) this source.

        Unknown ages need one refresh so the manifest records a usable
        timestamp: a missing entry with an existing parquet (data predates the
        manifest), an unreadable ``fetched_at``, or an implausibly future one.
        A source that was never fetched at all (no entry, no parquet) is an
        empty install, not a stale dataset, and is not selected.
        """
        if self.state == "fresh":
            return False
        if self.state == "stale":
            return True
        return self.parquet_present or self.problem != NO_MANIFEST_ENTRY


def bronze_staleness(
    bronze_dir: Path, name: str, max_age_days: int, *, now: datetime | None = None
) -> BronzeStaleness:
    """Classify one dataset against its staleness threshold (single source of truth).

    Shared by ``warn_if_stale`` (cache-hit warnings) and
    ``scripts/40_refresh_rolling.py``'s ``--stale-only`` selection so a
    warning and a refresh decision can never disagree — including the
    unknown-age and future-timestamp cases.

    Args:
        bronze_dir: Bronze directory holding ``<name>.parquet`` and the manifest.
        name: Bronze parquet stem.
        max_age_days: Staleness threshold in days.
        now: Clock override for deterministic tests; defaults to current UTC.

    Returns:
        The threshold classification plus the underlying manifest facts.
    """
    age = manifest_fetch_age(bronze_dir, name, now=now)
    parquet_present = (bronze_dir / f"{name}.parquet").exists()
    if age.age_days is None:
        state = "unknown"
    elif age.age_days > max_age_days:
        state = "stale"
    else:
        state = "fresh"
    return BronzeStaleness(
        name=name,
        threshold_days=max_age_days,
        state=state,
        age_days=age.age_days,
        problem=age.problem,
        fetched_at=age.fetched_at,
        source=age.source,
        parquet_present=parquet_present,
        ahead_days=age.ahead_days,
    )


def warn_if_stale(
    bronze_dir: Path, name: str, max_age_days: int, *, now: datetime | None = None
) -> None:
    """Warn (observability only) when a bronze dataset's age is stale or unknown.

    Uses the shared ``bronze_staleness`` classification, so this warning and
    ``--stale-only`` selection always agree. Warns when ``fetched_at`` is older
    than ``max_age_days``, when the entry is missing while the parquet exists
    (data predates the manifest), when ``fetched_at`` is unreadable, and when
    it is implausibly in the future (age unknown, never reported as fresh).
    Never invalidates anything.

    Args:
        bronze_dir: Bronze directory holding ``<name>.parquet`` and the manifest.
        name: Bronze parquet stem.
        max_age_days: Staleness threshold in days.
        now: Clock override for deterministic tests; defaults to current UTC.
    """
    staleness = bronze_staleness(bronze_dir, name, max_age_days, now=now)
    if staleness.problem == NO_MANIFEST_ENTRY:
        if staleness.parquet_present:
            logger.warning(
                "Bronze dataset '%s' exists but has no manifest entry (fetched before "
                "%s tracked fetch metadata) — refresh once to record it: main.py --refresh %s",
                name,
                MANIFEST_FILENAME,
                name,
            )
        return

    if staleness.problem == UNREADABLE_FETCHED_AT:
        logger.warning(
            "Bronze dataset '%s' has an unreadable fetched_at in %s — refresh to "
            "re-record: main.py --refresh %s",
            name,
            MANIFEST_FILENAME,
            name,
        )
        return

    if staleness.problem == FUTURE_FETCHED_AT:
        logger.warning(
            "Bronze dataset '%s' has a fetched_at %.1f day(s) in the future "
            "(%s, tolerance %.0f day(s)) — treating its age as unknown rather than "
            "fresh; refresh to re-record: main.py --refresh %s",
            name,
            staleness.ahead_days or 0.0,
            _format_moment(staleness.fetched_at),
            FUTURE_FETCH_SKEW_DAYS,
            name,
        )
        return

    if staleness.state == "stale":
        logger.warning(
            "Bronze dataset '%s' is stale: last fetched %.0f day(s) ago from '%s' "
            "(threshold %d days) — rolling-window data may be frozen at first run; "
            "refresh with: main.py --refresh %s",
            name,
            staleness.age_days or 0.0,
            staleness.source or "unknown",
            max_age_days,
            name,
        )


def _format_moment(moment: datetime | None) -> str:
    """ISO-8601 rendering of a parsed manifest timestamp for log messages."""
    return moment.isoformat(timespec="seconds") if moment is not None else "unparsed"


def _bronze_cache_path(bronze_dir: Path, name: str, subdir: str | None = None) -> Path:
    """Resolve a bronze cache parquet path from its manifest name.

    ``name`` is the parquet stem for root-level datasets (``raw_hdb_resale``)
    or the full filename for datasets under ``external/`` (``cpi.parquet``);
    the ``.parquet`` suffix is appended when absent. Existing filenames ARE
    the cache contract (``clear_bronze`` patterns and manifest keys are built
    on them) and must never change.
    """
    filename = name if name.endswith(".parquet") else f"{name}.parquet"
    return bronze_dir / subdir / filename if subdir else bronze_dir / filename


def read_bronze_cache(
    bronze_dir: Path, name: str, subdir: str | None = None
) -> pd.DataFrame | None:
    """Read one bronze cache parquet; ``None`` when the file does not exist.

    Pure existence check + read: a present file is returned as-is (even when
    it holds 0 rows), so cache-eligibility semantics (e.g. treating empty
    caches as misses in macro/MRT nodes) stay exactly where they were before
    centralization. Never writes anything and never records anything.

    Args:
        bronze_dir: Bronze directory holding the cache.
        name: Parquet stem (``raw_hdb_resale``) or full filename
            (``cpi.parquet``); see :func:`_bronze_cache_path`.
        subdir: Optional directory under ``bronze_dir`` (e.g. ``"external"``).
    """
    cache_path = _bronze_cache_path(bronze_dir, name, subdir)
    if not cache_path.exists():
        return None
    return pd.read_parquet(cache_path)


def write_bronze_cache(
    bronze_dir: Path,
    df: pd.DataFrame,
    name: str,
    source: str,
    subdir: str | None = None,
    *,
    allow_empty: bool = False,
    rows: int | None = None,
) -> bool:
    """Persist one bronze cache parquet atomically and record the fetch.

    The bronze immutability rule in one place: an empty frame is never cached
    unless ``allow_empty`` is explicitly True — a valid existing cache must
    not be replaceable by an empty or partial source response. The write is
    atomic (tmp file + ``os.replace``), so a crash mid-write cannot leave a
    truncated parquet that later reads would treat as a cache hit.

    On a successful write, ``record_bronze_fetch`` upserts the manifest entry.
    Cache-hit paths never call this function, so the manifest keeps meaning
    "when was this file fetched-and-written".

    Args:
        bronze_dir: Bronze directory holding the cache.
        df: Fetched-and-normalized frame to persist.
        name: Parquet stem or full filename; becomes the manifest key.
        source: Short source id, e.g. "datagov_api", "ura_api+manual_csv".
        subdir: Optional directory under ``bronze_dir`` (e.g. ``"external"``).
        allow_empty: Write 0-row frames instead of refusing them (opt-in).
        rows: Override the manifest row count for sources whose recorded rows
            mean something other than ``len(df)`` (e.g. geocode hit counts).

    Returns:
        Whether the frame was written (False = empty-guard refused it).
    """
    if df.empty and not allow_empty:
        logger.warning("Not caching empty bronze frame: %s (in %s)", name, bronze_dir)
        return False
    cache_path = _bronze_cache_path(bronze_dir, name, subdir)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = _atomic_tmp_path(cache_path)
    try:
        df.to_parquet(tmp_path, index=False)
        os.replace(tmp_path, cache_path)
    finally:
        _unlink_best_effort(tmp_path)
    record_bronze_fetch(bronze_dir, name, source, len(df) if rows is None else rows)
    return True


def _atomic_tmp_path(path: Path) -> Path:
    """Return a unique ``.tmp`` sibling for an atomic write of ``path``.

    ``_MANIFEST_LOCK`` only serialises threads inside one process; overlapping
    processes (``main.py`` and ``scripts/40_refresh_rolling.py``) can target
    the same bronze key, so a fixed ``<name>.tmp`` let them interleave writes
    into a single temp file (truncated publish, or a second ``os.replace``
    failing because the first already consumed it). The name carries pid +
    thread id + a random component, matching ``utils/cache.py`` and
    ``utils/layer_writer.py``; the ``.tmp`` ending is kept so leftovers stay
    recognisable (and sweepable) as temp files.
    """
    return path.with_name(
        f"{path.name}.{os.getpid()}-{threading.get_ident()}-{uuid.uuid4().hex}.tmp"
    )


def _unlink_best_effort(path: Path) -> None:
    """Remove a temp/orphan file without failing the caller over cleanup."""
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        logger.debug("Could not remove temp file %s: %s", path, exc)


def _load_manifest(bronze_dir: Path) -> dict[str, dict]:
    """Read the bronze manifest; {} when missing, corrupt, or malformed."""
    path = bronze_dir / MANIFEST_FILENAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Unreadable %s (%s) — recreating it", path, exc)
        return {}
    if not isinstance(data, dict) or not all(isinstance(entry, dict) for entry in data.values()):
        logger.warning("%s has an unexpected shape — recreating it", path)
        return {}
    return data


def _parse_fetched_at(raw: str) -> datetime | None:
    """Parse an ISO-8601 fetched_at timestamp, assuming UTC when naive."""
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


# Directories searched, in order, when seeding a missing bronze/external file.
# data/manual/ is populated by scripts/00_sync_data.py (Cloudflare R2);
# data/raw/ holds git-tracked copies of a subset of the sources.
_SEED_SOURCE_DIRS: tuple[str, ...] = (
    "manual/csv/datagov",
    "raw/external/datagov",
    "manual/geojsons",
    "manual/crosswalks",
    "manual/csv",
    "raw/macro",
)


def seed_bronze_external(
    bronze_dir: Path,
    data_dir: Path,
    *,
    required_nodes: Iterable[str] | None = None,
) -> list[str]:
    """Copy known local sources into ``bronze/external/`` (idempotent).

    Files already present in ``bronze/external/`` are left untouched. For each
    expected file missing from bronze, the first matching file found in the
    seed source directories is copied in.

    Args:
        bronze_dir: Bronze directory that receives ``external/``.
        data_dir: Local data root holding the seed source directories.
        required_nodes: When given, only seed the files consumed by those DAG
            node names (see :data:`EXTERNAL_FILE_CONSUMERS`). ``run_pipeline``
            passes the executed graph's upstream so a narrow ``--final-var``
            run does not report missing amenity GeoJSONs it never reads
            (F21). ``None`` keeps the stage-run behavior: seed every expected
            file and report everything missing.

    Returns:
        Sorted list of selected files that could not be seeded (missing from
        bronze AND from every seed source directory).
    """
    expected = _external_files_for_nodes(required_nodes)
    external_dir = bronze_dir / "external"
    external_dir.mkdir(parents=True, exist_ok=True)

    missing: list[str] = []
    for filename in expected:
        target = external_dir / filename
        if target.exists():
            continue
        source = _find_seed_source(data_dir, filename)
        if source is None:
            missing.append(filename)
            continue
        shutil.copy2(source, target)
        logger.info("Seeded bronze/external/%s from %s", filename, source.relative_to(data_dir))

    if missing:
        scope = (
            ""
            if required_nodes is None
            else f" required by this run's graph ({len(expected)} of "
            f"{len(EXPECTED_EXTERNAL_FILES)} reference file(s) selected)"
        )
        logger.error(
            "Missing %d bronze/external input(s)%s after seeding: %s — "
            "affected nodes will degrade to empty data. Remediation: run "
            "`uv run python scripts/00_sync_data.py` to fetch "
            "data/manual/ from R2; for files absent from R2, export them into "
            "data/manual/ and re-run sync (--upload).",
            len(missing),
            scope,
            ", ".join(missing),
        )
    return missing


def _external_files_for_nodes(required_nodes: Iterable[str] | None) -> tuple[str, ...]:
    """Expected external files whose declared DAG consumers intersect ``required_nodes``.

    ``None`` selects every expected file (stage runs). Node names that are not
    declared consumers select nothing extra, so an unknown node can never pull
    an unrelated reference file into a narrow run.
    """
    if required_nodes is None:
        return EXPECTED_EXTERNAL_FILES
    nodes = set(required_nodes)
    return tuple(
        filename
        for filename in EXPECTED_EXTERNAL_FILES
        if nodes.intersection(EXTERNAL_FILE_CONSUMERS[filename])
    )


def _find_seed_source(data_dir: Path, filename: str) -> Path | None:
    """Locate ``filename`` in the seed source directories, or None."""
    for rel_dir in _SEED_SOURCE_DIRS:
        candidate = data_dir / rel_dir / filename
        if candidate.is_file():
            return candidate
    return None


def clear_bronze(bronze_dir: Path, pattern: str = "*") -> list[Path]:
    """Delete bronze parquet outputs whose path matches ``pattern``.

    Matches against the path relative to ``bronze_dir`` using fnmatch, so
    both exact stems (``raw_hdb_resale``) and globs (``raw_macro_*``,
    ``external/*``) work. Only ``.parquet`` files are removed, so the
    GeoJSON/JSON seeds under ``external/`` stay untouched no matter the
    pattern. Deletable parquets under ``external/`` are ``sora_rates.parquet``
    and the nine amenity parse caches (``<stem>.parquet`` derived from the
    raw GeoJSONs), which are safely re-derived from the immutable raw
    sources on the next run. A deleted seed is re-copied by ``seed_bronze_external`` on the
    next ``run_pipeline`` call, but only when a source copy still exists in
    the local seed directories (``_SEED_SOURCE_DIRS`` under ``data/``,
    populated by the R2 sync); without it the file stays missing and the
    next run logs a seeding error instead of restoring it.

    Returns:
        Sorted list of removed paths.
    """
    removed: list[Path] = []
    for path in sorted(bronze_dir.rglob("*.parquet")):
        rel = path.relative_to(bronze_dir).with_suffix("")
        if fnmatch.fnmatch(rel.as_posix(), pattern):
            path.unlink()
            removed.append(path)
    if removed:
        logger.info("Cleared %d bronze parquet(s) matching '%s'", len(removed), pattern)
    else:
        logger.info("No bronze parquets matched '%s'", pattern)
    return removed


def refresh_bronze(settings: Settings, pattern: str) -> list[Path]:
    """Invalidate matching bronze outputs and all dependent Hamilton results."""
    removed = clear_bronze(settings.bronze_dir, pattern=pattern)
    hamilton_cache = settings.data_dir / "cache" / "hamilton"
    if hamilton_cache.exists():
        try:
            shutil.rmtree(hamilton_cache)
        except OSError as exc:
            logger.warning(
                "Could not clear Hamilton DAG cache %s; continuing invalidation: %s",
                hamilton_cache,
                exc,
            )
        else:
            logger.info("Cleared Hamilton DAG cache: %s", hamilton_cache)
    return removed


def refresh_all(settings: Settings) -> list[Path]:
    """Invalidate every cache layer that can suppress a fresh fetch.

    Clears: (1) all bronze parquets (ingestion nodes short-circuit on file
    existence and never expire), (2) the Hamilton DAG result cache, and
    (3) the API response cache (24h TTL, also caches empty responses).

    Returns:
        Removed bronze paths (informational).
    """
    removed = refresh_bronze(settings, pattern="*")

    from egg_n_bacon_housing.utils.cache import CacheManager

    cache_manager = CacheManager(
        cache_dir=settings.data_dir / "cache",
        use_caching=settings.pipeline.use_caching,
        cache_duration_hours=settings.pipeline.cache_duration_hours,
    )
    cache_manager.clear()

    return removed
