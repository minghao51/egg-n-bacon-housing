"""Tests for the R08 public publication inventory and scanner (F10).

The scanner's acceptance evidence is report-only: baseline inventory passes, an
extra synthetic public file fails, a synthetic sensitive field/token inside gzip
fails with redacted output, a malformed or oversized payload fails clearly, and
the intentional historical (observed-generation) files stay permitted explicitly.
Nothing here asserts that the tool is wired into CI or deploy — that rollout is
blocked on the specification §6 inventory/exception approval.

Fixtures are synthetic by construction: no real secret is copied into a test and
every credential-shaped string below is invented.
"""

from __future__ import annotations

import copy
import gzip
import importlib.util
import io
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOL_PATH = REPO_ROOT / "scripts" / "tools" / "public_inventory.py"
REAL_ALLOWLIST = REPO_ROOT / "scripts" / "tools" / "public_inventory_allowlist.json"
REAL_PUBLIC = REPO_ROOT / "app" / "public"

# Invented credential-shaped values. They are not valid credentials and are never
# expected to work anywhere; they exist so the rules have something to match.
FAKE_AWS_KEY = "AKIAABCDEFGHIJKLMNOP"
FAKE_NRIC = "S1234567A"
FAKE_EMAIL = "published-person@example.invalid"


def _load_tool():
    """Load scripts/tools/public_inventory.py (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("public_inventory", TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve their own module through sys.modules, so register it
    # before executing (scripts/ is not a package).
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load_tool()


def gz(payload: bytes) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as handle:
        handle.write(payload)
    return buffer.getvalue()


def base_groups() -> list[dict]:
    """Small fixture inventory: two public files and two generated dist groups."""
    return [
        {
            "id": "site-root",
            "owner": "fixture",
            "purpose": "root markers",
            "content": "text",
            "scope": ["public", "dist"],
            "exact": [".nojekyll"],
        },
        {
            "id": "pack",
            "owner": "fixture",
            "purpose": "fixture pack payload",
            "content": "json",
            "scope": ["public", "dist"],
            "exact": ["data/pack.json.gz"],
        },
        {
            "id": "astro-pages",
            "owner": "fixture",
            "purpose": "generated html",
            "content": "text",
            "scope": ["dist"],
            "pattern": "(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\\.html",
            "maxFiles": 10,
        },
        {
            "id": "astro-assets",
            "owner": "fixture",
            "purpose": "generated javascript",
            "content": "text",
            "scope": ["dist"],
            "pattern": "_astro/[A-Za-z0-9_.-]+\\.js",
            "maxFiles": 10,
        },
    ]


def build_tree(root: Path, files: dict[str, bytes]) -> None:
    for rel, payload in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)


TODAY = "2026-12-05"  # deterministic clock for exception-expiry tests


def approval_block(**overrides: Any) -> dict[str, Any]:
    block: dict[str, Any] = {
        "status": "approved",
        "approvedOn": "2026-12-04",
        "authority": "fixture owner",
        "scope": "fixture publication surface",
    }
    block.update(overrides)
    return block


def approved_exception(**overrides: Any) -> dict[str, Any]:
    """An approved exception inside the fixture's reviewed scope."""
    entry: dict[str, Any] = {
        "id": "catalog-column-metadata",
        "rule": "person-field-key",
        "file": "data/pack.json.gz",
        "pathPrefixes": [".columns"],
        "rationale": "fixture: column metadata, not row values",
        "owner": "fixture",
        "approvedOn": "2026-12-04",
        "expires": "2027-06-04",
    }
    entry.update(overrides)
    return entry


