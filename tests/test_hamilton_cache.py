"""Tests for the Hamilton result-cache policy (PERF-2 option A).

Two contracts are pinned here:

- the dict-generator half of every ``@extract_fields`` validation site is
  cache-disabled, so its frame duplication never reaches the result store,
  while two runs over the same cache still produce identical DAG results;
- the opt-in retention helper reclaims only blobs whose ``data_version`` is
  referenced by superseded rows alone, and never writes to the metadata store.
"""

import ast
import importlib.util
import sqlite3
import sys
import types
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest

from egg_n_bacon_housing.config import settings
from egg_n_bacon_housing.utils.hamilton_cache import (
    VALIDATION_DICT_NODES,
    PruneReport,
    prune_superseded_versions,
)

pytestmark = pytest.mark.unit

# (cache_key, data_version, node_name, code_version, created_at)
Row = tuple[str, str, str, str, str]


def _seed(cache_dir: Path, rows: list[Row]) -> None:
    """Build a tiny Hamilton-shaped cache store with one blob per version."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(cache_dir / "metadata_store.db")
    try:
        connection.execute(
            "CREATE TABLE run_ids (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "run_id TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
        )
        connection.execute(
            "CREATE TABLE history (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "cache_key TEXT, run_id TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
        )
        connection.execute(
            "CREATE TABLE cache_metadata (cache_key TEXT PRIMARY KEY, "
            "data_version TEXT NOT NULL, node_name TEXT NOT NULL, "
            "code_version TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
        )
        connection.executemany(
            "INSERT INTO cache_metadata "
            "(cache_key, data_version, node_name, code_version, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        connection.execute("INSERT INTO run_ids (run_id) VALUES (?)", ("run-1",))
        connection.execute(
            "INSERT INTO history (cache_key, run_id) VALUES (?, ?)", (rows[0][0], "run-1")
        )
        connection.commit()
    finally:
        connection.close()
    for _, data_version, _, _, _ in rows:
        (cache_dir / data_version).write_bytes(b"pickle-payload")
    (cache_dir / "published.parquet").write_bytes(b"PAR1")


def _metadata_rows(cache_dir: Path) -> list[tuple[str, str]]:
    connection = sqlite3.connect(f"file:{cache_dir / 'metadata_store.db'}?mode=ro", uri=True)
    try:
        return connection.execute(
            "SELECT cache_key, data_version FROM cache_metadata ORDER BY cache_key"
        ).fetchall()
    finally:
        connection.close()


def test_prune_dry_run_is_a_noop(tmp_path):
    cache_dir = tmp_path / "hamilton"
    rows: list[Row] = [
        ("old", "OLD==", "node", "code-v2", "2024-01-01 00:00:00"),
        ("new", "NEW==", "node", "code-v2", "2024-01-02 00:00:00"),
    ]
    _seed(cache_dir, rows)

    report = prune_superseded_versions(cache_dir)

    assert report == PruneReport(
        dry_run=True, superseded_rows=1, shared_versions=0, candidate_blobs=1, deleted_blobs=0
    )
    assert (cache_dir / "OLD==").is_file()
    assert (cache_dir / "NEW==").is_file()
    assert _metadata_rows(cache_dir) == [("new", "NEW=="), ("old", "OLD==")]


def test_prune_keep_newest_and_delete_only_unreferenced_blobs(tmp_path):
    cache_dir = tmp_path / "hamilton"
    rows: list[Row] = [
        ("old", "OLD==", "node", "code-v2", "2024-01-01 00:00:00"),
        ("mid", "MID==", "node", "code-v2", "2024-01-02 00:00:00"),
        ("new", "NEW==", "node", "code-v2", "2024-01-03 00:00:00"),
    ]
    _seed(cache_dir, rows)

    report = prune_superseded_versions(cache_dir, keep=1, dry_run=False)

    assert report == PruneReport(
        dry_run=False, superseded_rows=2, shared_versions=0, candidate_blobs=2, deleted_blobs=2
    )
    assert not (cache_dir / "OLD==").exists()
    assert not (cache_dir / "MID==").exists()
    assert (cache_dir / "NEW==").is_file()
    # Metadata, history, run_ids and published files are never touched.
    assert _metadata_rows(cache_dir) == [("mid", "MID=="), ("new", "NEW=="), ("old", "OLD==")]
    assert (cache_dir / "published.parquet").is_file()
    connection = sqlite3.connect(f"file:{cache_dir / 'metadata_store.db'}?mode=ro", uri=True)
    try:
        assert connection.execute("SELECT run_id FROM run_ids").fetchall() == [("run-1",)]
        assert connection.execute("SELECT cache_key FROM history").fetchall() == [("old",)]
    finally:
        connection.close()


def test_prune_keep_multiple_versions(tmp_path):
    cache_dir = tmp_path / "hamilton"
    rows: list[Row] = [
        ("old", "OLD==", "node", "code-v2", "2024-01-01 00:00:00"),
        ("mid", "MID==", "node", "code-v2", "2024-01-02 00:00:00"),
        ("new", "NEW==", "node", "code-v2", "2024-01-03 00:00:00"),
    ]
    _seed(cache_dir, rows)

    report = prune_superseded_versions(cache_dir, keep=2, dry_run=False)

    assert report.superseded_rows == 1
    assert report.deleted_blobs == 1
    assert not (cache_dir / "OLD==").exists()
    assert (cache_dir / "MID==").is_file()
    assert (cache_dir / "NEW==").is_file()


def test_prune_retains_data_version_shared_with_a_live_row(tmp_path):
    cache_dir = tmp_path / "hamilton"
    rows: list[Row] = [
        ("a_old", "SHARED==", "node_a", "code-v2", "2024-01-01 00:00:00"),
        ("a_new", "A_NEW==", "node_a", "code-v2", "2024-01-03 00:00:00"),
        ("b_only", "SHARED==", "node_b", "code-v2", "2024-01-02 00:00:00"),
        ("c_old", "C_OLD==", "node_c", "code-v2", "2024-01-01 00:00:00"),
        ("c_new", "C_NEW==", "node_c", "code-v2", "2024-01-04 00:00:00"),
    ]
    _seed(cache_dir, rows)

    report = prune_superseded_versions(cache_dir, dry_run=False)

    assert report.shared_versions == 1
    assert report.candidate_blobs == 1
    assert report.deleted_blobs == 1
    assert (cache_dir / "SHARED==").is_file()
    assert not (cache_dir / "C_OLD==").exists()


def test_prune_missing_store_and_invalid_keep(tmp_path):
    report = prune_superseded_versions(tmp_path / "absent")
    assert report == PruneReport(
        dry_run=True, superseded_rows=0, shared_versions=0, candidate_blobs=0, deleted_blobs=0
    )
    with pytest.raises(ValueError, match="keep must be at least 1"):
        prune_superseded_versions(tmp_path / "absent", keep=0)


def test_validation_dict_nodes_match_extract_fields_sites():
    """Drift guard: every dict-generator node must be in the disable list."""
    components = Path(__file__).resolve().parents[1] / "src/egg_n_bacon_housing/components"
    found: set[str] = set()
    for path in components.glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Name)
                    and decorator.func.id == "extract_fields"
                ):
                    found.add(node.name)

    assert found == set(VALIDATION_DICT_NODES)
    assert len(VALIDATION_DICT_NODES) == len(found)


_PROBE_SOURCE = """
import pandas as pd
from hamilton.function_modifiers import extract_fields

