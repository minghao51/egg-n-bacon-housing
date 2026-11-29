#!/usr/bin/env python
"""Gate `pyright` as a regression check without demanding a debt cleanup first.

The repository already type-checks with `mypy`, which is the gate. `pyright` asks
different questions — its Pydantic and pandas inference catch a different class of
error — so it earns a place in CI, but it arrives with 239 pre-existing errors in
26 of 133 analysed files (mostly pandas stub friction: `list[str]` where a
`SequenceNotStr` is wanted). Fixing those is a project of its own; letting the
checker run un-gated is decoration.

So this is a **ratchet**, the same shape as the frontend's layout budget: every
analysed file is recorded with its error count, and the check fails when

- a file grows an error,
- a file that had none grows its first one (it is in the baseline at 0),
- a file appears that the baseline does not know about,
- or a file *improves* without the baseline recording it.

That last rule is the odd one out and it is deliberate: a recorded number that no
longer matches the tree is a stale claim, not a merged improvement. Running
`--write` locks the gain in. It costs one command and keeps the counts honest.

Scope is whatever `pyrightconfig.json` includes, so a file the config `ignore`s
cannot hide a regression here.

    uv run python scripts/tools/pyright_ratchet.py            # gate (default)
    uv run python scripts/tools/pyright_ratchet.py --write     # re-record
    uv run python scripts/tools/pyright_ratchet.py --report     # human summary

An upstream `pyright` upgrade changes diagnostics, so it will normally need a
`--write` in the same commit. Read the diff: counts that move *up* on an upgrade
are new debt, not a recording artefact.
"""

from __future__ import annotations

import argparse
import json
import subprocess  # noqa: S404 - fixed argv, no shell
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = REPO_ROOT / "pyright-baseline.json"
CONFIG_PATH = REPO_ROOT / "pyrightconfig.json"

# A diagnostic list long enough to be actionable, short enough to read in CI.
MAX_EXAMPLES_PER_FILE = 3