def build_fixture(
    tmp_path: Path,
    *,
    public: dict[str, bytes] | None = None,
    dist_extra: dict[str, bytes] | None = None,
    groups: list[dict] | None = None,
    exceptions: list[dict] | None = None,
    approval: dict[str, Any] | None = None,
) -> tuple[Path, Path, Path]:
    """Create a source tree, its artifact mirror and an approved allowlist."""
    public_files = (
        public if public is not None else {".nojekyll": b"", "data/pack.json.gz": gz(b"{}")}
    )
    public_dir = tmp_path / "public"
    dist_dir = tmp_path / "dist"
    build_tree(public_dir, public_files)
    build_tree(dist_dir, public_files)
    build_tree(
        dist_dir,
        {
            "index.html": b"<html><body>fixture</body></html>\n",
            "_astro/app.js": b"console.log('fixture');\n",
            **(dist_extra or {}),
        },
    )
    document: dict[str, Any] = {
        "schemaVersion": 1,
        "approval": approval_block() if approval is None else approval,
        "groups": groups if groups is not None else base_groups(),
        "exceptions": exceptions or [],
    }
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return public_dir, dist_dir, allowlist


def run_tool(
    tool,
    capsys,
    *,
    public_dir: Path,
    dist_dir: Path,
    allowlist: Path,
    extra_args: list[str] | None = None,
) -> tuple[int, str]:
    argv = [
        "--public-dir",
        str(public_dir),
        "--dist-dir",
        str(dist_dir),
        "--allowlist",
        str(allowlist),
        *(extra_args or []),
    ]
    code = tool.main(argv)
    captured = capsys.readouterr()
    return code, captured.out + captured.err


