"""Read-only data-quality and publication-health report.

Surfaces what ``utils/data_quality.py`` accumulates in ``data/quality_metrics.db``
(per-write ``run_snapshots``, Welford ``historical_baselines``) plus on-disk
quarantine files, bronze freshness and the recorded release identity — none of
which have a summary view today. The report is strictly read-only: it never
writes to the database, the layer directories, the bronze manifest or any
output, and it never fetches a source.

Sections:
1. Snapshot trends — per dataset+stage: latest snapshot (rows, null %,
   duplicates, when) vs the stored baseline mean/σ, flagging datasets where
   ``DataQualityCollector.check_anomaly`` would fire (3σ or >50% row change
   against the stored baseline).
2. Row-count deltas — latest vs previous snapshot per dataset+stage; catches
   collapse-to-zero (empty 0-row writes are visible post-WS5).
3. Quarantine summary — walks ``<layer>/_quarantine/`` recursively, covering
   both layouts (current ``<dataset>/<run_id>.parquet`` and legacy flat
   ``<entity>_<YYYYMMDD>_<HHMMSS>.parquet``), counts files + rows per entity
   newest first (top N), and states the quarantine rate against the layer's
   published parquet rows — ``unknown`` when that denominator is unreadable.
4. Bronze freshness — ages every ``bronze_manifest.json`` entry through the
   shared ``utils.bronze.manifest_fetch_age`` reader (the same semantics as
   the cache-hit warning and ``--stale-only`` selection), so a missing,
   unreadable or implausibly future ``fetched_at`` shows as unknown rather
   than fresh.
5. Publication health (R10c/R10d) — source fetch age *and* observation cutoff,
   output generation, input/output row counts and deltas, missingness,
   quarantine counts/rate, join coverage, missing prerequisites and the
   publication-policy verdict. Every unmeasured value is reported as unknown
   with a reason; nothing is defaulted to healthy. The policy ships
   unapproved, so the verdict is always ``not-evaluated`` (report-only): this
   report never claims a release is publication-eligible and never invalidates
   a historical frozen publication because its cutoff is old.

Usage:
    uv run python scripts/tools/quality_report.py
    uv run python scripts/tools/quality_report.py --dataset hdb --top 5
    uv run python scripts/tools/quality_report.py --now 2026-12-04T09:00:00+00:00
    uv run python scripts/tools/quality_report.py --json | jq .publication_health

Flags:
    --db PATH       Quality SQLite DB (default: <data>/quality_metrics.db,
                    matching ``build_writer``).
    --data PATH     Data root holding the ``pipeline/`` layer dirs (default
                    from ``Settings`` resolution).
    --dataset STR   Substring filter (case-insensitive) applied to dataset
                    names, quarantine entities, and manifest entries.
    --top N         Quarantine entities to list (default 10).
    --app-data PATH App data dir holding the release manifests (default:
                    ``app/public/data``). Only identity/range/asset metadata is
                    read — never payload bytes and never recorded column lists.
    --now ISO8601   Fixed clock so ages and ``generated_at`` are deterministic.
    --json          Machine-readable JSON instead of human-readable text.

Exit code: 0 always, except 1 when the DB file exists but cannot be read.
This is a reporting tool, not a gate — a future CI quality gate could be
built on top of the ``--json`` output without changing this script; the
publication policy stays report-only until the specification's open decisions
are approved.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parents[2]

# The package is not installed in the venv (pytest injects src/ via pythonpath;
# scripts bootstrap it the same way, see scripts/generate_catalog.py).
sys.path.insert(0, str(REPO_ROOT / "src"))

from egg_n_bacon_housing.config import Settings  # noqa: E402
from egg_n_bacon_housing.utils.bronze import (  # noqa: E402
    FUTURE_FETCHED_AT,
    MANIFEST_FILENAME,
    STALE_WARN_DAYS,
    manifest_fetch_age,
)
from egg_n_bacon_housing.utils.data_quality import (  # noqa: E402
    DataQualityCollector,
    QualitySnapshot,
)
from egg_n_bacon_housing.utils.publication_health import (  # noqa: E402
    CandidateRelease,
    PublicationPolicy,
    SourceHealth,
    evaluate_publication,
    unapproved_policy,
)

QUARANTINE_DIR = "_quarantine"
# Validation-gateway quarantine names: <entity>_<YYYYMMDD>_<HHMMSS>.parquet
# (the gateway may also insert a `_sample` tag before the timestamp, which
# stays part of the parsed entity name). The current gateway layout is nested —
# ``_quarantine/<dataset>/<run_id>.parquet`` — and is scanned too, so an
# unread flat-only scan can no longer report "nothing quarantined".
_QUARANTINE_TS = re.compile(r"^(?P<entity>.+)_(?P<ts>\d{8}_\d{6})$")
_QUARANTINE_RUN_ID = re.compile(r"^(?P<ts>\d{8}T\d{6})")

# Release manifests written by scripts/export_app_data.py and
# scripts/v2_observed.py. Only identity/range/asset metadata is read from them:
# never payload bytes, never column lists (they name person-level fields).
LEGACY_RELEASE_FILE = "dashboard-release.json"
V2_RELEASE_FILE = "dashboard-release-v2.json"

_SECONDS_PER_DAY = 86400.0
_LAYER_ORDER = ("bronze", "silver", "gold", "platinum", "platinum_metrics")


# ---------------------------------------------------------------------------
# Read-only DB access
# ---------------------------------------------------------------------------


def _connect_readonly(db_path: Path) -> sqlite3.Connection:
    """Open the quality DB in SQLite read-only mode; no file is ever created."""
    uri = db_path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def _load_run_snapshots(db_path: Path) -> list[dict[str, Any]]:
    """All snapshots ordered per (dataset, stage) by insertion id (id = time order)."""
    if not db_path.exists():
        return []
    conn = _connect_readonly(db_path)
    try:
        rows = conn.execute(
            "SELECT id, timestamp, dataset_name, stage, input_rows, output_rows, "
            "duplicate_count, null_percentage, column_count, source "
            "FROM run_snapshots ORDER BY dataset_name, stage, id"
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_dict(row) for row in rows]


def _load_baselines(db_path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Stored Welford baselines keyed by (dataset_name, stage)."""
    if not db_path.exists():
        return {}
    conn = _connect_readonly(db_path)
    try:
        rows = conn.execute(
            "SELECT dataset_name, stage, mean_rows, std_rows, mean_null_pct, "
            "std_null_pct, sample_count, last_updated FROM historical_baselines"
        ).fetchall()
    finally:
        conn.close()
    return {
        (row["dataset_name"], row["stage"]): _row_to_dict(row)  # type: ignore[index]
        for row in rows
    }


