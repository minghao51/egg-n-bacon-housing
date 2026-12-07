#!/usr/bin/env python3
"""Scheduled rolling-source refresh (WS18, local scheduling).

One-command refresh for the rolling-window bronze datasets (URA condo
transactions serve a rolling ~5-year window; the data.gov.sg HDB resale API
serves Jan 2017+ only) whose windows freeze unless periodically re-fetched,
plus an optional pipeline rerun so downstream layers pick up the new data.
See docs/guides/ops-scheduling.md for cron/launchd recipes.

Usage (URA key optional; OneMap credentials are only needed on geocode cache
misses; credentials come from the local ignored .env or process environment):

    uv run python scripts/40_refresh_rolling.py                # refresh both rolling sources
    uv run python scripts/40_refresh_rolling.py --stale-only --run   # idempotent cron target
    uv run python scripts/40_refresh_rolling.py --dry-run      # report without deleting
    uv run python scripts/40_refresh_rolling.py --all          # nuclear: refresh everything

Behavior:
- default: ``refresh_bronze`` for every rolling pattern, derived from the
  ``STALE_WARN_DAYS`` keys so the source list stays single-sourced in
  ``src/egg_n_bacon_housing/utils/bronze.py``.
- ``--stale-only``: consult ``bronze_manifest.json`` and refresh only the
  datasets already past their ``STALE_WARN_DAYS`` threshold. With ``--run``,
  the pipeline rerun is decided from the rolling datasets that still need
  data — stale, or their bronze parquet is missing — not from what the
  invalidation step deleted, so a run whose fetch failed is retried by the
  next identical run. Nothing stale and nothing missing is the idempotent
  no-op (exit 0, no rerun).
- ``--all``: full ``refresh_all`` — ALL bronze parquets + Hamilton DAG cache +
  API response cache. Nuclear: every source is re-fetched on the next run.
- ``--run``: rerun the pipeline afterwards via the supported entrypoint
  ``run_pipeline(stage="all")`` in-process (mirrors ``main.py``; no shell-out).
- ``--dry-run``: report what would be refreshed (matching bronze files,
  manifest ages) without deleting anything.

Exit codes: 0 success, 1 refresh/pipeline failure, 2 CLI usage error.
"""

import argparse
import fnmatch
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from egg_n_bacon_housing.config import Settings
from egg_n_bacon_housing.config import settings as app_settings
from egg_n_bacon_housing.pipeline import run_pipeline

# bronze_staleness is the same classification warn_if_stale uses, so
# --stale-only selection can never drift from the warnings the pipeline itself
# emits; _load_manifest only discriminates the missing-parquet case.
from egg_n_bacon_housing.utils.bronze import (  # noqa: E402
    FUTURE_FETCH_SKEW_DAYS,
    NO_MANIFEST_ENTRY,
    STALE_WARN_DAYS,
    UNREADABLE_FETCHED_AT,
    _load_manifest,
    bronze_staleness,
    manifest_fetch_age,
    refresh_all,
    refresh_bronze,
)
from egg_n_bacon_housing.utils.logging_config import LEVEL_MAP, get_logger, setup_logging

logger = get_logger(__name__)


def rolling_patterns() -> list[str]:
    """Bronze patterns for the rolling-window sources.

    Derived from ``STALE_WARN_DAYS`` keys (bronze parquet stems, which are
    valid ``clear_bronze`` globs) so the script and the staleness warnings
    always cover the same sources. Add a source by adding it to
    ``STALE_WARN_DAYS`` in ``src/egg_n_bacon_housing/utils/bronze.py`` — never
    by hard-coding a pattern here.
    """
    return list(STALE_WARN_DAYS)