@extract_fields({"probe_frame": pd.DataFrame, "probe_quarantine": pd.DataFrame})
def validate_transactions_enriched() -> dict[str, pd.DataFrame]:
    import sys
    sys.modules["_probe_calls"].calls.append(1)
    frame = pd.DataFrame({"price": [1, 2, 3] * 10})
    return {"probe_frame": frame, "probe_quarantine": frame.head(1)}
"""


def test_two_runs_are_equivalent_without_validation_dict_blobs(monkeypatch, tmp_path):
    """The disable list removes the duplicated dict payload, not the results."""
    pipeline = __import__("egg_n_bacon_housing.pipeline", fromlist=["build_pipeline"])
    calls: list[int] = []
    calls_module = types.SimpleNamespace(calls=calls)
    module_name = f"probe_cache_{uuid4().hex}"
    module_path = tmp_path / f"{module_name}.py"
    module_path.write_text(_PROBE_SOURCE)
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, module_name, module)
    monkeypatch.setitem(sys.modules, "_probe_calls", calls_module)
    spec.loader.exec_module(module)

    monkeypatch.setattr(pipeline, "_STAGE_MODULES", [module])
    monkeypatch.setattr(settings.pipeline, "use_caching", True)

    def run() -> dict:
        dr = pipeline.build_pipeline(settings, data_path=str(tmp_path))
        assert "validate_transactions_enriched" in dr.cache._disable
        return dr.execute(final_vars=["probe_frame", "probe_quarantine"])

    first = run()
    second = run()

    pd.testing.assert_frame_equal(first["probe_frame"], second["probe_frame"])
    pd.testing.assert_frame_equal(first["probe_quarantine"], second["probe_quarantine"])
    assert calls  # the dict generator still runs when its fields are needed

    cache_dir = tmp_path / "cache" / "hamilton"
    connection = sqlite3.connect(f"file:{cache_dir / 'metadata_store.db'}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT node_name, data_version FROM cache_metadata").fetchall()
    finally:
        connection.close()
    assert {node for node, _ in rows} == {"probe_frame", "probe_quarantine"}
    # Extractor frames stay content-addressed: one data_version each, so the
    # shared frame blobs are reused rather than duplicated across runs.
    assert len({dv for node, dv in rows if node == "probe_frame"}) == 1
    assert len({dv for node, dv in rows if node == "probe_quarantine"}) == 1
    blobs = {
        path.name
        for path in cache_dir.iterdir()
        if path.is_file() and path.name != "metadata_store.db"
    }
    assert blobs == {dv for _, dv in rows}
    assert len(blobs) == 2  # no separate dict payload


def test_cleanup_prune_flag_is_dry_run_unless_applied(monkeypatch, tmp_path):
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "99_cleanup.py"
    spec = importlib.util.spec_from_file_location("cleanup_99", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    calls: list[tuple[tuple[Path, ...], dict]] = []
    monkeypatch.setattr(module, "setup_logging_from_env", lambda: None)
    monkeypatch.setattr(module, "settings", types.SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(module, "CacheManager", lambda **kwargs: pytest.fail("legacy clear called"))

    def record(*args, **kwargs):
        calls.append((args, kwargs))
        return PruneReport(kwargs["dry_run"], 0, 0, 0, 0)

    monkeypatch.setattr(module, "prune_superseded_versions", record)

    module.main(["--prune-hamilton-cache"])
    module.main(["--prune-hamilton-cache", "--keep", "3", "--apply"])

    assert calls == [
        ((tmp_path / "cache" / "hamilton",), {"keep": 1, "dry_run": True}),
        ((tmp_path / "cache" / "hamilton",), {"keep": 3, "dry_run": False}),
    ]
