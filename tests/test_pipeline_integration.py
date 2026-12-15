"""Integration test: build pipeline driver and verify DAG structure."""

import importlib
import sys
import types

import pandas as pd
import pytest

from egg_n_bacon_housing.config import settings
from egg_n_bacon_housing.utils.geocoding import InMemoryGeocoder
from egg_n_bacon_housing.utils.hamilton_cache import VALIDATION_DICT_NODES

pytestmark = pytest.mark.integration


def _get_pipeline_module():
    return importlib.import_module("egg_n_bacon_housing.pipeline")


class TestPipelineIntegration:
    def test_materializers_disabled_and_nothing_recomputed_with_cache(self, tmp_path):
        """Single persistence regime: computing nodes are cacheable; only the
        companion materializers and validation dict generators are cache-disabled
        (inline recompute hack gone)."""
        pipeline = _get_pipeline_module()
        dr = pipeline.build_pipeline(settings, data_path=str(tmp_path))

        assert dr.cache is not None
        assert set(pipeline._MATERIALIZER_MAP.values()).issubset(set(dr.cache._disable))
        assert set(VALIDATION_DICT_NODES).issubset(set(dr.cache._disable))
        assert not dr.cache._recompute

    def test_pipeline_stage_vars_defined(self, tmp_path):
        """Every --stage key resolves to real graph nodes, so no stage can point
        at a variable the graph does not define."""
        pipeline = _get_pipeline_module()

        assert set(pipeline.STAGE_VARS) == {
            "all",
            "ingest",
            "clean",
            "features",
            "export",
            "metrics",
        }

        dr = pipeline.build_pipeline(settings, data_path=str(tmp_path))
        available = {node.name for node in dr.list_available_variables()}

        for stage in pipeline.STAGE_VARS:
            requested = pipeline.resolve_final_vars(None, stage=stage)
            assert requested, f"stage {stage!r} resolves to no variables"
            unknown = sorted(set(requested) - available)
            assert not unknown, f"stage {stage!r} names nodes missing from the graph: {unknown}"

    def test_runtime_service_dependencies_are_discoverable(self, tmp_path):
        pipeline = _get_pipeline_module()
        dr = pipeline.build_pipeline(settings, data_path=str(tmp_path))
        expected = {
            "raw_condo_transactions": {"cache_manager"},
            "raw_mrt_stations": {"mrt_reference"},
            "validate_location_dim": {"mrt_reference", "spatial_reference", "school_reference"},
        }

        for node_name, service_inputs in expected.items():
            assert service_inputs.issubset(dr.graph.nodes[node_name].input_types)

        # Bronze is the only cache layer under the parameterized datagov nodes
        # (WO-5): they must not declare the per-run cache_manager input, so
        # --refresh cannot be shadowed by the 24h API-response cache.
        for node_name in ("raw_rental_index", "raw_hdb_rental", "raw_school_directory"):
            assert "cache_manager" not in dr.graph.nodes[node_name].input_types

    def test_run_pipeline_final_var_real_driver_without_writer(self, tmp_path, monkeypatch):
        """End-to-end regression: a real Hamilton Driver executing a
        --final-var-style subgraph whose upstream contains a published output
        runs WITHOUT a writer input and persists nothing. Before the quarantine
        gate, the appended quarantine companions demanded ``writer`` and the
        run crashed with a 24-node ValueError."""
        pipeline = _get_pipeline_module()

        module = types.ModuleType("test_component_final_var")
        exec(
            "import pandas as pd\n"
            "from pathlib import Path\n"
            "def hdb_validated(bronze_dir: Path) -> pd.DataFrame:\n"
            "    return pd.DataFrame([{'price': 1}])\n"
            "def geocoded_properties(hdb_validated: pd.DataFrame) -> pd.DataFrame:\n"
            "    return hdb_validated\n",
            module.__dict__,
        )
        sys.modules[module.__name__] = module
        monkeypatch.setattr(pipeline, "_STAGE_MODULES", [module])
        monkeypatch.setattr(settings.pipeline, "use_caching", False)

        try:
            dr = pipeline.build_pipeline(settings, data_path=str(tmp_path))
            result = pipeline.run_pipeline(
                settings,
                data_path=str(tmp_path),
                final_vars=["geocoded_properties"],
                dr=dr,
            )
        finally:
            sys.modules.pop(module.__name__, None)

        assert set(result) == {"geocoded_properties"}
        assert isinstance(result["geocoded_properties"], pd.DataFrame)
        assert len(result["geocoded_properties"]) == 1
        # No published output materialized, no cache recompute: no parquet anywhere.
        assert not list(tmp_path.rglob("*.parquet"))

    def test_run_pipeline_injects_isolated_runtime_services(self, tmp_path, monkeypatch):
        pipeline = _get_pipeline_module()

        class FakeDriver:
            def execute(self, final_vars, inputs=None):
                captured.update(inputs or {})
                return {name: pd.DataFrame() for name in final_vars}

        monkeypatch.setattr(
            pipeline, "build_pipeline", lambda settings, data_path=None: FakeDriver()
        )

        captured: dict[str, object] = {}

        pipeline.run_pipeline(settings, data_path=str(tmp_path), geocoder=InMemoryGeocoder({}))

        # A driver without a Hamilton graph cannot expose its required inputs;
        # runtime services are intentionally lazy in this case.
        assert "cache_manager" not in captured
        assert "mrt_reference" not in captured

    def test_run_pipeline_specific_stage(self, tmp_path, monkeypatch):
        """run_pipeline accepts a stage parameter to select output variables."""
        pipeline = _get_pipeline_module()

        captured = {}

        class FakeDriver:
            def execute(self, final_vars, inputs=None):
                captured["final_vars"] = final_vars
                return {name: pd.DataFrame() for name in final_vars}

        monkeypatch.setattr(
            pipeline, "build_pipeline", lambda settings, data_path=None: FakeDriver()
        )

        pipeline.run_pipeline(
            settings, data_path=str(tmp_path), stage="ingest", geocoder=InMemoryGeocoder({})
        )

        assert captured["final_vars"] == pipeline.STAGE_VARS["ingest"]
        assert "raw_hdb_resale_transactions" in captured["final_vars"]


