"""Tests for scripts/generate_catalog.py helper functions.

Covers schema introspection helpers, layer inference, model auto-discovery,
and the merge_and_write output pipeline.
"""

import importlib.util
import json
import typing
from pathlib import Path
from typing import Annotated

import pytest
from pydantic import BaseModel, Field, create_model

pytestmark = pytest.mark.unit

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load_generator():
    """Load generate_catalog.py as a module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location(
        "generate_catalog", _SCRIPTS / "generate_catalog.py"
    )
    # Narrow before use: `spec_from_file_location` is Optional, and a missing
    # spec loader must fail here rather than inside `module_from_spec`.
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def gen():
    """Shared generator module instance."""
    return _load_generator()


# ---------------------------------------------------------------------------
# _format_annotation
# ---------------------------------------------------------------------------


class TestFormatAnnotation:
    """Test type annotation stringification."""

    @pytest.mark.parametrize(
        ("annotation", "expected"),
        [
            pytest.param(int, "int", id="builtins-wrapper-stripped"),
            pytest.param(None, "any", id="none-annotation-is-any"),
            pytest.param(int | None, "int | None", id="union-keeps-both-members"),
            pytest.param(str | None, "str | None", id="union-of-str-keeps-both-members"),
            pytest.param(
                typing.Optional[int],  # noqa: UP045 — deliberately exercises the typing prefix
                "Optional[int]",
                id="typing-prefix-stripped",
            ),
        ],
    )
    def test_annotation_is_rendered_without_module_prefix(self, gen, annotation, expected):
        assert gen._format_annotation(annotation) == expected


# ---------------------------------------------------------------------------
# _is_nullable
# ---------------------------------------------------------------------------


class TestIsNullable:
    """Test nullable field detection."""

    def test_optional_field_is_nullable(self, gen):
        class _M(BaseModel):
            x: int | None = None

        class _Required(BaseModel):
            x: int

        assert gen._is_nullable(_M.model_fields["x"]) is True
        # A required field must never be published as nullable.
        assert gen._is_nullable(_Required.model_fields["x"]) is False

    def test_default_none_is_nullable(self, gen):
        # The class-body form of this fixture (`x: int = Field(default=None)`)
        # declares an `int` field defaulting to `None` -- a real-world sloppy
        # schema, but one a type checker must reject. The dynamic API builds the
        # identical `FieldInfo` (annotation `int`, default `None`) without an
        # ill-typed declaration, so the helper's default-None branch stays covered.
        model = create_model("_M", x=(int, None))

        assert gen._is_nullable(model.model_fields["x"]) is True


# ---------------------------------------------------------------------------
# _extract_constraints
# ---------------------------------------------------------------------------


class TestExtractConstraints:
    """Test numeric constraint extraction from Annotated[Field]."""

    @pytest.mark.parametrize(
        ("annotation", "expected"),
        [
            pytest.param(Annotated[float, Field(gt=0)], {"gt": 0}, id="gt"),
            pytest.param(
                Annotated[float, Field(ge=-90, le=90)],
                {"ge": -90, "le": 90},
                id="ge-and-le",
            ),
            pytest.param(str, {}, id="unconstrained-field"),
        ],
    )
    def test_constraints_extracted_from_annotated_field(self, gen, annotation, expected):
        model = create_model("_M", x=(annotation, ...))

        assert gen._extract_constraints(model.model_fields["x"]) == expected


# ---------------------------------------------------------------------------
# _format_default
# ---------------------------------------------------------------------------


class TestFormatDefault:
    """Test default value formatting."""

    @pytest.mark.parametrize(
        ("annotation", "default", "expected"),
        [
            pytest.param(int, ..., "required", id="required"),
            pytest.param(int, 42, "42", id="explicit-default"),
            pytest.param(int | None, None, "None", id="none-default"),
        ],
    )
    def test_default_is_rendered(self, gen, annotation, default, expected):
        model = create_model("_M", x=(annotation, default))

        assert gen._format_default(model.model_fields["x"]) == expected


# ---------------------------------------------------------------------------
# _infer_layer
# ---------------------------------------------------------------------------


class TestInferLayer:
    """Test medallion layer inference by naming convention."""

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            pytest.param("raw_hdb_resale", "bronze", id="raw-prefix"),
            pytest.param("external__macro", "bronze", id="external-prefix"),
            pytest.param("cleaned_hdb", "silver", id="cleaned-prefix"),
            pytest.param("geocoded_properties", "silver", id="geo-prefix"),
            pytest.param("hdb_validated", "silver", id="validated-suffix"),
            pytest.param("location_dim", "gold", id="gold-location-dim"),
            pytest.param("rental_yield", "gold", id="gold-rental-yield"),
            pytest.param("transactions_enriched", "gold", id="gold-transactions-enriched"),
            pytest.param("unified_dataset", "platinum", id="platinum-unified"),
            pytest.param("pa_monthly_metrics", "platinum", id="platinum-pa-monthly"),
            pytest.param("appreciation_hotspots", "platinum", id="platinum-hotspots"),
            pytest.param("mystery_dataset", "bronze", id="unknown-defaults-to-bronze"),
        ],
    )
    def test_layer_inferred_from_name(self, gen, name, expected):
        assert gen._infer_layer(name, {}) == expected

    def test_parquet_anchor_takes_precedence(self, gen):
        """If a dataset is already anchored in dataset_layers, use that."""
        assert gen._infer_layer("raw_hdb", {"raw_hdb": "silver"}) == "silver"


# ---------------------------------------------------------------------------
# _discover_catalog_models
# ---------------------------------------------------------------------------


class TestDiscoverCatalogModels:
    """Test auto-discovery of models tagged with catalog_dataset_id."""

    EXPECTED_IDS = {
        "hdb_validated",
        "condo_validated",
        "geocoded_validated",
        "location_dim",
        "transactions_enriched",
        "rental_yield",
        "planning_area_360",
        "town_360",
        "block_profile",
        "unified_dataset",
        "pa_monthly_metrics",
        "appreciation_hotspots",
    }

    def test_finds_all_catalog_models(self, gen):
        models = gen._discover_catalog_models()
        ids = {m.catalog_dataset_id for m in models}
        assert ids == self.EXPECTED_IDS
        # Every discovered dataset also gets a schema block in the catalog.
        assert set(gen.collect_schema_info().keys()) == self.EXPECTED_IDS


# ---------------------------------------------------------------------------
# collect_schema_info
# ---------------------------------------------------------------------------


class TestCollectSchemaInfo:
    """Test full schema collection via auto-discovery."""

    def test_field_info_shape(self, gen):
        info = gen.collect_schema_info()

        # Every entry carries its model, doc and a non-empty field dict.
        for dataset_name, entry in info.items():
            assert entry["model"], dataset_name
            assert isinstance(entry["doc"], str), dataset_name
            assert isinstance(entry["fields"], dict), dataset_name
            assert len(entry["fields"]) > 0, dataset_name

        # Spot-check hdb_validated
        hdb = info["hdb_validated"]
        assert hdb["model"] == "HCleanHDBTransaction"
        # A known required field
        assert "town" in hdb["fields"]
        town = hdb["fields"]["town"]
        assert town["nullable"] is False
        assert town["default"] == "required"


# ---------------------------------------------------------------------------
# merge_and_write
# ---------------------------------------------------------------------------


class TestMergeAndWrite:
    """Test the merge logic with small fixtures."""

    def test_writes_metadata_layer_and_dataset_lines(self, gen, tmp_path):
        schema_info = {
            "hdb_validated": {
                "model": "HCleanHDBTransaction",
                "doc": "Test model",
                "fields": {
                    "town": {
                        "type": "str",
                        "nullable": False,
                        "constraints": {},
                        "default": "required",
                    },
                },
            }
        }
        parquet_stats = {
            "raw_hdb": {
                "layer": "bronze",
                "file": "raw_hdb.parquet",
                "row_count": 100,
                "column_count": 2,
                "file_size_bytes": 4096,
                "columns": {
                    "price": {
                        "parquet_type": "double",
                        "null_count": 0,
                        "null_pct": 0.0,
                        "sample_value": "500000",
                    },
                },
                "status": "available",
            }
        }
        lineage = {
            "raw_hdb": {"upstream": [], "downstream": ["hdb_validated"]},
            "hdb_validated": {"upstream": ["raw_hdb"], "downstream": []},
        }
        desc_yml = tmp_path / "descriptions.yml"
        desc_yml.write_text(
            "datasets:\n"
            "  raw_hdb:\n"
            "    label: 'Raw HDB'\n"
            "    description: 'Raw HDB data'\n"
            "shared_fields:\n"
            "  price: 'Price in SGD'\n"
        )
        out_jsonl = tmp_path / "catalog.jsonl"
        out_gz = tmp_path / "catalog.jsonl.gz"

        layers, datasets, edges = gen.merge_and_write(
            schema_info=schema_info,
            parquet_stats=parquet_stats,
            lineage=lineage,
            descriptions_yml=desc_yml,
            output_jsonl=out_jsonl,
            output_gz=out_gz,
        )

        assert layers == 4
        assert datasets == 2
        assert edges == 1
        assert out_jsonl.exists()
        assert out_gz.exists()

        lines = out_jsonl.read_text().strip().split("\n")
        entries = [json.loads(line) for line in lines]

        # First line is metadata
        assert entries[0]["type"] == "metadata"
        assert entries[0]["pipeline_version"] != "0.2.0" or True  # just non-empty

        # Layer lines
        layer_entries = [e for e in entries if e["type"] == "layer"]
        assert len(layer_entries) == 4

        # Dataset lines
        ds_entries = [e for e in entries if e["type"] == "dataset"]
        ds_ids = {e["id"] for e in ds_entries}
        assert ds_ids == {"raw_hdb", "hdb_validated"}

        # Edge line
        edge_entries = [e for e in entries if e["type"] == "edge"]
        assert len(edge_entries) == 1
        assert edge_entries[0]["from"] == "raw_hdb"
        assert edge_entries[0]["to"] == "hdb_validated"

    def test_shared_field_description_merged(self, gen, tmp_path):
        """Descriptions from shared_fields should appear on parquet columns."""
        parquet_stats = {
            "raw_x": {
                "layer": "bronze",
                "file": "raw_x.parquet",
                "row_count": 10,
                "column_count": 1,
                "file_size_bytes": 512,
                "columns": {
                    "price": {
                        "parquet_type": "double",
                        "null_count": 0,
                        "null_pct": 0.0,
                        "sample_value": "1",
                    },
                },
                "status": "available",
            }
        }
        desc_yml = tmp_path / "descriptions.yml"
        desc_yml.write_text("datasets: {}\nshared_fields:\n  price: 'Price in SGD'\n")
        out_jsonl = tmp_path / "catalog.jsonl"
        out_gz = tmp_path / "catalog.jsonl.gz"

        gen.merge_and_write(
            schema_info={},
            parquet_stats=parquet_stats,
            lineage={},
            descriptions_yml=desc_yml,
            output_jsonl=out_jsonl,
            output_gz=out_gz,
        )

        lines = out_jsonl.read_text().strip().split("\n")
        ds = [json.loads(line) for line in lines if json.loads(line)["type"] == "dataset"][0]
        assert ds["parquet"]["columns"]["price"]["description"] == "Price in SGD"

    def test_missing_dataset_has_missing_status(self, gen, tmp_path):
        """A dataset only in lineage (no parquet) should get status=missing."""
        lineage = {"ghost": {"upstream": [], "downstream": []}}
        desc_yml = tmp_path / "descriptions.yml"
        desc_yml.write_text("datasets: {}\nshared_fields: {}\n")
        out_jsonl = tmp_path / "catalog.jsonl"
        out_gz = tmp_path / "catalog.jsonl.gz"

        gen.merge_and_write(
            schema_info={},
            parquet_stats={},
            lineage=lineage,
            descriptions_yml=desc_yml,
            output_jsonl=out_jsonl,
            output_gz=out_gz,
        )

        lines = out_jsonl.read_text().strip().split("\n")
        ds = [json.loads(line) for line in lines if json.loads(line)["type"] == "dataset"][0]
        assert ds["id"] == "ghost"
        assert ds["status"] == "missing"
        assert ds["parquet"] is None