class TestBaseline:
    def test_real_public_tree_passes_under_the_recorded_approval(self, tool, tmp_path, capsys):
        """The approved surface is inventoried, scanned and clean.

        The artifact tree is a mirror of the real public tree plus one generated
        page/asset per dist-only group, so the check does not depend on a local
        `app/dist` build existing (CI runs pytest without a frontend build).
        """
        dist_dir = tmp_path / "dist"
        shutil.copytree(REAL_PUBLIC, dist_dir)
        build_tree(
            dist_dir,
            {
                "index.html": b"<html><body>mirror</body></html>\n",
                "_astro/app.js": b"export const mirrored = true;\n",
            },
        )
        code, output = run_tool(
            tool,
            capsys,
            public_dir=REAL_PUBLIC,
            dist_dir=dist_dir,
            allowlist=REAL_ALLOWLIST,
            extra_args=["--report-only"],
        )
        assert code == 0, output
        assert "INVENTORY source: 88 files" in output
        assert "opaque assets" in output
        assert "APPROVAL: inventory approved on 2026-12-04" in output
        assert "STATUS: PASS" in output
        assert "suppressed by approved exceptions" in output
        # Suppression is disclosed per finding, never silent.
        assert "EXEMPT [person-field-key]" in output
        assert "approved exception catalog-parquet-column-metadata" in output

    def test_real_inventory_exposes_manifest_coverage_gap(self, tool, tmp_path, capsys):
        """Manifests are not a complete inventory: most public data files are not named."""
        dist_dir = tmp_path / "dist"
        shutil.copytree(REAL_PUBLIC, dist_dir)
        build_tree(dist_dir, {"index.html": b"<html></html>\n", "_astro/app.js": b"//\n"})
        report_path = tmp_path / "inventory.json"
        code, output = run_tool(
            tool,
            capsys,
            public_dir=REAL_PUBLIC,
            dist_dir=dist_dir,
            allowlist=REAL_ALLOWLIST,
            extra_args=["--json-report", str(report_path)],
        )
        assert code == 0, output
        assert "STATUS: PASS" in output
        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert report["approval"]["status"] == "approved"
        assert report["approval"]["approvedOn"] == "2026-12-04"
        assert all(entry["approvedOn"] for entry in report["exceptions"])
        manifests = report["manifests"]
        assert manifests["dataFiles"] == 86
        assert manifests["uncovered"] > 0
        assert manifests["covered"] + manifests["uncovered"] == manifests["dataFiles"]
        # The registered groups are what makes those uncovered files explicit.
        grouped = {group["id"] for group in report["trees"]["public"]["groups"]}
        assert {"research-figure", "observed-generation", "catalog"} <= grouped

    def test_fixture_tree_passes(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(tmp_path)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 0, output
        assert "STATUS: PASS" in output


class TestInventoryFailures:
    def test_extra_public_file_fails(self, tool, tmp_path, capsys):
        public = {".nojekyll": b"", "data/pack.json.gz": gz(b"{}"), "data/extra.json": b"{}"}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "unlisted-file" in output or "public:data/extra.json" in output
        assert "STATUS: FAIL" in output

    def test_unlisted_artifact_file_fails(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path, dist_extra={"data/unowned.pack": b"binary"}
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "dist:data/unowned.pack" in output

    def test_artifact_drift_fails(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(tmp_path)
        (dist_dir / "data" / "pack.json.gz").write_bytes(gz(b'{"tampered":true}'))
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "artifact-drift" in output

    def test_missing_artifact_copy_fails(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(tmp_path)
        (dist_dir / "data" / "pack.json.gz").unlink()
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "artifact-missing" in output

    def test_group_file_ceiling_fails(self, tool, tmp_path, capsys):
        """A generated group has a reviewed ceiling, so a bulk addition needs review."""
        groups = base_groups()
        groups.append(
            {
                "id": "research-figure",
                "owner": "fixture",
                "purpose": "generated figures with a reviewed ceiling",
                "content": "binary",
                "scope": ["public", "dist"],
                "pattern": "data/analysis/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\\.png",
                "maxFiles": 1,
            }
        )
        public = {
            ".nojekyll": b"",
            "data/pack.json.gz": gz(b"{}"),
            "data/analysis/a.png": b"\x89PNG-a",
            "data/analysis/b.png": b"\x89PNG-b",
        }
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public, groups=groups)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "group-file-limit" in output

    def test_missing_dist_tree_is_incomplete_not_a_pass(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(tmp_path)
        shutil.rmtree(dist_dir)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "STATUS: INCOMPLETE" in output
        assert "tree-missing" in output

    def test_missing_declared_file_is_incomplete(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path, public={".nojekyll": b""}, dist_extra={}
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "missing-declared-file" in output


class TestScanner:
    def test_credential_inside_gzip_fails_with_redacted_output(self, tool, tmp_path, capsys):
        payload = json.dumps({"exporter": {"api_key": FAKE_AWS_KEY}}).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        report_path = tmp_path / "inventory.json"
        code, output = run_tool(
            tool,
            capsys,
            public_dir=public_dir,
            dist_dir=dist_dir,
            allowlist=allowlist,
            extra_args=["--json-report", str(report_path)],
        )
        assert code == 1
        assert "credential-pattern" in output
        assert "aws-access-key-id" in output
        assert "redacted" in output
        # Redaction: neither the console output nor the JSON report carries the value.
        assert FAKE_AWS_KEY not in output
        assert FAKE_AWS_KEY not in report_path.read_text(encoding="utf-8")

    def test_person_level_field_inside_gzip_fails(self, tool, tmp_path, capsys):
        payload = json.dumps(
            {"rows": [{"nric": FAKE_NRIC, "email_address": FAKE_EMAIL, "town": "BEDOK"}]}
        ).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "person-field-key" in output
        assert "'nric'" in output
        assert "'email_address'" in output
        # Field names are reported; values never are.
        assert FAKE_NRIC not in output
        assert FAKE_EMAIL not in output

    def test_aggregate_labels_and_units_are_not_person_fields(self, tool, tmp_path, capsys):
        payload = json.dumps(
            {
                "whole": [{"name": "ANG MO KIO - Condominium", "id": "month_2026_10"}],
                "metrics": {"medianPrice": {"unit": "SGD", "postal_district": 12}},
            }
        ).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 0, output

    def test_malformed_gzip_fails_clearly(self, tool, tmp_path, capsys):
        public = {".nojekyll": b"", "data/pack.json.gz": b"\x1f\x8b\x08\x00not-really-gzip"}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "malformed-gzip" in output
        assert "STATUS: INCOMPLETE" in output

    def test_truncated_gzip_fails_clearly(self, tool, tmp_path, capsys):
        intact = gz(json.dumps({"rows": list(range(200))}).encode())
        public = {".nojekyll": b"", "data/pack.json.gz": intact[: len(intact) // 2]}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "truncated-gzip" in output or "malformed-gzip" in output

    def test_decoded_size_limit_fails_clearly(self, tool, tmp_path, capsys):
        payload = json.dumps({"pad": "x" * 4096}).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool,
            capsys,
            public_dir=public_dir,
            dist_dir=dist_dir,
            allowlist=allowlist,
            extra_args=["--max-decoded-bytes", "64"],
        )
        assert code == 1
        assert "decoded-size-limit-exceeded" in output
        assert "unscannable asset is not a scanned-clean asset" in output

    def test_file_size_limit_fails_clearly(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(tmp_path)
        code, output = run_tool(
            tool,
            capsys,
            public_dir=public_dir,
            dist_dir=dist_dir,
            allowlist=allowlist,
            extra_args=["--max-file-bytes", "2"],
        )
        assert code == 1
        assert "file-size-limit-exceeded" in output

    def test_malformed_json_fails_clearly(self, tool, tmp_path, capsys):
        public = {".nojekyll": b"", "data/pack.json.gz": gz(b"{not json")}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "malformed-json" in output

    def test_unlimited_report_only_still_fails_incomplete_scan(self, tool, tmp_path, capsys):
        """--report-only stages policy findings; it must never hide an unscanned asset."""
        public = {".nojekyll": b"", "data/pack.json.gz": b"\x1f\x8b\x08\x00broken"}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool,
            capsys,
            public_dir=public_dir,
            dist_dir=dist_dir,
            allowlist=allowlist,
            extra_args=["--report-only"],
        )
        assert code == 1
        assert "STATUS: INCOMPLETE" in output

    def test_report_only_downgrades_policy_violations(self, tool, tmp_path, capsys):
        public = {".nojekyll": b"", "data/pack.json.gz": gz(b"{}"), "data/extra.json": b"{}"}
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public)
        code, output = run_tool(
            tool,
            capsys,
            public_dir=public_dir,
            dist_dir=dist_dir,
            allowlist=allowlist,
            extra_args=["--report-only"],
        )
        assert code == 0
        assert "POLICY: report-only (NOT ENFORCED)" in output
        assert "WOULD-FAIL" in output
        assert "STATUS: WOULD FAIL" in output


class TestExceptionsAndHistory:
    def test_intentional_historical_generations_are_permitted(self, tool, tmp_path, capsys):
        generation_a = "a" * 64
        generation_b = "b" * 64
        groups = base_groups() + [
            {
                "id": "observed-generation",
                "owner": "fixture",
                "purpose": "historical content-addressed packs",
                "content": "json",
                "scope": ["public", "dist"],
                "pattern": (
                    "data/observed/[0-9a-f]{64}/"
                    "(?:area-monthly-all|area-monthly-condo|area-monthly-ec|area-monthly-hdb"
                    "|periods|summary)\\.json\\.gz"
                ),
                "maxFiles": 12,
            }
        ]
        public = {
            ".nojekyll": b"",
            "data/pack.json.gz": gz(b"{}"),
            f"data/observed/{generation_a}/periods.json.gz": gz(b"{}"),
            f"data/observed/{generation_a}/summary.json.gz": gz(b"{}"),
            f"data/observed/{generation_b}/periods.json.gz": gz(b"{}"),
        }
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public, groups=groups)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 0, output
        assert "STATUS: PASS" in output

    def test_generation_shaped_path_outside_the_pattern_fails(self, tool, tmp_path, capsys):
        groups = base_groups() + [
            {
                "id": "observed-generation",
                "owner": "fixture",
                "purpose": "historical content-addressed packs",
                "content": "json",
                "scope": ["public", "dist"],
                "pattern": "data/observed/[0-9a-f]{64}/(?:periods|summary)\\.json\\.gz",
                "maxFiles": 12,
            }
        ]
        public = {
            "data/observed/legacy/periods.json.gz": gz(b"{}"),
            "data/observed/" + "a" * 64 + "/extra.json.gz": gz(b"{}"),
        }
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, public=public, groups=groups)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "unlisted-file" in output

    def test_approved_exception_suppresses_only_its_scoped_findings(self, tool, tmp_path, capsys):
        payload = json.dumps({"columns": {"address": {"type": "string"}}}).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path, public=public, exceptions=[approved_exception()]
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 0, output
        assert "STATUS: PASS" in output
        assert "EXEMPT [person-field-key]" in output
        assert "approved exception catalog-column-metadata" in output
        assert "expires 2027-06-04" in output
        assert "EXCEPTION catalog-column-metadata: APPROVED 2026-12-04 -> 2027-06-04" in output

    def test_approved_exception_does_not_cover_another_rule(self, tool, tmp_path, capsys):
        """Scope is exact: a metadata exception never hides a credential match."""
        payload = json.dumps({"columns": {"address": "x"}, "token": FAKE_AWS_KEY}).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path, public=public, exceptions=[approved_exception()]
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        assert "aws-access-key-id" in output
        assert FAKE_AWS_KEY not in output
        assert "STATUS: FAIL" in output

    def test_exception_prefix_needs_a_path_segment_boundary(self, tool, tmp_path, capsys):
        """A near-prefix is outside the approved subtree and must still fail.

        The approved `.parquet.columns` prefix may not spill into a sibling key
        such as `.parquet.columns_backup.address`.
        """
        payload = json.dumps(
            {
                "parquet": {
                    "columns": {"address": {"type": "string"}},
                    "columns_backup": {"address": {"type": "string"}},
                }
            }
        ).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path,
            public=public,
            exceptions=[approved_exception(pathPrefixes=[".parquet.columns"])],
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        # The approved subtree is exempt and disclosed …
        assert "EXEMPT [person-field-key]" in output
        assert ".parquet.columns.address" in output
        # … the sibling key is NOT exempt and still fails in both trees.
        assert "FAIL [person-field-key]" in output
        assert ".parquet.columns_backup.address" in output
        assert output.count(".parquet.columns_backup.address") == 2
        assert "STATUS: FAIL" in output

    def test_exception_prefix_boundary_semantics(self, tool):
        within = tool._within_path_prefix
        assert within(".parquet.columns", ".parquet.columns")
        assert within(".parquet.columns.block", ".parquet.columns")
        assert within(".parquet.columns[0].block", ".parquet.columns")
        assert not within(".parquet.columns_backup.address", ".parquet.columns")
        assert not within(".parquet.columnsX", ".parquet.columns")
        assert not within(".parquet.column", ".parquet.columns")
        assert not within(".schema.fields", ".parquet.columns")

    def test_exception_outside_its_prefix_does_not_mask_a_record_field(
        self, tool, tmp_path, capsys
    ):
        payload = json.dumps({"columns": {"address": "x"}, "rows": [{"address": "y"}]}).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path, public=public, exceptions=[approved_exception()]
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 1
        # The metadata hit is suppressed and disclosed; the record-level hit fails.
        assert "EXEMPT [person-field-key]" in output
        assert ".columns.address" in output
        assert "rows[0].address" in output
        assert "STATUS: FAIL" in output

    def test_unused_exception_is_warned(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path,
            exceptions=[approved_exception(id="stale-exception", pathPrefixes=[".rows"])],
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 0, output
        assert "unused-exception" in output
        assert "suppressed nothing" in output


class TestApprovalAndExpiry:
    def test_unapproved_inventory_is_refused(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path, approval=approval_block(status="proposed")
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 2
        assert "CONFIG" in output
        assert "not approved" in output

    def test_missing_approval_block_is_refused(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, approval={})
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 2
        assert "approval" in output

    def test_approved_exception_must_record_approval_and_expiry(self, tool, tmp_path, capsys):
        for field in ("approvedOn", "expires"):
            exception = approved_exception()
            del exception[field]
            public_dir, dist_dir, allowlist = build_fixture(
                tmp_path / field, exceptions=[exception]
            )
            code, output = run_tool(
                tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
            )
            assert code == 2
            assert field in output

    def test_expiry_before_approval_is_refused(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path,
            exceptions=[approved_exception(expires="2026-12-03")],
        )
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 2
        assert "precedes" in output

    def test_expired_exception_fails_closed(self, tool, tmp_path, capsys):
        payload = json.dumps({"columns": {"address": {"type": "string"}}}).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path,
            public=public,
            exceptions=[approved_exception(expires="2027-06-04")],
        )
        code, output = run_tool(
            tool,
            capsys,
            public_dir=public_dir,
            dist_dir=dist_dir,
            allowlist=allowlist,
            extra_args=["--today", "2027-06-05"],
        )
        assert code == 1
        assert "expired-exception" in output
        assert "FAILS CLOSED" in output
        # No suppression survives expiry: the finding is a violation again.
        assert "EXEMPT" not in output or "EXPIRED" in output
        assert "STATUS: INCOMPLETE" in output

    def test_expired_exception_also_fails_report_only(self, tool, tmp_path, capsys):
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path, exceptions=[approved_exception(expires="2027-06-04")]
        )
        code, output = run_tool(
            tool,
            capsys,
            public_dir=public_dir,
            dist_dir=dist_dir,
            allowlist=allowlist,
            extra_args=["--report-only", "--today", "2027-06-05"],
        )
        # report-only stages policy findings; an expired approval is never staged.
        assert code == 1
        assert "expired-exception" in output

    def test_exception_is_valid_on_its_expiry_date(self, tool, tmp_path, capsys):
        payload = json.dumps({"columns": {"address": "x"}}).encode()
        public = {".nojekyll": b"", "data/pack.json.gz": gz(payload)}
        public_dir, dist_dir, allowlist = build_fixture(
            tmp_path, public=public, exceptions=[approved_exception(expires="2027-06-04")]
        )
        code, output = run_tool(
            tool,
            capsys,
            public_dir=public_dir,
            dist_dir=dist_dir,
            allowlist=allowlist,
            extra_args=["--today", "2027-06-04"],
        )
        assert code == 0, output
        assert "STATUS: PASS" in output

    def test_live_allowlist_records_the_approval_and_expiry(self, tool):
        allowlist = tool.Allowlist.load(REAL_ALLOWLIST)
        assert allowlist.approval.status == "approved"
        assert allowlist.approval.approved_on == tool.date(2026, 12, 4)
        assert allowlist.approval.authority.strip()
        assert {exception.id for exception in allowlist.exceptions} == {
            "catalog-parquet-column-metadata",
            "catalog-schema-field-metadata",
        }
        for exception in allowlist.exceptions:
            assert exception.approved_on == tool.date(2026, 12, 4)
            assert exception.expires == tool.date(2027, 6, 4)
            assert "generate_catalog.py" in exception.owner
            assert exception.path_prefixes


class TestWorkflowWiring:
    """The approved gate is wired into the existing jobs, before artifact upload."""

    @staticmethod
    def _workflow(name: str) -> dict[str, Any]:
        import yaml

        path = REPO_ROOT / ".github" / "workflows" / name
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    @staticmethod
    def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
        return list(job["steps"])

    @staticmethod
    def _index(steps: list[dict[str, Any]], needle: str) -> int:
        for index, step in enumerate(steps):
            haystack = f"{step.get('name', '')}\n{step.get('uses', '')}\n{step.get('run', '')}"
            if needle in haystack:
                return index
        raise AssertionError(f"step containing {needle!r} not found")

    def test_deploy_runs_the_gate_before_the_pages_upload(self):
        build = self._workflow("deploy.yml")["jobs"]["build"]
        steps = self._steps(build)
        inventory = self._index(steps, "scripts/tools/public_inventory.py")
        upload = self._index(steps, "actions/upload-pages-artifact")
        assert inventory < upload
        assert "uv run" in steps[inventory]["run"]
        assert steps[inventory].get("if") is None
        assert steps[inventory].get("continue-on-error") is None
        # Pinned Python/uv provisioning exists in the same job, before the gate.
        provision = self._index(steps, "astral-sh/setup-uv")
        assert provision < inventory
        # The upload stays the last action-bearing step (R02 expects this).
        uses = [step.get("uses", "") for step in steps if step.get("uses")]
        assert uses[-1] == "actions/upload-pages-artifact@v3"

    def test_ci_e2e_job_runs_the_gate_on_its_built_artifact(self):
        e2e = self._workflow("ci.yml")["jobs"]["e2e"]
        steps = self._steps(e2e)
        build = self._index(steps, "bun run build")
        inventory = self._index(steps, "scripts/tools/public_inventory.py")
        assert build < inventory
        assert steps[inventory].get("if") is None
        assert steps[inventory].get("continue-on-error") is None
        assert self._index(steps, "astral-sh/setup-uv") < inventory

    def test_r02_publication_graph_still_validates(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "check_publication_gates",
            REPO_ROOT / "scripts" / "tools" / "check_publication_gates.py",
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert module.validate() == []


class TestAllowlistContract:
    def test_catch_all_pattern_is_refused(self, tool, tmp_path, capsys):
        groups = copy.deepcopy(base_groups())
        groups.append(
            {
                "id": "everything-else",
                "owner": "fixture",
                "purpose": "permissive catch-all",
                "content": "text",
                "scope": ["public", "dist"],
                "pattern": "data/.*",
            }
        )
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, groups=groups)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 2
        assert "CONFIG" in output
        assert "catch-all" in output

    def test_group_requires_owner_purpose_and_content(self, tool, tmp_path, capsys):
        groups = base_groups()
        del groups[0]["owner"]
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, groups=groups)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 2
        assert "owner" in output

    def test_both_exact_and_pattern_is_refused(self, tool, tmp_path, capsys):
        groups = base_groups()
        groups[0]["pattern"] = "site-root/.*"
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, groups=groups)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 2
        assert "exactly one of 'exact' or 'pattern'" in output

    def test_duplicate_exact_path_is_refused(self, tool, tmp_path, capsys):
        groups = base_groups()
        groups.append(
            {
                "id": "duplicate",
                "owner": "fixture",
                "purpose": "duplicate claim",
                "content": "text",
                "scope": ["public"],
                "exact": [".nojekyll"],
            }
        )
        public_dir, dist_dir, allowlist = build_fixture(tmp_path, groups=groups)
        code, output = run_tool(
            tool, capsys, public_dir=public_dir, dist_dir=dist_dir, allowlist=allowlist
        )
        assert code == 2
        assert "listed by both" in output

    def test_real_allowlist_declares_every_group_with_owner_and_purpose(self, tool):
        allowlist = tool.Allowlist.load(REAL_ALLOWLIST)
        assert allowlist.groups
        for group in allowlist.groups:
            assert group.owner.strip()
            assert group.purpose.strip()
            assert group.exact is not None or group.pattern is not None
            # No permissive data/** rule: every pattern is suffix-constrained.
            if group.pattern is not None:
                assert group.pattern.pattern != "data/.*"
                assert group.pattern.fullmatch("data/anything.json.gz") is None
        for exception in allowlist.exceptions:
            assert exception.rationale.strip()
            assert exception.owner.strip()

    def test_classify_treats_dotfile_as_text(self, tool):
        assert tool.classify(".nojekyll") == ("text", False)
        assert tool.classify("favicon.svg") == ("text", False)
        assert tool.classify("data/catalog.jsonl.gz") == ("jsonl", True)
        assert tool.classify("data/analysis/mrt_impact/x.png") == ("binary", False)
        assert tool.classify("data/planning_areas.geojson.gz") == ("geojson", True)


class TestRedaction:
    def test_credential_match_is_redacted_to_fingerprint(self, tool):
        findings: list[Any] = []
        tool.scan_credentials(
            "public", "data/pack.json", json.dumps({"token": FAKE_AWS_KEY}), findings
        )
        assert findings
        assert all(finding.kind == "credential-pattern" for finding in findings)
        assert any(finding.rule == "aws-access-key-id" for finding in findings)
        rendered = " ".join(f"{finding.rule} {finding.detail}" for finding in findings)
        assert FAKE_AWS_KEY not in rendered
        assert "sha256=" in rendered

    def test_benign_digest_is_not_a_credential(self, tool):
        findings: list[dict] = []
        digest = "0" * 64
        tool.scan_credentials("public", "data/pack.json", json.dumps({"sha256": digest}), findings)
        assert findings == []