class TestStageValidation:
    """run_pipeline rejects unknown stages instead of computing everything."""

    def test_unknown_stage_raises_value_error(self, tmp_path, monkeypatch):
        pipeline = _get_pipeline_module()

        def _no_build(*args, **kwargs):
            raise AssertionError("build_pipeline must not run for an unknown stage")

        monkeypatch.setattr(pipeline, "build_pipeline", _no_build)

        with pytest.raises(ValueError, match="Unknown stage"):
            pipeline.run_pipeline(settings=settings, data_path=str(tmp_path), stage="bogus")


class TestMainCLIStagePassthrough:
    """main.py must pass the stage through so --stage all materializes all
    published outputs, instead of pre-collapsing final_vars (which narrowed
    materialization to only the terminal frames)."""

    def test_stage_all_passes_stage_not_precollapsed_vars(self, monkeypatch, caplog):
        import sys
        from pathlib import Path

        monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent))
        import main as main_module

        captured: dict[str, object] = {}

        def fake_run_pipeline(settings, data_path=None, final_vars=None, stage=None, dr=None):
            captured["final_vars"] = final_vars
            captured["stage"] = stage
            return {"unified_dataset": pd.DataFrame()}

        monkeypatch.setattr(main_module, "build_pipeline", lambda settings: object())
        monkeypatch.setattr(main_module, "run_pipeline", fake_run_pipeline)
        monkeypatch.setattr(sys, "argv", ["main.py", "--stage", "all"])

        main_module.main()

        assert captured["final_vars"] is None
        assert captured["stage"] == "all"

    def test_explicit_final_vars_override_stage(self, monkeypatch):
        import sys
        from pathlib import Path

        monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent))
        import main as main_module

        captured: dict[str, object] = {}

        def fake_run_pipeline(settings, data_path=None, final_vars=None, stage=None, dr=None):
            captured["final_vars"] = final_vars
            captured["stage"] = stage
            return {"some_var": pd.DataFrame()}

        monkeypatch.setattr(main_module, "build_pipeline", lambda settings: object())
        monkeypatch.setattr(main_module, "run_pipeline", fake_run_pipeline)
        monkeypatch.setattr(
            sys, "argv", ["main.py", "--stage", "features", "--final-var", "rental_yield"]
        )

        main_module.main()

        assert captured["final_vars"] == ["rental_yield"]
        assert captured["stage"] == "features"