def is_stale(bronze_dir: Path, name: str, max_age_days: int) -> bool:
    """Whether ``name`` needs a refresh, mirroring ``warn_if_stale`` exactly.

    Delegates to the shared ``bronze_staleness`` classifier, so a warning and a
    refresh decision can never disagree. A stale age always needs a refresh.
    An *unknown* age also does — a missing manifest entry with an existing
    parquet (data predates the manifest), an unreadable ``fetched_at``, or a
    ``fetched_at`` implausibly in the future — because one refresh re-records
    the timestamp; unknown is never treated as fresh. A dataset that was never
    fetched (no entry, no parquet) is an empty install, not stale.
    """
    return bronze_staleness(bronze_dir, name, max_age_days).needs_refresh


def stale_names(bronze_dir: Path) -> list[str]:
    """Rolling sources whose last fetch is past their STALE_WARN_DAYS threshold."""
    return [
        name
        for name, max_age_days in STALE_WARN_DAYS.items()
        if is_stale(bronze_dir, name, max_age_days)
    ]


def missing_parquet_names(bronze_dir: Path) -> list[str]:
    """Rolling sources the manifest says were fetched but whose parquet is gone.

    Requires a manifest entry so a dataset that was *never* fetched (no entry,
    no parquet — the first-run case) is not mistaken for a lost one; that case
    is not a no-op *failure*, it is just an empty install.
    """
    manifest = _load_manifest(bronze_dir)
    return [
        name
        for name in STALE_WARN_DAYS
        if manifest.get(name) is not None and not _matching_files(bronze_dir, name)
    ]


def pending_names(bronze_dir: Path) -> list[str]:
    """Rolling sources that still need data: stale, or their parquet is missing.

    This is the ``--stale-only --run`` rerun criterion, evaluated after the
    invalidation step. It is deliberately *not* "what did the invalidation
    delete": a run that deletes a parquet and then fails its fetch leaves
    nothing to delete on the next identical run, so a deletion-based criterion
    turns every later run into a no-op and the dataset never comes back. The
    missing-parquet half also covers a dataset whose manifest entry is still
    fresh while its parquet is gone (cleared by ``--all`` or a partial run),
    which staleness alone would not select.
    """
    missing = set(missing_parquet_names(bronze_dir))
    return [
        name
        for name, max_age_days in STALE_WARN_DAYS.items()
        if name in missing or is_stale(bronze_dir, name, max_age_days)
    ]


def _matching_files(bronze_dir: Path, pattern: str) -> list[Path]:
    """Bronze parquets matching ``pattern`` (same matching rules as clear_bronze)."""
    return [
        path
        for path in sorted(bronze_dir.rglob("*.parquet"))
        if fnmatch.fnmatch(path.relative_to(bronze_dir).with_suffix("").as_posix(), pattern)
    ]


def _age_description(bronze_dir: Path, name: str) -> str:
    age = manifest_fetch_age(bronze_dir, name)
    if age.problem == NO_MANIFEST_ENTRY:
        return "no manifest entry (fetched before fetch metadata was tracked)"
    if age.problem == UNREADABLE_FETCHED_AT:
        return "unreadable manifest fetched_at (age unknown)"
    if age.problem is not None:
        return (
            f"fetched_at {age.ahead_days:.1f} day(s) in the future "
            f"(tolerance {FUTURE_FETCH_SKEW_DAYS:.0f} day(s); age unknown)"
        )
    return f"fetched {age.age_days:.0f} day(s) ago from '{age.source or 'unknown'}'"