def _read_only_collector(db_path: Path) -> DataQualityCollector:
    """Collector shim that reuses the exact production anomaly logic read-only.

    ``__new__`` skips ``_init_db`` (which would create the file/tables when
    missing). ``check_anomaly``/``get_baseline`` only run SELECTs against the
    existing DB, so reporting never mutates anything.
    """
    collector = DataQualityCollector.__new__(DataQualityCollector)
    collector.db_path = db_path
    return collector


def _snapshot_from_row(row: dict[str, Any]) -> QualitySnapshot:
    """Rebuild the snapshot dataclass the anomaly check expects (schema-free)."""
    return QualitySnapshot(
        timestamp=str(row["timestamp"]),
        dataset_name=str(row["dataset_name"]),
        input_rows=int(row["input_rows"]),
        output_rows=int(row["output_rows"]),
        duplicate_count=int(row["duplicate_count"]),
        null_percentage=float(row["null_percentage"]),
        columns=[],  # column names are not persisted; check_anomaly ignores them
        data_types={},
        source=str(row["source"] or "unknown"),
        stage=str(row["stage"]),
    )


# ---------------------------------------------------------------------------
# Report sections
# ---------------------------------------------------------------------------


def _group_snapshots(
    snapshots: list[dict[str, Any]],
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in snapshots:  # already sorted by (dataset, stage, id)
        groups.setdefault((str(row["dataset_name"]), str(row["stage"])), []).append(row)
    return groups


def _selected(name: str, dataset_filter: str | None) -> bool:
    return dataset_filter is None or dataset_filter.lower() in name.lower()


def _build_trends(
    groups: dict[tuple[str, str], list[dict[str, Any]]],
    baselines: dict[tuple[str, str], dict[str, Any]],
    db_path: Path,
    dataset_filter: str | None,
) -> list[dict[str, Any]]:
    """Latest snapshot per dataset+stage vs baseline, with anomaly flags."""
    collector = _read_only_collector(db_path)
    trends: list[dict[str, Any]] = []
    for (name, stage), snaps in sorted(groups.items()):
        if not _selected(name, dataset_filter):
            continue
        latest = snaps[-1]
        baseline = baselines.get((name, stage))
        anomalies: list[str] = []
        if baseline is not None:
            # Same evaluation the pipeline runs on write (3σ or >50% row change).
            anomalies = collector.check_anomaly(_snapshot_from_row(latest))
        trends.append(
            {
                "dataset": name,
                "stage": stage,
                "snapshot_count": len(snaps),
                "latest": {
                    "timestamp": latest["timestamp"],
                    "rows": latest["output_rows"],
                    "input_rows": latest["input_rows"],
                    "null_pct": latest["null_percentage"],
                    "duplicates": latest["duplicate_count"],
                    "columns": latest["column_count"],
                    "source": latest["source"],
                },
                "baseline": baseline,
                "anomalies": anomalies,
                "flagged": bool(anomalies),
            }
        )
    return trends


def _build_deltas(
    groups: dict[tuple[str, str], list[dict[str, Any]]],
    dataset_filter: str | None,
) -> list[dict[str, Any]]:
    """Latest vs previous snapshot per dataset+stage; catches collapse-to-zero."""
    deltas: list[dict[str, Any]] = []
    for (name, stage), snaps in sorted(groups.items()):
        if not _selected(name, dataset_filter):
            continue
        latest = snaps[-1]
        latest_out = int(latest["output_rows"])
        if len(snaps) < 2:
            deltas.append(
                {
                    "dataset": name,
                    "stage": stage,
                    "previous_rows": None,
                    "previous_at": None,
                    "latest_rows": latest_out,
                    "latest_at": latest["timestamp"],
                    "row_delta": None,
                    "pct_change": None,
                    "collapse_to_zero": False,
                }
            )
            continue
        previous = snaps[-2]
        previous_rows = int(previous["output_rows"])
        row_delta = latest_out - previous_rows
        pct = row_delta / previous_rows * 100 if previous_rows else None
        deltas.append(
            {
                "dataset": name,
                "stage": stage,
                "previous_rows": previous_rows,
                "previous_at": previous["timestamp"],
                "latest_rows": latest_out,
                "latest_at": latest["timestamp"],
                "row_delta": row_delta,
                "pct_change": round(pct, 1) if pct is not None else None,
                "collapse_to_zero": latest_out == 0 and previous_rows > 0,
            }
        )
    return deltas


def _parquet_rows(path: Path) -> int | None:
    """Row count from parquet metadata only (no data read); None when unreadable."""
    try:
        return pq.ParquetFile(path).metadata.num_rows
    except Exception:  # unreadable quarantine file must not kill the report
        return None


def _quarantine_identity(path: Path, quarantine_dir: Path) -> tuple[str, str]:
    """Resolve ``(entity, newest_timestamp)`` for one quarantine parquet.

    Supports both recorded layouts: the current gateway layout
    ``_quarantine/<dataset>/<run_id>.parquet`` (entity = dataset directory,
    timestamp from the run id) and the older flat
    ``_quarantine/<entity>_<YYYYMMDD>_<HHMMSS>.parquet``. ``newest`` is
    normalised to ``YYYYMMDD_HHMMSS`` so both layouts sort together, and is
    empty when no timestamp can be parsed (sorted last, never guessed).
    """
    relative = path.relative_to(quarantine_dir)
    if len(relative.parts) > 1:
        entity = "/".join(relative.parts[:-1])
    else:
        legacy = _QUARANTINE_TS.match(path.stem)
        if legacy:
            return legacy.group("entity"), legacy.group("ts")
        entity = path.stem
    run_id = _QUARANTINE_RUN_ID.match(path.stem)
    return entity, run_id.group("ts").replace("T", "_") if run_id else ""


def _layer_published_rows(layer_dir: Path, dataset_filter: str | None) -> tuple[int, int]:
    """Rows and unreadable-file count for one layer's non-quarantine parquets.

    Parquet metadata only — no data is read. The same ``dataset_filter`` that
    scopes quarantine entities also scopes this denominator (matched on the
    parquet stem), so a filtered report compares like with like.
    """
    rows = 0
    unreadable = 0
    for path in sorted(layer_dir.rglob("*.parquet")):
        if QUARANTINE_DIR in path.relative_to(layer_dir).parts:
            continue
        if not _selected(path.stem, dataset_filter):
            continue
        count = _parquet_rows(path)
        if count is None:
            unreadable += 1
        else:
            rows += count
    return rows, unreadable


def _scan_quarantine_layer(
    layer: str, layer_dir: Path, dataset_filter: str | None
) -> list[dict[str, Any]]:
    """Group one layer's ``_quarantine/`` parquets per entity (both layouts)."""
    quarantine_dir = layer_dir / QUARANTINE_DIR
    if not quarantine_dir.is_dir():
        return []
    groups: dict[str, dict[str, Any]] = {}
    for path in sorted(quarantine_dir.rglob("*.parquet")):
        entity, newest = _quarantine_identity(path, quarantine_dir)
        if not _selected(entity, dataset_filter):
            continue
        group = groups.setdefault(
            entity, {"layer": layer, "entity": entity, "files": 0, "rows": 0, "newest": ""}
        )
        group["files"] += 1
        rows = _parquet_rows(path)
        if rows is None:
            group["unreadable_files"] = group.get("unreadable_files", 0) + 1
        else:
            group["rows"] += rows
        group["newest"] = max(group["newest"], newest)
    return list(groups.values())


RATE_BASIS = (
    "per layer only: quarantine rows vs that same layer's published parquet rows. "
    "Cross-layer totals are NOT a rate denominator because the medallion layers "
    "carry the same pipeline data (summing them would double-count)."
)


def _layer_rate(
    layer: str, layer_dir: Path, dataset_filter: str | None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """One layer's quarantine entries plus its own comparable rate block.

    The numerator (quarantine rows) and denominator (published rows) come from
    the same layer and the same ``dataset_filter`` scope. The rate is reported
    as ``None``/unknown when either side has an unreadable parquet — an
    incomplete numerator must never look measured — or when the denominator is
    empty.
    """
    entries = _scan_quarantine_layer(layer, layer_dir, dataset_filter)
    published_rows, published_unreadable = _layer_published_rows(layer_dir, dataset_filter)
    quarantine_rows = sum(entry["rows"] for entry in entries)
    unreadable_quarantine = sum(entry.get("unreadable_files", 0) for entry in entries)
    denominator = published_rows + quarantine_rows
    if unreadable_quarantine:
        rate_reason = "unreadable-quarantine-files"  # incomplete numerator
    elif published_unreadable:
        rate_reason = "unreadable-published-files"  # incomplete denominator
    elif published_rows == 0:
        rate_reason = "no-published-rows"  # nothing comparable in this layer
    elif denominator == 0:
        rate_reason = "empty"
    else:
        rate_reason = "measured"
    rate_measured = rate_reason == "measured"
    block: dict[str, Any] = {
        "layer": layer,
        "quarantine_files": sum(entry["files"] for entry in entries),
        "quarantine_rows": quarantine_rows,
        "quarantine_entities": len(entries),
        "unreadable_quarantine_files": unreadable_quarantine,
        "published_rows": published_rows,
        "unreadable_published_files": published_unreadable,
        "denominator_rows": denominator if rate_measured else None,
        "rate_measured": rate_measured,
        "rate_reason": rate_reason,
        # Unknown (None) when either side is incomplete — never 0.0.
        "quarantine_rate": (quarantine_rows / denominator) if rate_measured else None,
    }
    return entries, block


def _scan_quarantine(
    layer_paths: dict[str, Path], dataset_filter: str | None, top: int
) -> dict[str, Any]:
    """Quarantine summary across all layers: totals, top-N entities, per-layer rates."""
    entries: list[dict[str, Any]] = []
    layer_rates: list[dict[str, Any]] = []
    for layer in _LAYER_ORDER:
        layer_entries, block = _layer_rate(layer, layer_paths[layer], dataset_filter)
        entries.extend(layer_entries)
        layer_rates.append(block)
    # Newest first; unparsed timestamps sort last.
    entries.sort(key=lambda e: (e["newest"], e["entity"]), reverse=True)
    shown = entries[: max(top, 0)]
    return {
        "total_entities": len(entries),
        "total_files": sum(e["files"] for e in entries),
        "total_rows": sum(e["rows"] for e in entries),
        "total_unreadable_files": sum(e.get("unreadable_files", 0) for e in entries),
        "rate_basis": RATE_BASIS,
        "layers": layer_rates,
        "shown": len(shown),
        "entities": shown,
    }


def _parse_iso_utc(raw: str) -> datetime | None:
    """Parse an ISO-8601 timestamp, assuming UTC when naive (mirrors utils.bronze)."""
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _freshness_row(
    bronze_dir: Path,
    name: str,
    *,
    manifest_entry: dict[str, Any] | None,
    threshold: int | None,
    clock: datetime,
) -> dict[str, Any]:
    """One manifest entry's freshness row (state, flag, status and age).

    Uses the shared ``manifest_fetch_age`` reader — the same semantics as the
    pipeline's cache-hit warning and ``--stale-only`` selection (R10a) — so
    ``future``/``unknown`` timestamps are never rendered as fresh.
    """
    age = manifest_fetch_age(bronze_dir, name, now=clock)
    row: dict[str, Any] = {
        "name": name,
        "threshold_days": threshold,
        "threshold_kind": "observability" if threshold is not None else None,
        "required": None,  # undeclared: requiredness needs an approved policy
        "source": age.source,
        "problem": age.problem,
        "fetched_at": manifest_entry.get("fetched_at") if manifest_entry is not None else None,
        "age_days": None if age.age_days is None else round(age.age_days, 1),
    }
    if manifest_entry is None:
        parquet_present = (bronze_dir / f"{name}.parquet").exists()
        row.update(
            state="unknown",
            flagged=parquet_present,
            status=(
                "missing manifest entry (parquet present)" if parquet_present else "never fetched"
            ),
        )
    elif age.problem is not None:
        row.update(
            state="unknown",
            flagged=True,
            status=(
                "future fetched_at (age unknown)"
                if age.problem == FUTURE_FETCHED_AT
                else "unreadable fetched_at"
            ),
        )
    else:
        stale = threshold is not None and age.age_days is not None and age.age_days > threshold
        row.update(
            state="stale" if stale else "fresh",
            flagged=stale,
            status="stale" if stale else "ok",
        )
    return row


def _scan_freshness(
    bronze_dir: Path, dataset_filter: str | None, *, now: datetime | None = None
) -> dict[str, Any]:
    """Age every manifest entry, flagging stale / missing ones per STALE_WARN_DAYS."""
    clock = now or datetime.now(UTC)
    manifest_path = bronze_dir / MANIFEST_FILENAME
    notes: list[str] = []
    manifest: dict[str, Any] = {}
    if manifest_path.exists():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            notes.append(f"manifest unreadable ({exc})")
            loaded = {}
        if not isinstance(loaded, dict) or not all(isinstance(v, dict) for v in loaded.values()):
            notes.append("manifest has an unexpected shape — ignored")
            loaded = {}
        manifest = loaded
    else:
        notes.append("manifest not found — no bronze fetch metadata recorded yet")

    entries = [
        _freshness_row(
            bronze_dir,
            name,
            manifest_entry=manifest.get(name),
            threshold=STALE_WARN_DAYS.get(name),
            clock=clock,
        )
        for name in sorted(set(manifest) | set(STALE_WARN_DAYS))
        if _selected(name, dataset_filter)
    ]
    # Flagged entries first, then alphabetical.
    entries.sort(key=lambda e: (not e["flagged"], str(e["name"])))
    return {
        "manifest_path": str(manifest_path),
        "manifest_exists": manifest_path.exists(),
        "measured": manifest_path.exists() and bool(manifest),
        "notes": notes,
        "entries": entries,
    }


def _read_json_object(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read one JSON object, returning ``(data, problem)``; never raises."""
    if not path.exists():
        return None, "not found"
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"unreadable ({exc})"
    if not isinstance(loaded, dict):
        return None, "unexpected shape (not a JSON object)"
    return loaded, None


def _nested_mapping(payload: dict[str, Any], key: str) -> dict[str, Any]:
    """Return ``payload[key]`` when it is a JSON object, else an empty mapping."""
    value = payload.get(key)
    return value if isinstance(value, dict) else {}


def _release_assets(payload: dict[str, Any], app_data_dir: Path) -> dict[str, Any]:
    """Published asset count plus any recorded path that is missing on disk."""
    assets = payload.get("assets")
    if not isinstance(assets, list):
        return {"count": None, "missing": []}
    recorded = [a for a in assets if isinstance(a, dict) and isinstance(a.get("path"), str)]
    missing = [str(a["path"]) for a in recorded if not (app_data_dir / str(a["path"])).exists()]
    return {"count": len(recorded), "missing": missing}


def _legacy_release_record(path: Path, app_data_dir: Path) -> dict[str, Any]:
    """Identity + observation range from the legacy dashboard release manifest."""
    payload, problem = _read_json_object(path)
    if payload is None:
        return {"kind": "legacy", "path": str(path), "measured": False, "problem": problem}
    observation = _nested_mapping(payload, "observationRange")
    trailing = _nested_mapping(payload, "trailingMonth")
    provenance = _nested_mapping(payload, "provenance")
    recorded_sources = provenance.get("sources")
    source_records: list[dict[str, Any]] = (
        [s for s in recorded_sources if isinstance(s, dict)]
        if isinstance(recorded_sources, list)
        else []
    )
    return {
        "kind": "legacy",
        "path": str(path),
        "measured": True,
        "schema_version": payload.get("schemaVersion"),
        "generation": payload.get("generation"),
        "generated_at": payload.get("generatedAt"),
        "cutoff_month": observation.get("endMonth") or trailing.get("lastCompleteMonth"),
        "cutoff_source": trailing.get("resolvedFrom"),
        "observation_start": observation.get("startMonth"),
        "observation_complete_year": observation.get("completeYear"),
        "method_version": None,
        "assets": _release_assets(payload, app_data_dir),
        # Only identity and size: never the recorded column lists (they name
        # person-level fields such as addresses) and never payload rows.
        "inputs": [{"name": s.get("name"), "rows": s.get("rows")} for s in source_records],
    }


def _v2_release_record(path: Path, app_data_dir: Path) -> dict[str, Any]:
    """Identity + cutoff from the independent observed release manifest."""
    payload, problem = _read_json_object(path)
    if payload is None:
        return {"kind": "v2", "path": str(path), "measured": False, "problem": problem}
    identity = _nested_mapping(payload, "identity")
    identity_inputs = identity.get("inputs")
    input_names = (
        sorted(str(name) for name in identity_inputs) if isinstance(identity_inputs, dict) else []
    )
    scope_status = payload.get("scopeStatus")
    return {
        "kind": "v2",
        "path": str(path),
        "measured": True,
        "schema_version": payload.get("schemaVersion"),
        "generation": payload.get("generation"),
        "generated_at": payload.get("generatedAt"),
        "cutoff_month": payload.get("cutoffMonth"),
        "cutoff_source": payload.get("cutoffSource"),
        "observation_start": None,
        "observation_complete_year": None,
        "method_version": payload.get("methodVersion"),
        "assets": _release_assets(payload, app_data_dir),
        "scope_status": scope_status if isinstance(scope_status, dict) else None,
        "inputs": input_names,
    }


def _scan_app_metadata(app_data_dir: Path | None) -> dict[str, Any]:
    """Release identity/observation metadata; payload bytes are never opened."""
    if app_data_dir is None:
        return {
            "dir": None,
            "measured": False,
            "notes": ["app data dir not supplied — release metadata not scanned"],
            "releases": [],
        }
    notes: list[str] = []
    if not app_data_dir.is_dir():
        return {
            "dir": str(app_data_dir),
            "measured": False,
            "notes": ["app data dir not found — release metadata unknown"],
            "releases": [],
        }
    releases = [
        _legacy_release_record(app_data_dir / LEGACY_RELEASE_FILE, app_data_dir),
        _v2_release_record(app_data_dir / V2_RELEASE_FILE, app_data_dir),
    ]
    for release in releases:
        if not release["measured"]:
            notes.append(f"{release['kind']} release: {release.get('problem')}")
        elif release["assets"]["missing"]:
            notes.append(
                f"{release['kind']} release: {len(release['assets']['missing'])} recorded "
                "asset(s) missing on disk"
            )
    return {
        "dir": str(app_data_dir),
        "measured": any(r["measured"] for r in releases),
        "notes": notes,
        "releases": releases,
    }


def _source_health(freshness: dict[str, Any]) -> list[SourceHealth]:
    """Map manifest freshness entries onto the shared policy signal type."""
    return [
        SourceHealth(
            name=str(entry["name"]),
            state=str(entry["state"]),
            age_days=entry["age_days"],
            source=entry.get("source"),
            fetched_at=(str(entry["fetched_at"]) if entry.get("fetched_at") else None),
            problem=entry.get("problem"),
            threshold_days=entry.get("threshold_days"),
            threshold_kind=str(entry.get("threshold_kind") or "observability"),
            required=None,  # undeclared until a policy is approved
        )
        for entry in freshness["entries"]
    ]


def _candidate_from_release(release: dict[str, Any]) -> CandidateRelease | None:
    if not release.get("measured"):
        return None
    return CandidateRelease(
        kind=str(release["kind"]),
        generation=release.get("generation"),
        cutoff_month=release.get("cutoff_month"),
        cutoff_source=release.get("cutoff_source"),
        generated_at=release.get("generated_at"),
        method_version=release.get("method_version"),
    )


def _health_prerequisites(
    *,
    quality_db: dict[str, Any],
    freshness: dict[str, Any],
    measured_releases: list[dict[str, Any]],
) -> list[str]:
    """Missing inputs behind the health view (each named, none assumed present)."""
    prerequisites: list[str] = []
    if not quality_db["exists"]:
        prerequisites.append("quality_metrics.db missing — row counts/missingness unknown")
    if not freshness["measured"]:
        prerequisites.append("bronze manifest missing/empty — source fetch ages unknown")
    if not measured_releases:
        prerequisites.append("no release metadata — generation and observation cutoff unknown")
    for release in measured_releases:
        missing_assets = release["assets"]["missing"]
        if missing_assets:
            prerequisites.append(
                f"{release['kind']} release: {len(missing_assets)} recorded asset(s) missing"
            )
    return prerequisites


def _health_unknowns(*, freshness: dict[str, Any], missingness: list[dict[str, Any]]) -> list[str]:
    """Every signal this report could not measure. Unmeasured is never healthy."""
    unknowns = [
        "join/coordinate coverage (never persisted by an existing output)",
        "source requiredness (undeclared without an approved policy)",
        "publication freshness limits (unapproved)",
        "unknown-age publication behavior (unapproved)",
        "override authority (unapproved)",
    ]
    if not all(entry.get("age_days") is not None for entry in freshness["entries"]):
        unknowns.append("some source fetch ages (missing/unreadable/future manifest timestamps)")
    if not all(entry["nulls_measured"] for entry in missingness):
        unknowns.append("some missingness values")
    return unknowns


def _build_publication_health(
    *,
    now: datetime,
    clock_injected: bool,
    app_metadata: dict[str, Any],
    freshness: dict[str, Any],
    trends: list[dict[str, Any]],
    deltas: list[dict[str, Any]],
    quarantine: dict[str, Any],
    quality_db: dict[str, Any],
    policy: PublicationPolicy,
) -> dict[str, Any]:
    """Assemble the publication-health view from existing metadata/quality outputs.

    Every signal is either measured from a recorded artefact or explicitly
    ``unknown`` with a reason. No signal defaults to a healthy value.
    """
    sources = _source_health(freshness)
    releases = app_metadata["releases"]
    measured_releases = [r for r in releases if r.get("measured")]
    candidates = [c for c in (_candidate_from_release(r) for r in measured_releases) if c]

    source_states: dict[str, list[str]] = {"fresh": [], "stale": [], "unknown": []}
    for signal in sources:
        source_states.setdefault(signal.state, []).append(signal.name)

    row_counts = []
    for delta in deltas:
        row_counts.append(
            {
                "dataset": delta["dataset"],
                "stage": delta["stage"],
                "at": delta["latest_at"],
                "input_rows": delta.get("previous_rows"),
                "output_rows": delta["latest_rows"],
                "row_delta": delta["row_delta"],
                "pct_change": delta["pct_change"],
                "collapse_to_zero": delta["collapse_to_zero"],
            }
        )
    missingness = [
        {
            "dataset": t["dataset"],
            "stage": t["stage"],
            "at": t["latest"]["timestamp"],
            "null_pct": t["latest"]["null_pct"],
            "nulls_measured": t["latest"]["null_pct"] is not None,
        }
        for t in trends
    ]

    observations: list[str] = []
    for release in measured_releases:
        observations.append(
            "release {kind}: generation {gen}, cutoff {cutoff} ({source}), generated {at}".format(
                kind=release["kind"],
                gen=release.get("generation") or "unrecorded",
                cutoff=release.get("cutoff_month") or "unrecorded",
                source=release.get("cutoff_source") or "unrecorded",
                at=release.get("generated_at") or "unrecorded",
            )
        )

    policies = []
    for candidate in candidates or [None]:
        verdict = evaluate_publication(policy, sources=sources, candidate=candidate)
        policies.append(
            {
                "release": candidate.kind if candidate is not None else None,
                **verdict.as_dict(),
            }
        )

    join_coverage = {
        "measured": False,
        "value": None,
        "reason": (
            "no persisted join/coordinate-coverage metric; the geocoding coverage gates "
            "log only, so this is unknown rather than satisfied"
        ),
    }

    return {
        "clock": {
            "now": now.isoformat(timespec="seconds"),
            "injected": clock_injected,
        },
        "app_data_dir": app_metadata["dir"],
        "release_metadata": {
            "measured": app_metadata["measured"],
            "notes": app_metadata["notes"],
            "releases": releases,
        },
        "observation": _observation_view(measured_releases),
        "generation": _generation_view(measured_releases),
        "sources": {
            "measured": freshness["measured"],
            "count": len(sources),
            "threshold_kind": "observability (STALE_WARN_DAYS — not a publication SLA)",
            "fresh": sorted(source_states.get("fresh", [])),
            "stale": sorted(source_states.get("stale", [])),
            "unknown": sorted(source_states.get("unknown", [])),
            "entries": [
                {
                    "name": s.name,
                    "state": s.state,
                    "age_days": s.age_days,
                    "source": s.source,
                    "fetched_at": s.fetched_at,
                    "problem": s.problem,
                    "threshold_days": s.threshold_days,
                    "threshold_kind": s.threshold_kind,
                    "required": s.required,
                }
                for s in sources
            ],
        },
        "row_counts": {
            "measured": quality_db["exists"],
            "datasets": row_counts,
            "collapsed": [
                f"{d['dataset']} [{d['stage']}]" for d in deltas if d["collapse_to_zero"]
            ],
        },
        "missingness": {
            "measured": bool(missingness),
            "datasets": missingness,
        },
        "quarantine": {
            "files": quarantine["total_files"],
            "rows": quarantine["total_rows"],
            "unreadable_files": quarantine["total_unreadable_files"],
            "rate_basis": quarantine["rate_basis"],
            "by_layer": quarantine["layers"],
        },
        "join_coverage": join_coverage,
        "prerequisites": _health_prerequisites(
            quality_db=quality_db,
            freshness=freshness,
            measured_releases=measured_releases,
        ),
        "unknowns": _health_unknowns(freshness=freshness, missingness=missingness),
        "policies": policies,
        "observations": observations,
    }


def _first_recorded(releases: list[dict[str, Any]], key: str) -> Any:
    """First non-null value of ``key`` across releases (order-independent facts)."""
    return next((r[key] for r in releases if r.get(key) is not None), None)


def _observation_view(releases: list[dict[str, Any]]) -> dict[str, Any]:
    """Observation cutoff/window from the recorded release metadata."""
    if not releases:
        return {
            "measured": False,
            "cutoff_month": None,
            "cutoff_source": None,
            "start_month": None,
            "complete_year": None,
            "reason": "no release metadata recorded",
        }
    primary = releases[-1]
    return {
        "measured": True,
        "cutoff_month": primary.get("cutoff_month"),
        "cutoff_source": primary.get("cutoff_source"),
        # Only the legacy manifest records the observation window; a release that
        # omits it is not evidence that the window is unknown.
        "start_month": _first_recorded(releases, "observation_start"),
        "complete_year": _first_recorded(releases, "observation_complete_year"),
        "per_release": [
            {
                "kind": r["kind"],
                "cutoff_month": r.get("cutoff_month"),
                "cutoff_source": r.get("cutoff_source"),
            }
            for r in releases
        ],
        "reason": None,
    }


def _generation_view(releases: list[dict[str, Any]]) -> dict[str, Any]:
    """Output generation identity from the recorded release metadata."""
    if not releases:
        return {"measured": False, "generations": [], "reason": "no release metadata recorded"}
    return {
        "measured": True,
        "generations": [
            {
                "kind": r["kind"],
                "generation": r.get("generation"),
                "schema_version": r.get("schema_version"),
                "generated_at": r.get("generated_at"),
                "method_version": r.get("method_version"),
                "assets": r["assets"],
            }
            for r in releases
        ],
        "reason": None,
    }


def build_report(
    db_path: Path,
    layer_paths: dict[str, Path],
    dataset: str | None = None,
    top: int = 10,
    *,
    now: datetime | None = None,
    app_data_dir: Path | None = None,
    publication_policy: PublicationPolicy | None = None,
) -> dict[str, Any]:
    """Assemble the full report dict (all sections + a flat flag summary).

    Args:
        db_path: Quality SQLite DB (read-only).
        layer_paths: Resolved medallion layer directories.
        dataset: Optional substring filter.
        top: Quarantine entities to list.
        now: Fixed clock for deterministic reports; defaults to current UTC.
        app_data_dir: Directory holding the release manifests (never payloads).
        publication_policy: Requirements to evaluate; defaults to the shipped
            unapproved report-only policy.
    """
    clock = now or datetime.now(UTC)
    policy = publication_policy if publication_policy is not None else unapproved_policy()
    snapshots = _load_run_snapshots(db_path)
    baselines = _load_baselines(db_path)
    groups = _group_snapshots(snapshots)

    trends = _build_trends(groups, baselines, db_path, dataset)
    deltas = _build_deltas(groups, dataset)
    quarantine = _scan_quarantine(layer_paths, dataset, top)
    freshness = _scan_freshness(layer_paths["bronze"], dataset, now=clock)
    app_metadata = _scan_app_metadata(app_data_dir)

    timestamps = [str(s["timestamp"]) for s in snapshots if s["timestamp"]]
    quality_db = {
        "path": str(db_path),
        "exists": db_path.exists(),
        "snapshot_count": len(snapshots),
        "dataset_count": len({name for name, _ in groups}),
        "first_snapshot_at": min(timestamps) if timestamps else None,
        "last_snapshot_at": max(timestamps) if timestamps else None,
    }
    report: dict[str, Any] = {
        "generated_at": clock.isoformat(timespec="seconds"),
        "quality_db": quality_db,
        "trends": trends,
        "deltas": deltas,
        "quarantine": quarantine,
        "freshness": freshness,
        "publication_health": _build_publication_health(
            now=clock,
            clock_injected=now is not None,
            app_metadata=app_metadata,
            freshness=freshness,
            trends=trends,
            deltas=deltas,
            quarantine=quarantine,
            quality_db=quality_db,
            policy=policy,
        ),
        "flags": {
            "anomalous_datasets": [
                f"{t['dataset']} [{t['stage']}]" for t in trends if t["flagged"]
            ],
            "collapsed_datasets": [
                f"{d['dataset']} [{d['stage']}]" for d in deltas if d["collapse_to_zero"]
            ],
            "stale_bronze": [e["name"] for e in freshness["entries"] if e["flagged"]],
            "quarantine_files": quarantine["total_files"],
            "quarantine_rows": quarantine["total_rows"],
        },
    }
    return report


# ---------------------------------------------------------------------------
# Human-readable formatting
# ---------------------------------------------------------------------------


def _fmt_int(value: Any) -> str:
    return f"{int(value):,}"


def _format_trends(trends: list[dict[str, Any]]) -> list[str]:
    lines = ["── Snapshot trends (latest vs baseline) " + "─" * 30]
    if not trends:
        lines.append("  (no snapshots found)")
    for trend in trends:
        latest = trend["latest"]
        lines.append(f"{trend['dataset']} [{trend['stage']}]  snapshots={trend['snapshot_count']}")
        lines.append(
            f"  latest : {latest['timestamp']} | rows={_fmt_int(latest['rows'])}"
            f" | input={_fmt_int(latest['input_rows'])} | nulls={latest['null_pct']}%"
            f" | dups={latest['duplicates']} | cols={latest['columns']}"
        )
        baseline = trend["baseline"]
        if baseline is None:
            lines.append("  baseline: (none)")
        else:
            lines.append(
                f"  baseline: rows={baseline['mean_rows']:,.1f} ±{baseline['std_rows']:,.1f}"
                f" | nulls={baseline['mean_null_pct']:.2f}% ±{baseline['std_null_pct']:.2f}"
                f" | samples={baseline['sample_count']} | updated {baseline['last_updated']}"
            )
        if trend["flagged"]:
            for anomaly in trend["anomalies"]:
                lines.append(f"  ⚠ ANOMALY: {anomaly}")
        else:
            lines.append("  ✓ no anomalies")
    return lines


def _format_deltas(deltas: list[dict[str, Any]]) -> list[str]:
    lines = ["── Row-count deltas (latest vs previous) " + "─" * 28]
    if not deltas:
        lines.append("  (no snapshots found)")
    for delta in deltas:
        label = f"{delta['dataset']} [{delta['stage']}]"
        if delta["previous_rows"] is None:
            lines.append(f"  {label}: (single snapshot; rows={_fmt_int(delta['latest_rows'])})")
            continue
        arrow = (
            f"{_fmt_int(delta['latest_rows'])} ← {_fmt_int(delta['previous_rows'])}"
            f" ({delta['row_delta']:+,}, {delta['pct_change']:+.1f}%)"
        )
        marker = "  ⚠ COLLAPSE TO ZERO" if delta["collapse_to_zero"] else ""
        lines.append(f"  {label}: {arrow}{marker}")
    return lines


def _format_quarantine(quarantine: dict[str, Any], top: int) -> list[str]:
    lines = [f"── Quarantine (top {top} entities by newest file) " + "─" * 20]
    if quarantine["total_files"] == 0:
        lines.append("  (no quarantine files found under the layer dirs)")
    for entry in quarantine["entities"]:
        unreadable = entry.get("unreadable_files", 0)
        rows = "?" if unreadable and unreadable == entry["files"] else _fmt_int(entry["rows"])
        newest = entry["newest"] or "(unparsed name)"
        lines.append(
            f"  {entry['layer']:<16} {entry['entity']:<40} files={entry['files']}"
            f"  rows={rows}  newest={newest}"
        )
    if quarantine["total_entities"] > quarantine["shown"]:
        lines.append(f"  … {quarantine['total_entities'] - quarantine['shown']} more entity(ies)")
    totals = (
        f"  total: {quarantine['total_files']} file(s), {_fmt_int(quarantine['total_rows'])} row(s)"
    )
    if quarantine["total_unreadable_files"]:
        totals += f", {quarantine['total_unreadable_files']} unreadable"
    lines.append(totals)
    return lines


def _format_freshness(freshness: dict[str, Any]) -> list[str]:
    lines = [f"── Bronze freshness ({freshness['manifest_path']}) " + "─" * 18]
    for note in freshness["notes"]:
        lines.append(f"  note: {note}")
    if freshness["manifest_exists"] and not freshness["entries"]:
        lines.append("  (manifest is empty)")
    for entry in freshness["entries"]:
        name = str(entry["name"])
        if entry["status"] == "stale":
            lines.append(
                f"  ⚠ {name}: {entry['age_days']}d old (threshold {entry['threshold_days']}d)"
                f" — STALE; refresh with: main.py --refresh {name}"
            )
        elif entry["status"] == "ok":
            suffix = (
                ""
                if entry["threshold_days"] is None
                else f" (threshold {entry['threshold_days']}d)"
            )
            lines.append(f"  {name}: {entry['age_days']}d old{suffix}")
        else:
            lines.append(f"  ⚠ {name}: {entry['status']}")
    return lines


def _format_quarantine_rates(quarantine: dict[str, Any]) -> list[str]:
    """Per-layer quarantine rates; totals are never used as a rate denominator."""
    lines = [
        f"  quarantine       : {quarantine['files']} file(s) /"
        f" {_fmt_int(quarantine['rows'])} row(s) — {quarantine['rate_basis']}"
    ]
    for layer in quarantine["by_layer"]:
        if not layer["quarantine_files"] and not layer["published_rows"]:
            continue
        if layer["rate_measured"]:
            rate = (
                f"{layer['quarantine_rate'] * 100:.2f}% of"
                f" {_fmt_int(layer['denominator_rows'])} row(s)"
            )
        else:
            rate = f"unknown ({layer['rate_reason']})"
        lines.append(
            f"    {layer['layer']:<18} {layer['quarantine_files']} file(s) /"
            f" {_fmt_int(layer['quarantine_rows'])} row(s) | rate {rate}"
        )
    return lines


def _format_publication_health(health: dict[str, Any]) -> list[str]:
    """Format the publication-health section; unmeasured values print as unknown."""
    lines = ["── Publication health (R10c/R10d, report-only) " + "─" * 21]
    clock = health["clock"]
    lines.append(
        f"  clock            : {clock['now']} ({'injected' if clock['injected'] else 'wall-clock'})"
    )
    observation = health["observation"]
    if not observation["measured"]:
        lines.append(f"  observation      : unknown — {observation['reason']}")
    else:
        lines.append(
            f"  observation      : cutoff {observation['cutoff_month'] or 'unrecorded'}"
            f" ({observation['cutoff_source'] or 'unrecorded source'})"
            f" | window {observation['start_month'] or '?'} → "
            f"{observation['cutoff_month'] or '?'}"
            f" | complete year {observation['complete_year'] or 'unknown'}"
        )
    generation = health["generation"]
    if not generation["measured"]:
        lines.append(f"  generation       : unknown — {generation['reason']}")
    else:
        rendered = "; ".join(
            f"{g['kind']} {str(g['generation'])[:12]}…"
            f" ({g['method_version'] or 'method unrecorded'},"
            f" assets {g['assets']['count'] if g['assets']['count'] is not None else 'unknown'})"
            for g in generation["generations"]
        )
        lines.append(f"  generation       : {rendered}")
    for note in health["release_metadata"]["notes"]:
        lines.append(f"  release note     : {note}")
    sources = health["sources"]
    if not sources["measured"]:
        lines.append("  sources          : unknown — no bronze fetch metadata")
    else:
        lines.append(
            f"  sources          : {sources['count']} measured |"
            f" {len(sources['fresh'])} fresh | {len(sources['stale'])} stale |"
            f" {len(sources['unknown'])} unknown"
            " (thresholds are observability only, not an SLA)"
        )
        for name in sources["stale"]:
            lines.append(f"    ⚠ stale: {name}")
        for name in sources["unknown"]:
            lines.append(f"    ⚠ unknown age: {name}")
    row_counts = health["row_counts"]
    lines.append(
        f"  row counts       : {len(row_counts['datasets'])} dataset(s)"
        f"{' measured' if row_counts['measured'] else ' — unknown (no quality DB)'}"
        f" | collapses {len(row_counts['collapsed'])}"
    )
    for label in row_counts["collapsed"]:
        lines.append(f"    ⚠ collapsed: {label}")
    missingness = health["missingness"]
    if not missingness["measured"]:
        lines.append("  missingness      : unknown — no recorded null percentages")
    else:
        measured = [m for m in missingness["datasets"] if m["null_pct"] is not None]
        worst = max(measured, key=lambda m: float(m["null_pct"]), default=None)
        stated = (
            f"worst {worst['dataset']} [{worst['stage']}] {worst['null_pct']}%"
            if worst is not None
            else "no measured values"
        )
        lines.append(f"  missingness      : {len(missingness['datasets'])} dataset(s) | {stated}")
    lines.extend(_format_quarantine_rates(health["quarantine"]))
    join = health["join_coverage"]
    lines.append(
        "  join coverage    : unknown — " + str(join["reason"])
        if not join["measured"]
        else "  join coverage    : " + str(join["value"])
    )
    for prerequisite in health["prerequisites"]:
        lines.append(f"  ⚠ prerequisite   : {prerequisite}")
    for unknown in health["unknowns"]:
        lines.append(f"  unknown          : {unknown}")
    for policy in health["policies"]:
        lines.append(
            f"  policy verdict   : {policy['verdict']} (mode {policy['mode']},"
            f" approved={policy['approved']}, release {policy['release'] or 'none'})"
        )
        for reason in policy["reasons"]:
            lines.append(f"    reason: {reason}")
        for blocker in policy["blockers"]:
            lines.append(f"    blocker: {blocker}")
        for gap in policy["missing_prerequisites"]:
            lines.append(f"    needs approval: {gap}")
    return lines


def _format_report(report: dict[str, Any]) -> str:
    db = report["quality_db"]
    flags = report["flags"]
    lines = [
        "═" * 72,
        f"Data Quality Report — generated {report['generated_at']}",
        f"DB: {db['path']} ({'found' if db['exists'] else 'NOT FOUND'};"
        f" {db['snapshot_count']} snapshot(s), {db['dataset_count']} dataset(s)"
        + (
            f", {db['first_snapshot_at']} → {db['last_snapshot_at']}"
            if db["snapshot_count"]
            else ""
        )
        + ")",
        "═" * 72,
        *_format_trends(report["trends"]),
        *_format_deltas(report["deltas"]),
        *_format_quarantine(report["quarantine"], top=10),
        *_format_freshness(report["freshness"]),
        *_format_publication_health(report["publication_health"]),
        "── Summary " + "─" * 58,
        f"  anomalous datasets : {', '.join(flags['anomalous_datasets']) or '(none)'}",
        f"  collapsed datasets : {', '.join(flags['collapsed_datasets']) or '(none)'}",
        f"  stale bronze       : {', '.join(flags['stale_bronze']) or '(none)'}",
        f"  quarantine         : {flags['quarantine_files']} file(s) / "
        f"{_fmt_int(flags['quarantine_rows'])} row(s)",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _resolve_against_repo(raw: str) -> Path:
    """Expand a CLI path; relative paths anchor at the repository root."""
    path = Path(raw).expanduser()
    return path if path.is_absolute() else REPO_ROOT / path


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0] if __doc__ else "",
        epilog="Read-only: never writes to the DB, layer dirs, or manifest. "
        "Exit 0 unless the quality DB exists but is unreadable.",
    )
    parser.add_argument(
        "--db", default=None, help="Quality SQLite DB path (default: <data>/quality_metrics.db)"
    )
    parser.add_argument(
        "--data",
        default=None,
        help="Data root holding pipeline/ layer dirs (default from Settings)",
    )
    parser.add_argument(
        "--dataset",
        default=None,
        help="Substring filter on dataset names/entities/manifest entries",
    )
    parser.add_argument(
        "--top", type=int, default=10, help="Quarantine entities to list (default: 10)"
    )
    parser.add_argument(
        "--app-data",
        default=None,
        help=(
            "App data dir holding the release manifests (default: app/public/data). "
            "Only identity/range/asset metadata is read, never payload bytes."
        ),
    )
    parser.add_argument(
        "--now",
        type=_parse_now_argument,
        default=None,
        help=(
            "Fixed ISO-8601 clock (e.g. 2026-12-04T09:00:00+00:00) so ages and "
            "generated_at are deterministic; defaults to the wall clock"
        ),
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    return parser.parse_args(argv)


def _parse_now_argument(raw: str) -> datetime:
    """Parse ``--now``; argparse type so a bad value is a usage error."""
    parsed = _parse_iso_utc(raw)
    if parsed is None:
        raise argparse.ArgumentTypeError(f"not an ISO-8601 timestamp: {raw!r}")
    return parsed


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint; returns the process exit code (0, or 1 on unreadable DB)."""
    args = _parse_args(argv)
    settings = Settings()
    data_root = _resolve_against_repo(args.data) if args.data else settings.data_dir
    db_path = _resolve_against_repo(args.db) if args.db else data_root / "quality_metrics.db"
    layer_paths = settings.layer_paths(data_root)
    app_data_dir = (
        _resolve_against_repo(args.app_data)
        if args.app_data
        else REPO_ROOT / "app" / "public" / "data"
    )
    now = args.now

    try:
        report = build_report(
            db_path,
            layer_paths,
            dataset=args.dataset,
            top=args.top,
            now=now,
            app_data_dir=app_data_dir,
        )
    except sqlite3.DatabaseError as exc:
        print(f"error: quality DB unreadable: {db_path} ({exc})", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
