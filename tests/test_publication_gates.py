"""Static tests for the R02 publication-gate graph (F02).

These tests read the checked-in workflow files and prove dependency-graph
properties. They do not execute GitHub Actions and are not evidence that remote
branch protection or a protected environment is configured.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load_checker():
    """Load scripts/tools/check_publication_gates.py (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location(
        "check_publication_gates", _SCRIPTS / "tools" / "check_publication_gates.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def checker():
    return _load_checker()


@pytest.fixture(scope="module")
def graph(checker):
    deploy = checker.load_workflow(checker.DEPLOY_FILE)
    ci = checker.load_workflow(checker.CI_FILE)
    parents = checker.build_publication_graph(deploy, ci)
    return checker, parents, checker.publication_nodes(deploy)


class TestStaticGates:
    def test_all_static_checks_pass(self, checker):
        assert checker.validate() == []
        # The checked suite covers the separate evidence boundary too: evidence.yml
        # stays dispatch-only and is never a CI job, so it cannot be promoted to a
        # required gate by accident.
        assert checker.check_evidence_workflow(checker.load_workflow(checker.EVIDENCE_FILE)) == []
        assert "evidence" not in checker.job_map(checker.load_workflow(checker.CI_FILE))

    def test_required_inventory_is_exact(self, checker):
        ci = checker.load_workflow(checker.CI_FILE)
        assert set(checker.job_map(ci)) == set(checker.REQUIRED_JOBS)
        assert len(checker.REQUIRED_JOBS) == 10


class TestPublicationGraph:
    def test_publication_is_build_and_deploy(self, graph):
        _, _, publish = graph
        assert publish == {"deploy:build", "deploy:deploy"}

    def test_success_reaches_publication(self, graph):
        checker, parents, publish = graph
        blocked, _ = checker.publication_blocked(set(), parents, publish)
        assert blocked is False

    @pytest.mark.parametrize("job", ["test", "security", "lint", "pages-e2e"])
    def test_one_failed_required_job_blocks_publication(self, graph, job):
        checker, parents, publish = graph
        blocked, explanation = checker.publication_blocked({f"called:{job}"}, parents, publish)
        assert blocked is True
        assert f"called:{job}" in explanation
        # The blocked node is the build, so the artifact upload never runs.
        assert "deploy:build" in explanation

    def test_cancelled_or_skipped_policy_blocks_publication(self, graph):
        checker, parents, publish = graph
        # GitHub cancels/skips a job when a prerequisite fails, so a missing
        # `policy` result must block the upload exactly like a failure.
        blocked, _ = checker.publication_blocked({"deploy:policy"}, parents, publish)
        assert blocked is True


class TestPublicationPolicyShell:
    def _run_policy(self, checker, ref: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env.update({"GITHUB_REF": ref, "GITHUB_SHA": "0" * 40})
        return subprocess.run(
            ["bash", "-c", checker.policy_command()],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_main_ref_is_accepted(self, checker):
        result = self._run_policy(checker, "refs/heads/main")
        assert result.returncode == 0, result.stdout + result.stderr
        assert "refs/heads/main" in result.stdout

    @pytest.mark.parametrize(
        "ref",
        [
            "refs/heads/develop",
            "refs/heads/feature-r02",
            "refs/tags/v1.2.3",
            "refs/pull/42/merge",
        ],
    )
    def test_manual_dispatch_from_another_ref_is_rejected(self, checker, ref):
        result = self._run_policy(checker, ref)
        assert result.returncode == 1
        assert "::error::" in result.stdout
        assert "refs/heads/main" in result.stdout

    def test_unset_ref_is_rejected(self, checker):
        env = dict(os.environ)
        env.pop("GITHUB_REF", None)
        env["GITHUB_SHA"] = "0" * 40
        result = subprocess.run(
            ["bash", "-c", checker.policy_command()],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 1


class TestDeployWorkflowContent:
    def test_build_asserts_exact_sha_before_upload(self):
        import yaml as _yaml  # local import keeps the module-level imports honest

        deploy_path = (
            Path(__file__).resolve().parent.parent / ".github" / "workflows" / "deploy.yml"
        )
        deploy = _yaml.safe_load(deploy_path.read_text(encoding="utf-8"))
        build = deploy["jobs"]["build"]
        runs = "\n".join(str(step.get("run", "")) for step in build["steps"])
        assert "git rev-parse HEAD" in runs
        assert "GITHUB_SHA" in runs
        assert "refs/heads/main" in runs
        uses = [step.get("uses", "") for step in build["steps"]]
        assert "actions/upload-pages-artifact@v3" in uses
        # The artifact upload must be last among the mutating steps' intent:
        # it is the final step of the build job.
        assert uses[-1] == "actions/upload-pages-artifact@v3"


class TestCheckerIsNotVacuous:
    """Mutating the workflow documents must make the corresponding check fail."""

    @staticmethod
    def _copy(doc: dict) -> dict:
        import copy

        return copy.deepcopy(doc)

    def test_missing_required_job_is_reported(self, checker):
        ci = self._copy(checker.load_workflow(checker.CI_FILE))
        del ci["jobs"]["test"]
        errors = checker.check_ci_workflow(ci)
        assert any("inventory mismatch" in error for error in errors)

    def test_missing_workflow_call_is_reported(self, checker):
        ci = self._copy(checker.load_workflow(checker.CI_FILE))
        del checker._on(ci)["workflow_call"]
        errors = checker.check_ci_workflow(ci)
        assert any("triggers" in error for error in errors)

    def test_missing_validation_edge_is_reported(self, checker):
        deploy = self._copy(checker.load_workflow(checker.DEPLOY_FILE))
        deploy["jobs"]["build"]["needs"] = []
        errors = checker.check_deploy_workflow(deploy)
        assert any("'build' must need 'validate'" in error for error in errors)

    def test_pull_request_trigger_on_deploy_is_reported(self, checker):
        deploy = self._copy(checker.load_workflow(checker.DEPLOY_FILE))
        checker._on(deploy)["pull_request"] = {}
        errors = checker.check_deploy_workflow(deploy)
        assert any("triggers" in error for error in errors)

    def test_continue_on_error_on_publication_path_is_reported(self, checker):
        deploy = self._copy(checker.load_workflow(checker.DEPLOY_FILE))
        deploy["jobs"]["build"]["continue-on-error"] = True
        errors = checker.check_deploy_workflow(deploy)
        assert any("continue-on-error" in error for error in errors)

    @pytest.mark.parametrize(
        ("job_name", "marker"),
        [("security", "pip-audit"), ("test", "pytest")],
    )
    def test_step_level_skip_of_required_gate_is_reported(self, checker, job_name, marker):
        ci = self._copy(checker.load_workflow(checker.CI_FILE))
        steps = ci["jobs"][job_name]["steps"]
        target = next(step for step in steps if marker in str(step.get("run", "")))
        target["if"] = "false"
        errors = checker.check_ci_workflow(ci)
        assert any("conditionally skipped" in error and job_name in error for error in errors), (
            errors
        )

    @pytest.mark.parametrize(
        ("mutate", "expected"),
        [
            (
                lambda jobs: jobs["deploy"].pop("environment"),
                "'deploy' must use the protected github-pages environment",
            ),
            (
                lambda jobs: jobs["build"]["permissions"].pop("pages"),
                "'build' needs narrow pages: write for the artifact upload",
            ),
            (
                lambda jobs: jobs["deploy"]["permissions"].pop("id-token"),
                "'deploy' needs pages: write and id-token: write",
            ),
            (
                lambda jobs: jobs["validate"].__setitem__("permissions", {"contents": "write"}),
                "validate: must not hold write permissions",
            ),
        ],
        ids=["deploy-environment", "build-pages-write", "deploy-id-token", "gate-job-write"],
    )
    def test_protected_publication_permissions_are_reported(self, checker, mutate, expected):
        deploy = self._copy(checker.load_workflow(checker.DEPLOY_FILE))
        mutate(deploy["jobs"])
        errors = checker.check_deploy_workflow(deploy)
        assert any(expected in error for error in errors), errors

    def test_required_job_outside_the_build_ancestry_is_reported(self, checker):
        deploy = self._copy(checker.load_workflow(checker.DEPLOY_FILE))
        ci = self._copy(checker.load_workflow(checker.CI_FILE))
        deploy["jobs"]["build"]["needs"] = ["policy"]
        errors = checker.check_graph(deploy, ci)
        assert any("is not an ancestor of the build" in error for error in errors), errors