def log_refresh_plan(bronze_dir: Path, *, stale_only: bool, everything: bool) -> None:
    """Log what a real run would refresh, without deleting anything."""
    if everything:
        logger.info(
            "Dry run (--all): refresh_all would clear ALL bronze parquets, the "
            "Hamilton DAG cache, and the API response cache."
        )
    elif stale_only:
        selection = stale_names(bronze_dir)
        if selection:
            logger.info("Dry run (--stale-only): would refresh: %s", ", ".join(selection))
        else:
            logger.info(
                "Dry run (--stale-only): nothing is past its STALE_WARN_DAYS "
                "threshold; nothing would be refreshed and --run would be a no-op."
            )
    else:
        logger.info("Dry run: would refresh rolling patterns: %s", ", ".join(rolling_patterns()))
    for pattern in rolling_patterns():
        threshold = STALE_WARN_DAYS.get(pattern)
        for path in _matching_files(bronze_dir, pattern):
            logger.info(
                "  %s (stale threshold: %s) — %s",
                path.relative_to(bronze_dir),
                f"{threshold} days" if threshold is not None else "n/a",
                _age_description(bronze_dir, path.stem),
            )


def run_refresh(settings: Settings, *, stale_only: bool, everything: bool) -> list[Path]:
    """Invalidate caches for the selected rolling sources (or everything).

    Returns the removed bronze paths. An empty return with ``stale_only``
    means nothing was past its threshold; it is not the ``--run`` rerun
    criterion — ``pending_names`` is, so a partially-failed refresh retries.
    """
    removed: list[Path]
    if everything:
        removed = refresh_all(settings)
        logger.info("refresh_all: cleared all caches (%d bronze parquets)", len(removed))
        return removed

    if stale_only:
        selection = stale_names(settings.bronze_dir)
        if not selection:
            logger.info(
                "No stale rolling datasets (thresholds: %s); nothing to refresh", STALE_WARN_DAYS
            )
            return []
        removed = []
        for name in selection:
            removed.extend(refresh_bronze(settings, pattern=name))
        logger.info("Refreshed stale rolling datasets: %s", ", ".join(selection))
        return removed

    patterns = rolling_patterns()
    removed = []
    for pattern in patterns:
        removed.extend(refresh_bronze(settings, pattern=pattern))
    logger.info("Refreshed rolling patterns: %s", ", ".join(patterns))
    return removed


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    """CLI entry point. Returns the process exit code."""
    parser = argparse.ArgumentParser(
        prog="scripts/40_refresh_rolling.py",
        description=(
            "Refresh the rolling-window bronze sources (URA condo transactions, "
            "HDB resale) and optionally rerun the pipeline."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--stale-only",
        action="store_true",
        help=(
            "Only refresh datasets whose manifest fetched_at is past "
            "STALE_WARN_DAYS (idempotent scheduling target)"
        ),
    )
    mode.add_argument(
        "--all",
        dest="everything",
        action="store_true",
        help="Nuclear: refresh_all (all bronze parquets + DAG cache + API cache)",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Rerun the pipeline (stage=all) after the refresh via run_pipeline",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be refreshed (matching files, manifest ages) without deleting",
    )
    parser.add_argument(
        "--log-level",
        choices=list(LEVEL_MAP),
        default="INFO",
        help="Logging level",
    )
    args = parser.parse_args(argv)

    setup_logging(level=LEVEL_MAP[args.log_level])
    resolved = settings if settings is not None else app_settings

    try:
        if args.dry_run:
            log_refresh_plan(
                resolved.bronze_dir, stale_only=args.stale_only, everything=args.everything
            )
            logger.info("Dry run: nothing was deleted.")
            return 0

        removed = run_refresh(resolved, stale_only=args.stale_only, everything=args.everything)
        logger.info("Refresh complete: %d bronze parquet(s) removed", len(removed))

        if args.run:
            if args.stale_only:
                pending = pending_names(resolved.bronze_dir)
                if not pending:
                    logger.info(
                        "Nothing is stale and no rolling bronze parquet is missing — "
                        "skipping pipeline rerun (idempotent no-op)."
                    )
                    return 0
                logger.info("Rolling datasets still needing data: %s", ", ".join(pending))
            logger.info("Running pipeline (stage=all)…")
            run_pipeline(resolved, stage="all")
            logger.info("Pipeline complete.")
        return 0
    except Exception:
        logger.exception("Rolling refresh failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