def _relative(path: str) -> str:
    """Repo-relative POSIX path, so the baseline is portable across machines."""
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def run_pyright() -> dict[str, Any]:
    """Run pyright and return its JSON payload.

    A non-zero exit is expected whenever errors exist, so it is not treated as a
    runner failure. Unparseable output is, because the alternative is reporting
    "no findings" for a checker that never ran.
    """
    completed = subprocess.run(  # noqa: S603 - fixed argv
        ["uv", "run", "pyright", "--outputjson"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        payload: dict[str, Any] = json.loads(completed.stdout)
    except json.JSONDecodeError:
        print("pyright did not emit JSON; treating as a hard failure.", file=sys.stderr)
        print(completed.stdout[-2000:], file=sys.stderr)
        print(completed.stderr[-2000:], file=sys.stderr)
        raise SystemExit(2) from None
    return payload


def collect_errors(payload: dict[str, Any]) -> tuple[dict[str, int], dict[str, list[str]]]:
    """Error count per file, plus the first few messages of each for reporting."""
    counts: dict[str, int] = {}
    examples: dict[str, list[str]] = {}
    for diagnostic in payload.get("generalDiagnostics", []):
        if diagnostic.get("severity") != "error":
            continue
        path = _relative(diagnostic["file"])
        counts[path] = counts.get(path, 0) + 1
        if len(examples.setdefault(path, [])) < MAX_EXAMPLES_PER_FILE:
            line = diagnostic.get("range", {}).get("start", {}).get("line", 0) + 1
            message = str(diagnostic.get("message", "")).splitlines()[0]
            examples[path].append(f"{line}: {message}")
    return counts, examples


def load_baseline() -> dict[str, Any]:
    if not BASELINE_PATH.exists():
        print(
            f"No baseline at {BASELINE_PATH.name}. Record one with --write.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    try:
        baseline: dict[str, Any] = json.loads(BASELINE_PATH.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        print(
            f"Unreadable baseline at {BASELINE_PATH.name} ({exc}). Re-record with --write.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    return baseline


def analysed_count(payload: dict[str, Any]) -> int:
    """How many files pyright analysed.

    `--outputjson` lists only diagnostics, not the analysed set, so a clean file
    cannot be recorded at zero from the payload alone. New files are therefore
    caught the same way as any other error: the moment one has an error, its path
    is unknown to the baseline.
    """
    summary = payload.get("summary", {})
    return int(summary.get("filesAnalyzed", 0))


def write_baseline(counts: dict[str, int], payload: dict[str, Any]) -> None:
    body = {
        "note": (
            "Per-file pyright error counts. The gate fails when a count rises, when a file "
            "grows its first error, when an unknown file appears, or when a count falls "
            "without this file being re-recorded. Regenerate with "
            "`uv run python scripts/tools/pyright_ratchet.py --write`."
        ),
        "pyrightVersion": payload.get("version", "unknown"),
        "filesAnalysed": analysed_count(payload),
        "filesWithErrors": len(counts),
        "totalErrors": sum(counts.values()),
        "files": dict(sorted(counts.items())),
    }
    BASELINE_PATH.write_text(json.dumps(body, indent=2, sort_keys=False) + "\n")
    print(
        f"Recorded {body['filesAnalysed']} files analysed / {body['totalErrors']} errors "
        f"in {body['filesWithErrors']} (pyright {body['pyrightVersion']}) -> {BASELINE_PATH.name}"
    )


def check(counts: dict[str, int], payload: dict[str, Any]) -> int:
    baseline = load_baseline()
    recorded: dict[str, int] = baseline.get("files", {})
    problems: list[str] = []
    notes: list[str] = []

    for path, count in sorted(counts.items()):
        if path not in recorded:
            problems.append(f"{path}: {count} error(s) in a file the baseline does not list")
        elif count > recorded[path]:
            previous = recorded[path]
            word = "first error" if previous == 0 else f"{previous} -> {count}"
            problems.append(f"{path}: new error(s) ({word})")
        elif count < recorded[path]:
            problems.append(
                f"{path}: {recorded[path]} -> {count} (improved, but the baseline is now stale)"
            )

    analysed = analysed_count(payload)
    if analysed != baseline.get("filesAnalysed"):
        # Informational: a file added with no errors is a legitimate change and
        # must not force a re-record. A file added *with* errors is caught above.
        notes.append(
            f"pyright analysed {analysed} files, baseline recorded "
            f"{baseline.get('filesAnalysed')} — re-record to keep the count current"
        )

    version = payload.get("version", "unknown")
    if baseline.get("pyrightVersion") not in (None, version):
        notes.append(
            f"baseline was recorded with pyright {baseline.get('pyrightVersion')}, "
            f"this run used {version}"
        )

    total = sum(counts.values())
    for note in notes:
        print(f"note: {note}", file=sys.stderr)

    if not problems:
        print(
            f"pyright ratchet: {total} recorded error(s) across {len(recorded)} file(s), no growth."
        )
        return 0

    print(f"pyright ratchet FAILED — {len(problems)} file(s) regressed:", file=sys.stderr)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
        path = problem.split(":", 1)[0]
        for example in _EXAMPLES.get(path, []):
            print(f"      {example}", file=sys.stderr)
    print(
        "\nFix the new error(s). If they are the intended consequence of a change, "
        "re-record deliberately with --write and say why in the commit.",
        file=sys.stderr,
    )
    return 1


_EXAMPLES: dict[str, list[str]] = {}


def report(counts: dict[str, int], payload: dict[str, Any]) -> int:
    baseline = load_baseline()
    recorded: dict[str, int] = baseline.get("files", {})
    dirty = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    print(
        f"{analysed_count(payload)} file(s) analysed, {len(dirty)} with errors, "
        f"{sum(counts.values())} error(s)"
    )
    for path, count in dirty:
        print(
            f"{count:5d}  {path}"
            + ("" if recorded.get(path) == count else "   <- differs from baseline")
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="re-record the baseline")
    group.add_argument("--report", action="store_true", help="print a per-file summary")
    args = parser.parse_args(argv)

    if not CONFIG_PATH.exists():
        print(f"No {CONFIG_PATH.name}; pyright has nothing to gate.", file=sys.stderr)
        return 2

    payload = run_pyright()
    counts, examples = collect_errors(payload)
    _EXAMPLES.update(examples)  # noqa: SLF001 - module-local report cache

    if args.write:
        write_baseline(counts, payload)
        return 0
    if args.report:
        return report(counts, payload)
    return check(counts, payload)


if __name__ == "__main__":
    raise SystemExit(main())
