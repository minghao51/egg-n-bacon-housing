"""Cleanup script: remove stale cache and old data."""

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from egg_n_bacon_housing.config import settings
from egg_n_bacon_housing.utils.cache import CacheManager
from egg_n_bacon_housing.utils.hamilton_cache import prune_superseded_versions
from egg_n_bacon_housing.utils.logging_config import get_logger, setup_logging_from_env


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--prune-hamilton-cache",
        action="store_true",
        help="Prune superseded Hamilton result blobs instead of clearing the API cache",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=1,
        help="Newest data_versions to keep per (node, code_version) (default: 1)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete blobs; without it the prune is a dry run",
    )
    args = parser.parse_args(argv)

    setup_logging_from_env()
    logger = get_logger(__name__)
    logger.info("Running cleanup...")

    if args.prune_hamilton_cache:
        report = prune_superseded_versions(
            settings.data_dir / "cache" / "hamilton",
            keep=args.keep,
            dry_run=not args.apply,
        )
        logger.info("Hamilton cache prune: %s", report)
        return

    if args.apply or args.keep != 1:
        parser.error("--keep and --apply require --prune-hamilton-cache")

    cache_manager = CacheManager(
        cache_dir=settings.data_dir / "cache",
        use_caching=settings.pipeline.use_caching,
        cache_duration_hours=settings.pipeline.cache_duration_hours,
    )
    stats = cache_manager.get_stats()
    logger.info(f"Cache stats before cleanup: {stats}")
    cache_manager.clear()
    logger.info("Cache cleared")

    cutoff = datetime.now(tz=UTC) - timedelta(days=settings.pipeline.quarantine_retention_days)
    removed = 0
    for layer in ("silver", "gold", "platinum", "platinum_metrics"):
        quarantine_root = settings.layer_dir(layer) / "_quarantine"
        if not quarantine_root.exists():
            continue
        for path in quarantine_root.rglob("*.parquet"):
            if datetime.fromtimestamp(path.stat().st_mtime, tz=UTC) < cutoff:
                path.unlink()
                removed += 1
    logger.info("Removed %d expired quarantine artifact(s)", removed)


if __name__ == "__main__":
    main()
