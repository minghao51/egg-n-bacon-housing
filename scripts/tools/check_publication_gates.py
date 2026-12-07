#!/usr/bin/env python3
"""Static check that publication depends on the required validation gates (R02/F02).

This is a *workflow-graph* check. It reads the checked-in GitHub Actions files and
proves that:

* every required validation job exists exactly once, in the workflow that CI runs
  and that deployment calls as a reusable workflow;
* the deploy workflow's publication path is ``policy -> validate -> build ->
  deploy``, so a failure, cancellation or unexpected skip of any required job
  blocks the Pages artifact upload and the deployment;
* only ``refs/heads/main`` may publish (push or manual dispatch);
* PR/CI tokens stay read-only and Pages permissions are limited to the jobs that
  publish;
* the dispatch-only scientific evidence workflow is separate and is not silently
  promoted to a required gate.

It does not execute GitHub Actions, so a pass is *not* evidence that remote
branch protection or a protected environment is configured. Run it locally, or
through ``tests/test_publication_gates.py``.

Usage:
    uv run python scripts/tools/check_publication_gates.py
    uv run python scripts/tools/check_publication_gates.py --fail-job test
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"

CI_FILE = "ci.yml"
DEPLOY_FILE = "deploy.yml"
EVIDENCE_FILE = "evidence.yml"

REUSABLE_WORKFLOW = "./.github/workflows/ci.yml"

# spec §5 R02: the baseline required inventory. Overlapping jobs are kept, never
# collapsed: `security` audits the dev environment, `audit-python` audits every
# group in the frozen lock, `audit-frontend` audits the Bun lock, `e2e` covers the
# root base and `pages-e2e` the Pages base path.
REQUIRED_JOBS = (
    "lint",
    "typecheck",
    "security",
    "audit-python",
    "audit-frontend",
    "catalog",
    "test",
    "frontend",
    "e2e",
    "pages-e2e",
)

PUBLISH_ACTIONS = (
    "actions/upload-pages-artifact",
    "actions/deploy-pages",
)

# The only conditional steps a required job may carry: failure-report uploads.
# Every substantive install/build/test/audit step must run unconditionally, or a
# future `if:` could skip a gate while the job still reports green.
CONDITIONAL_STEP_ACTIONS = ("actions/upload-artifact",)

PROTECTIONS = (
    ".github/security-audit-exceptions.yml",
    "git diff --exit-code -- app/public/data/catalog.jsonl.gz",
    "tests/e2e/pages-base.spec.ts",
    "tests/e2e/nav-current.spec.ts",
)


class WorkflowError(ValueError):
    """A workflow file is missing or not a mapping."""


def load_workflow(name: str) -> dict[Any, Any]:
    path = WORKFLOW_DIR / name
    if not path.is_file():
        raise WorkflowError(f"{name}: file not found")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise WorkflowError(f"{name}: not a YAML mapping")
    return data


def _on(doc: Mapping[Any, Any]) -> Any:
    raw = doc.get("on")
    return doc.get(True) if raw is None else raw


def trigger_names(doc: Mapping[Any, Any]) -> set[str]:
    """Return the trigger names; PyYAML reads an unquoted ``on`` as boolean True."""
    raw = _on(doc)
    if isinstance(raw, str):
        return {raw}
    if isinstance(raw, list):
        return {str(item) for item in raw}
    if isinstance(raw, dict):
        return {str(key) for key in raw}
    return set()


def job_map(doc: Mapping[Any, Any]) -> dict[str, Any]:
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict):
        return {}
    return {str(key): value for key, value in jobs.items()}


def needs_of(job: Mapping[Any, Any]) -> list[str]:
    needs = job.get("needs")
    if isinstance(needs, str):
        return [needs]
    if isinstance(needs, list):
        return [str(item) for item in needs]
    return []


def step_actions(job: Mapping[Any, Any]) -> list[str]:
    steps = job.get("steps")
    if not isinstance(steps, list):
        return []
    return [
        str(step["uses"])
        for step in steps
        if isinstance(step, dict) and isinstance(step.get("uses"), str)
    ]


def step_runs(job: Mapping[Any, Any]) -> list[str]:
    steps = job.get("steps")
    if not isinstance(steps, list):
        return []
    return [
        str(step["run"])
        for step in steps
        if isinstance(step, dict) and isinstance(step.get("run"), str)
    ]


def job_text(job: Mapping[Any, Any]) -> str:
    return "\n".join(step_runs(job))


def is_publish_action(action: str) -> bool:
    """Match an action reference with or without its ``@vN`` suffix."""
    return action.split("@", 1)[0] in PUBLISH_ACTIONS


def _write_permissions(permissions: Any) -> dict[str, str]:
    if not isinstance(permissions, dict):
        return {}
    return {str(key): str(value) for key, value in permissions.items() if value != "read"}


def check_ci_workflow(doc: Mapping[Any, Any]) -> list[str]:
    """CI owns every required gate, is read-only and is callable by deployment."""
    errors: list[str] = []
    expected_triggers = {"push", "pull_request", "workflow_dispatch", "workflow_call"}
    if trigger_names(doc) != expected_triggers:
        errors.append(
            f"{CI_FILE}: triggers must be {sorted(expected_triggers)}, "
            f"got {sorted(trigger_names(doc))}"
        )
    writes = _write_permissions(doc.get("permissions"))
    if writes:
        errors.append(f"{CI_FILE}: the CI/reusable token must be read-only, got writes {writes}")

    jobs = job_map(doc)
    if set(jobs) != set(REQUIRED_JOBS):
        missing = sorted(set(REQUIRED_JOBS) - set(jobs))
        extra = sorted(set(jobs) - set(REQUIRED_JOBS))
        errors.append(
            f"{CI_FILE}: required job inventory mismatch (missing={missing}, extra={extra})"
        )

    for name, job in jobs.items():
        if job.get("continue-on-error") is True:
            errors.append(f"{CI_FILE}:{name}: continue-on-error would let a failed gate pass")
        if job.get("if") is not None:
            errors.append(
                f"{CI_FILE}:{name}: required jobs must not be conditionally skipped (if: {job['if']!r})"
            )
        for step in job.get("steps") or []:
            if not isinstance(step, dict):
                continue
            if step.get("continue-on-error") is True:
                errors.append(f"{CI_FILE}:{name}: a step uses continue-on-error")
            if step.get("if") is not None:
                action = str(step.get("uses", "")).split("@", 1)[0]
                if action not in CONDITIONAL_STEP_ACTIONS:
                    label = str(
                        step.get("name") or action or step.get("run") or "unnamed"
                    ).splitlines()[0][:80]
                    errors.append(
                        f"{CI_FILE}:{name}: step {label!r} is conditionally skipped "
                        f"(if: {step['if']!r}); only report uploads may be conditional"
                    )
        for action in step_actions(job):
            if is_publish_action(action):
                errors.append(f"{CI_FILE}:{name}: CI must not publish Pages artifacts")

    text = "\n".join(job_text(job) for job in jobs.values())
    for line in text.splitlines():
        if "bun install" in line and "--frozen-lockfile" not in line:
            errors.append(f"{CI_FILE}: non-frozen Bun install: {line.strip()}")
        if "uv sync" in line and "--locked" not in line and "--frozen" not in line:
            errors.append(f"{CI_FILE}: non-locked uv sync: {line.strip()}")
    for required in PROTECTIONS:
        if required not in text:
            errors.append(f"{CI_FILE}: required protection {required!r} is missing")
    return errors


def check_deploy_workflow(doc: Mapping[Any, Any]) -> list[str]:
    """Deploy must gate publication on the reusable gates and the main ref."""
    errors: list[str] = []
    if trigger_names(doc) != {"push", "workflow_dispatch"}:
        errors.append(
            f"{DEPLOY_FILE}: triggers must be ['push', 'workflow_dispatch'], "
            f"got {sorted(trigger_names(doc))}"
        )
    raw_on = _on(doc)
    push = raw_on.get("push") if isinstance(raw_on, dict) else None
    branches = push.get("branches") if isinstance(push, dict) else None
    if branches != ["main"]:
        errors.append(
            f"{DEPLOY_FILE}: push must be restricted to branches ['main'], got {branches}"
        )

    top_writes = _write_permissions(doc.get("permissions"))
    if top_writes:
        errors.append(
            f"{DEPLOY_FILE}: workflow-level permissions must be read-only, got {top_writes}"
        )

    jobs = job_map(doc)
    expected = {"policy", "validate", "build", "deploy"}
    if set(jobs) != expected:
        errors.append(f"{DEPLOY_FILE}: expected jobs {sorted(expected)}, got {sorted(jobs)}")
        return errors

    if needs_of(jobs["policy"]):
        errors.append(f"{DEPLOY_FILE}: 'policy' must run first")
    if needs_of(jobs["validate"]) != ["policy"]:
        errors.append(f"{DEPLOY_FILE}: 'validate' must need ['policy']")
    if jobs["validate"].get("uses") != REUSABLE_WORKFLOW:
        errors.append(f"{DEPLOY_FILE}: 'validate' must call {REUSABLE_WORKFLOW}")
    if "validate" not in needs_of(jobs["build"]):
        errors.append(f"{DEPLOY_FILE}: 'build' must need 'validate'")
    if not {"validate", "build"}.issubset(set(needs_of(jobs["deploy"]))):
        errors.append(f"{DEPLOY_FILE}: 'deploy' must need both 'validate' and 'build'")

    environment = jobs["deploy"].get("environment")
    env_name = environment.get("name") if isinstance(environment, dict) else environment
    if env_name != "github-pages":
        errors.append(f"{DEPLOY_FILE}: 'deploy' must use the protected github-pages environment")

    for name in ("build", "deploy"):
        if jobs[name].get("continue-on-error") is True:
            errors.append(
                f"{DEPLOY_FILE}:{name}: continue-on-error is forbidden on the publication path"
            )
        if jobs[name].get("if") is not None:
            errors.append(f"{DEPLOY_FILE}:{name}: no 'if' may bypass the publication dependency")

    build_actions = {action.split("@")[0] for action in step_actions(jobs["build"])}
    if "actions/upload-pages-artifact" not in build_actions:
        errors.append(f"{DEPLOY_FILE}: 'build' must upload the Pages artifact")
    deploy_actions = {action.split("@")[0] for action in step_actions(jobs["deploy"])}
    if "actions/deploy-pages" not in deploy_actions:
        errors.append(f"{DEPLOY_FILE}: 'deploy' must use actions/deploy-pages")

    build_permissions = jobs["build"].get("permissions") or {}
    deploy_permissions = jobs["deploy"].get("permissions") or {}
    if build_permissions.get("pages") != "write":
        errors.append(f"{DEPLOY_FILE}: 'build' needs narrow pages: write for the artifact upload")
    if deploy_permissions.get("pages") != "write" or deploy_permissions.get("id-token") != "write":
        errors.append(f"{DEPLOY_FILE}: 'deploy' needs pages: write and id-token: write")
    for name in ("policy", "validate"):
        job_permissions = jobs[name].get("permissions") or {}
        if _write_permissions(job_permissions):
            errors.append(f"{DEPLOY_FILE}:{name}: must not hold write permissions")

    policy_text = job_text(jobs["policy"])
    if "refs/heads/main" not in policy_text or "GITHUB_REF" not in policy_text:
        errors.append(f"{DEPLOY_FILE}: 'policy' must reject non-main refs explicitly")
    build_text = job_text(jobs["build"])
    for required in ("refs/heads/main", "GITHUB_SHA", "git rev-parse HEAD"):
        if required not in build_text:
            errors.append(f"{DEPLOY_FILE}: 'build' must assert {required} before uploading")
    if "bun install --frozen-lockfile" not in build_text:
        errors.append(f"{DEPLOY_FILE}: 'build' must keep the frozen Bun install")
    for required in PROTECTIONS[1:]:
        if required not in build_text:
            errors.append(f"{DEPLOY_FILE}: 'build' lost required protection {required!r}")
    return errors


def check_evidence_workflow(doc: Mapping[Any, Any]) -> list[str]:
    """The scientific evidence gate stays dispatch-only and outside publication."""
    errors: list[str] = []
    if trigger_names(doc) != {"workflow_dispatch"}:
        errors.append(
            f"{EVIDENCE_FILE}: must stay dispatch-only (separate boundary), "
            f"got {sorted(trigger_names(doc))}"
        )
    return errors


def build_publication_graph(
    deploy: Mapping[Any, Any], reusable: Mapping[Any, Any]
) -> dict[str, set[str]]:
    """Return a child -> parents map for the deploy run, with called jobs expanded.

    A reusable-workflow call only succeeds when every called job succeeds, so the
    called jobs are treated as parents of the calling job and as children of the
    caller's own ``needs``.
    """
    deploy_jobs = job_map(deploy)
    called_jobs = job_map(reusable)
    parents: dict[str, set[str]] = {}

    def add(child: str, parent: str) -> None:
        parents.setdefault(child, set()).add(parent)

    for name, job in deploy_jobs.items():
        node = f"deploy:{name}"
        parents.setdefault(node, set())
        for need in needs_of(job):
            add(node, f"deploy:{need}")
        if job.get("uses") == REUSABLE_WORKFLOW:
            for sub in called_jobs:
                # The caller succeeds only if every called job succeeds, so the
                # called jobs are the caller's prerequisites (its parents).
                add(node, f"called:{sub}")
                for need in needs_of(job):
                    add(f"called:{sub}", f"deploy:{need}")
    return parents


def ancestors(node: str, parents: Mapping[str, set[str]]) -> set[str]:
    seen: set[str] = set()
    stack = list(parents.get(node, set()))
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(parents.get(current, set()))
    return seen


def publication_nodes(deploy: Mapping[Any, Any]) -> set[str]:
    """Jobs that upload or deploy the Pages artifact."""
    nodes: set[str] = set()
    for name, job in job_map(deploy).items():
        if any(is_publish_action(action) for action in step_actions(job)):
            nodes.add(f"deploy:{name}")
    return nodes


def publication_blocked(
    failing: Iterable[str], parents: Mapping[str, set[str]], publish: Iterable[str]
) -> tuple[bool, str]:
    """Return (blocked, explanation) for a set of failed/cancelled/skipped jobs."""
    failing_set = set(failing)
    for node in sorted(publish):
        if node in failing_set:
            return True, f"{node} itself failed/skipped"
        blockers = ancestors(node, parents) & failing_set
        if blockers:
            return True, f"{node} is unreachable because {sorted(blockers)} failed/skipped"
    return False, "every publication job would run"


def check_graph(deploy: Mapping[Any, Any], reusable: Mapping[Any, Any]) -> list[str]:
    errors: list[str] = []
    parents = build_publication_graph(deploy, reusable)
    publish = publication_nodes(deploy)
    if not publish:
        return [f"{DEPLOY_FILE}: no publication job found"]

    blocked, _ = publication_blocked(set(), parents, publish)
    if blocked:
        errors.append(f"{DEPLOY_FILE}: publication is blocked even when every job succeeds")

    for job in REQUIRED_JOBS:
        blocked, _ = publication_blocked({f"called:{job}"}, parents, publish)
        if not blocked:
            errors.append(
                f"{DEPLOY_FILE}: a failing required job '{job}' does not block publication"
            )
        if f"called:{job}" not in ancestors("deploy:build", parents):
            errors.append(f"{DEPLOY_FILE}: required job '{job}' is not an ancestor of the build")

    if "deploy:policy" not in ancestors("deploy:build", parents):
        errors.append(f"{DEPLOY_FILE}: the publication policy is not an ancestor of the build")
    return errors


def validate() -> list[str]:
    """Return every static violation; empty means the documented graph holds."""
    try:
        ci_doc = load_workflow(CI_FILE)
        deploy_doc = load_workflow(DEPLOY_FILE)
        evidence_doc = load_workflow(EVIDENCE_FILE)
    except WorkflowError as error:
        return [str(error)]

    errors = check_ci_workflow(ci_doc)
    errors += check_deploy_workflow(deploy_doc)
    errors += check_evidence_workflow(evidence_doc)
    if not errors:
        errors += check_graph(deploy_doc, ci_doc)
    return errors


def policy_command() -> str:
    """The shell the deploy policy job runs, so tests can execute it locally."""
    deploy = load_workflow(DEPLOY_FILE)
    runs = step_runs(job_map(deploy)["policy"])
    if not runs:
        raise WorkflowError(f"{DEPLOY_FILE}: 'policy' has no run step")
    return runs[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fail-job",
        action="append",
        default=[],
        metavar="JOB",
        help=(
            "simulate a failed required job (e.g. test or security) and report whether "
            "publication is blocked"
        ),
    )
    args = parser.parse_args(argv)

    errors = validate()
    if errors:
        for error in errors:
            print(f"FAIL {error}")
        print(f"FAIL publication gates: {len(errors)} problem(s)")
        return 1

    deploy_doc = load_workflow(DEPLOY_FILE)
    ci_doc = load_workflow(CI_FILE)
    parents = build_publication_graph(deploy_doc, ci_doc)
    publish = publication_nodes(deploy_doc)

    print("PASS required inventory: " + ", ".join(REQUIRED_JOBS))
    print("PASS graph: policy -> validate (calls ci.yml) -> build -> deploy")
    if args.fail_job:
        for job in args.fail_job:
            node = job if ":" in job else f"called:{job}"
            blocked, explanation = publication_blocked({node}, parents, publish)
            if not blocked:
                print(f"FAIL simulated failure '{job}' would still reach publication")
                return 1
            print(f"PASS simulated failure '{job}' is blocked: {explanation}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
