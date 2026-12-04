"""Hamilton result-cache policy helpers.

Two independent concerns live here:

1. ``VALIDATION_DICT_NODES`` names the dict-generator nodes emitted by
   ``@extract_fields`` on validation functions. The dict holds *both* the
   validated frame and its quarantine frame, so caching it duplicates the
   full frame that is already cached under the extractor node's own name.
   These nodes are cache-disabled in ``pipeline.build_pipeline``; the
   extractor nodes remain cacheable and the DAG results are unchanged.
   Nothing writes a result blob for the dict node itself.

2. ``prune_superseded_versions`` reclaims result blobs from older
   ``data_version`` entries. It is an explicit, opt-in maintenance operation:
   it never runs from refresh/invalidation paths, it opens the metadata store
   read-only, and it defaults to a dry run.
"""

import logging
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

# The dict-generator half of every ``@extract_fields`` validation site. Keep
# this in sync with the components (tests/test_hamilton_cache.py pins the
# contract against the decorated functions). Do NOT include the extractor
# nodes: those are the published/cacheable frames.
VALIDATION_DICT_NODES: tuple[str, ...] = (
    "validate_hdb",
    "validate_condo",
    "validate_geocoded",
    "validate_location_dim",
    "validate_rental_yield",
    "validate_transactions_enriched",
    "validate_planning_area_360",
    "validate_town_360",
    "validate_block_profile",
    "validate_unified_dataset",
    "validate_pa_monthly_metrics",
    "validate_appreciation_hotspots",
)

# Hamilton result blobs are named by the base64url data_version. Restrict
# deletion to that exact shape so a stray metadata row can never make the
# pruner touch an unrelated file in the cache directory.
_DATA_VERSION_RE = re.compile(r"[A-Za-z0-9_-]{1,256}={0,2}\Z")


@dataclass(frozen=True)
class PruneReport:
    """Outcome of :func:`prune_superseded_versions`."""

    dry_run: bool
    superseded_rows: int
    shared_versions: int
    candidate_blobs: int
    deleted_blobs: int


def _read_metadata(cache_dir: Path) -> list[sqlite3.Row]:
    """Read cache_metadata through a read-only sqlite URI connection."""
    db_path = cache_dir / "metadata_store.db"
    if not db_path.is_file():
        return []
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        connection.row_factory = sqlite3.Row
        return connection.execute(
            "SELECT cache_key, data_version, node_name, code_version, created_at "
            "FROM cache_metadata"
        ).fetchall()
    finally:
        connection.close()


def prune_superseded_versions(
    cache_dir: Path,
    keep: int = 1,
    dry_run: bool = True,
) -> PruneReport:
    """Delete result blobs belonging only to superseded data_versions.

    Rows are grouped by ``(node_name, code_version)`` and ordered by
    ``created_at`` (cache_key breaks ties); the newest ``keep`` rows per group
    define the live versions. A blob is removable only when *no* retained row
    references its ``data_version`` — shared versions are always kept.

    The metadata store, ``history`` and ``run_ids`` tables and every
    non-result file (notably published parquets) are left untouched. Missing
    result files are ignored. Run this only while the pipeline is idle and
    only with ``dry_run=False`` when deletion is actually intended.
    """
    if keep < 1:
        raise ValueError("keep must be at least 1")

    rows = _read_metadata(cache_dir)
    groups: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        groups[(row["node_name"], row["code_version"])].append(row)

    superseded: set[str] = set()
    for group in groups.values():
        ordered = sorted(group, key=lambda row: (row["created_at"], row["cache_key"]))
        superseded.update(row["cache_key"] for row in ordered[:-keep])

    retained_versions = {row["data_version"] for row in rows if row["cache_key"] not in superseded}
    superseded_versions = {row["data_version"] for row in rows if row["cache_key"] in superseded}
    shared_versions = superseded_versions & retained_versions
    candidates = sorted(superseded_versions - retained_versions)

    deleted = 0
    for data_version in candidates:
        if not _DATA_VERSION_RE.fullmatch(data_version):
            continue
        blob = cache_dir / data_version
        if not blob.is_file() or blob.is_symlink():
            continue
        if dry_run:
            continue
        blob.unlink()
        deleted += 1

    report = PruneReport(
        dry_run=dry_run,
        superseded_rows=len(superseded),
        shared_versions=len(shared_versions),
        candidate_blobs=len(candidates),
        deleted_blobs=deleted,
    )
    logger.info("Hamilton cache prune report: %s", report)
    return report
