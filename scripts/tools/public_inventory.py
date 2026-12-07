#!/usr/bin/env python3
"""Inventory and scan the public publication surface (R08 / F10).

`app/public` is copied verbatim into `app/dist` and then uploaded as the Pages
artifact, but the existing manifests are *not* a complete inventory of it:
`app/public/data/manifest.json` names 19 assets, `dashboard-release.json` names
the 7 dashboard payloads, and everything else in the public tree (55 research
figures, 8 observed-generation packs, additional release manifest, one analytics
extract, the site-root markers) is published without any declared owner. On top
of that the public data tree is excluded from pre-commit secret scanning and no
build/deploy step inventories it, so an arbitrary extra file can reach the
artifact (see the reproduction in the R08 report).

This tool closes that gap in *one* reportable step:

* inventory the source public tree against an explicit, reviewed allowlist
  (`scripts/tools/public_inventory_allowlist.json`) — exact file lists or
  narrowly constrained generated groups, each with owner, purpose, content kind
  and size/count ceilings, so a change to the inventory shows up as a reviewable
  diff instead of being absorbed by a permissive `data/**` rule;
* inventory the built artifact and prove it is exactly the source tree plus the
  declared generated groups (every public file present and byte-identical, no
  unlisted artifact file);
* scan the supported decoded JSON/JSONL/GeoJSON/text payloads in both trees for
  credential-shaped strings and prohibited person-level field names, with
  bounded decompression, bounded parse work and redacted findings;
* report manifest coverage so the residual gap stays visible.

It never prints matched content: findings carry the rule, path, line or JSON
path, occurrence count and a length/hash fingerprint only.

**Approved publication gate (2026-12-04).** The parent/owner approved the exact
inventory and the two catalog metadata exceptions recorded in
`scripts/tools/public_inventory_allowlist.json`, and approved wiring this tool
into the publication path. Consequently:

* the inventory file must carry an `approval` block (`status`,
  `approvedOn`, authority). An absent or non-approved block is a configuration
  error (exit 2): the gate refuses to run on an unapproved inventory;
* each entry in `exceptions` must carry `approvedOn` and, by programme decision,
  an `expires` date. An approved and unexpired exception **suppresses only the
  exact findings its file/prefix/rule scope covers** (reported as `EXEMPT`, never
  silently dropped); every other policy/scanner finding still fails;
* an exception past its `expires` date is **fail-closed**: it stops suppressing,
  its findings become violations again, and an `expired-exception` incompleteness
  is reported so the run cannot go green without re-approval — in enforcing and
  in `--report-only` mode alike.

`--report-only` remains available for staging a *future* inventory change: it
prints `WOULD-FAIL`/`NOT ENFORCED` and never a clean pass for policy findings,
while unscannable data and expired approvals still exit non-zero.

Usage::

    uv run python scripts/tools/public_inventory.py                     # audit the real trees
    uv run python scripts/tools/public_inventory.py --report-only       # stage a rollout
    uv run python scripts/tools/public_inventory.py --json-report /tmp/r08-inventory.json

Exit codes: 0 = inventory complete and clean, 1 = finding(s) or unscannable /
skipped data, 2 = the allowlist or the invocation itself is unusable.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import sys
import zlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ALLOWLIST = REPO_ROOT / "scripts" / "tools" / "public_inventory_allowlist.json"
DEFAULT_PUBLIC_DIR = REPO_ROOT / "app" / "public"
DEFAULT_DIST_DIR = REPO_ROOT / "app" / "dist"

# Resource limits: a scan that cannot finish inside these bounds is reported as
# incomplete and never as a pass. Overridable for tests and for a deliberately
# larger tree.
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_DECODED_BYTES = 256 * 1024 * 1024
MAX_JSON_LINES = 500_000
MAX_JSON_NODES = 4_000_000
MAX_JSON_DEPTH = 80
MAX_GZIP_MEMBERS = 8
MAX_MATCHES_PER_RULE = 200

SEVERITY_VIOLATION = "violation"
SEVERITY_INCOMPLETE = "incomplete"
SEVERITY_WARNING = "warning"
# Covered by an approved, unexpired exception: disclosed, counted and not a
# violation. Suppression is only ever reachable through that approval.
SEVERITY_SUPPRESSED = "suppressed"

# Content kinds a group may declare. `binary` is an explicitly opaque asset: it
# is inventoried and hashed, deliberately not decoded, and counted in the report
# so "not scanned" is never mistaken for "scanned clean".
KIND_BINARY = "binary"

EXTENSION_KINDS = {
    ".json": "json",
    ".jsonl": "jsonl",
    ".geojson": "geojson",
    ".md": "text",
    ".txt": "text",
    ".csv": "text",
    ".tsv": "text",
    ".svg": "text",
    ".html": "text",
    ".htm": "text",
    ".js": "text",
    ".mjs": "text",
    ".cjs": "text",
    ".css": "text",
    ".xml": "text",
    ".webmanifest": "text",
}

BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".avif",
    ".ico",
    ".bmp",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".pdf",
    ".zip",
    ".gz",  # a bare .gz with no inner extension is opaque
    ".parquet",
    ".wasm",
    ".mp4",
    ".webm",
    ".xlsx",
    ".docx",
}

# Credential-shaped strings. Each rule is high-confidence on purpose: the scan
# is meant to catch an accidentally published key, not to build an entropy
# heuristic that would flag the sha256 digests this repository publishes on
# purpose. `secret_assignment` additionally requires an assignment-like value.
CREDENTIAL_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws-access-key-id", re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA)[0-9A-Z]{16}\b")),
    (
        "private-key-block",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("openai-key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("bearer-token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    (
        "secret-assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|apikey|secret[_-]?key|client[_-]?secret|access[_-]?token"
            r"|auth[_-]?token|password|passwd|private[_-]?key)\b\s*[:=]\s*[\"']?"
            r"[A-Za-z0-9_\-/+.]{16,}"
        ),
    ),
    ("url-credentials", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]{3,}@")),
)

# Person-level field names that must not be published at record level. The
# personal-identifier and contact keys are always prohibited; the location keys
# are prohibited because a published row would carry a dwelling identifier
# rather than an area aggregate. Deliberately excluded: `name` (aggregate labels
# such as "ANG MO KIO - Condominium"), `id` (generation/period ids), `unit`
# (measurement units), `postal_district` (a 1–28 area bucket).
PROHIBITED_FIELD_KEYS = frozenset(
    {
        "nric",
        "nric_no",
        "nric_fin",
        "fin",
        "fin_no",
        "passport",
        "passport_no",
        "email",
        "email_address",
        "phone",
        "phone_no",
        "phone_number",
        "telephone",
        "telephone_no",
        "telephone_no_2",
        "mobile",
        "mobile_no",
        "contact_no",
        "contact_number",
        "owner_name",
        "seller_name",
        "buyer_name",
        "applicant_name",
        "tenant_name",
        "first_name",
        "last_name",
        "full_name",
        "date_of_birth",
        "dob",
        "address",
        "street",
        "street_name",
        "block",
        "block_no",
        "door_no",
        "unit_no",
        "postal_code",
    }
)


class InventoryError(ValueError):
    """The allowlist or the invocation is unusable (exit code 2)."""


def normalise_key(key: str) -> str:
    """Fold a field name to its comparable form (`Street Name` -> `street_name`)."""
    return re.sub(r"[^a-z0-9]+", "_", key.strip().lower()).strip("_")


def classify(rel: str) -> tuple[str, bool]:
    """Return `(content kind, is_gzip)` for a tree-relative path."""
    name = rel.rsplit("/", 1)[-1].lower()
    compressed = name.endswith(".gz")
    if compressed:
        name = name[: -len(".gz")]
    dot = name.rfind(".")
    # A leading dot is a dotfile name (`.nojekyll`), not an extension.
    extension = name[dot:] if dot > 0 else ""
    if extension in EXTENSION_KINDS:
        return EXTENSION_KINDS[extension], compressed
    if extension in BINARY_EXTENSIONS:
        return KIND_BINARY, compressed
    # An extensionless marker file (`.nojekyll`) or an unknown extension: treat
    # it as text only when it is one of the known site markers, otherwise opaque.
    if not extension:
        return "text", compressed
    return KIND_BINARY, compressed


@dataclass(frozen=True)
class Group:
    """One reviewed inventory group: exact file list or constrained pattern."""

    id: str
    owner: str
    purpose: str
    content: str
    scope: tuple[str, ...]
    exact: frozenset[str] | None = None
    pattern: re.Pattern[str] | None = None
    max_files: int | None = None
    max_bytes: int | None = None
    required: bool = True

    def matches(self, rel: str) -> bool:
        if self.exact is not None:
            return rel in self.exact
        if self.pattern is None:  # unreachable: _build_group requires one of the two
            raise InventoryError(f"group {self.id} has neither an exact list nor a pattern")
        return self.pattern.fullmatch(rel) is not None


@dataclass(frozen=True)
class Approval:
    """The recorded approval of an inventory or exception (no invented identity)."""

    status: str
    approved_on: date
    authority: str
    scope: str = ""
    expires: date | None = None

    def expired(self, today: date) -> bool:
        return self.expires is not None and self.expires < today


def _within_path_prefix(path: str, prefix: str) -> bool:
    """True when `path` is `prefix` itself or lives inside that JSON subtree.

    JSON paths are built as `.<key>` / `[index]` segments, so a prefix match must
    land on a segment boundary. Without the boundary, an approved
    `.parquet.columns` prefix would also exempt `.parquet.columns_backup.address`,
    which is outside the approved metadata subtree.
    """
    if path == prefix:
        return True
    if not path.startswith(prefix):
        return False
    return path[len(prefix)] in ".["


@dataclass(frozen=True)
class ApprovedException:
    """An approved exception: one rule, one file scope, an owner and an expiry.

    It suppresses *only* the findings inside its recorded scope, and only until
    `expires`. Past that date it fails closed: findings become violations again
    and an `expired-exception` incompleteness is reported.
    """

    id: str
    rule: str
    file: str
    path_prefixes: tuple[str, ...]
    rationale: str
    owner: str
    approved_on: date
    expires: date | None

    def expired(self, today: date) -> bool:
        return self.expires is not None and self.expires < today

    def covers(self, finding: Finding) -> bool:
        if finding.rule != self.rule:
            return False
        # Findings name their tree (`public:...`/`dist:...`); the exception scope is
        # a tree-relative glob, applied identically to the source and its copy.
        rel = finding.file.split(":", 1)[1] if ":" in finding.file else finding.file
        if not fnmatch.fnmatchcase(rel, self.file):
            return False
        if not self.path_prefixes:
            return True
        return any(_within_path_prefix(finding.path, prefix) for prefix in self.path_prefixes)


@dataclass
class Finding:
    """One reportable problem. Never carries matched content."""

    kind: str
    severity: str
    file: str
    detail: str
    rule: str = ""
    path: str = ""
    line: int = 0
    count: int = 1
    exception: str = ""

    def sort_key(self) -> tuple[str, str, str, str]:
        return (self.severity, self.kind, self.file, self.path or self.detail)


@dataclass
class Allowlist:
    schema_version: int
    groups: tuple[Group, ...]
    exceptions: tuple[ApprovedException, ...]
    approval: Approval

    @classmethod
    def load(cls, path: Path) -> Allowlist:
        if not path.is_file():
            raise InventoryError(f"allowlist not found: {path}")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise InventoryError(f"allowlist {path} is not valid JSON: {exc}") from exc
        if not isinstance(raw, dict):
            raise InventoryError(f"allowlist {path} must be a JSON object")

        schema_version = raw.get("schemaVersion")
        if schema_version != 1:
            raise InventoryError(f"allowlist schemaVersion must be 1, got {schema_version!r}")

        approval = _build_approval(raw, "inventory")
        if approval.status != "approved":
            raise InventoryError(
                "inventory is not approved: 'approval.status' must be \"approved\" "
                f"(got {approval.status!r}); an unapproved inventory may not gate publication"
            )

        raw_groups = raw.get("groups")
        if not isinstance(raw_groups, list) or not raw_groups:
            raise InventoryError("allowlist 'groups' must be a non-empty list")

        groups: list[Group] = []
        seen_ids: set[str] = set()
        claimed: dict[str, str] = {}
        for entry in raw_groups:
            if not isinstance(entry, dict):
                raise InventoryError("every allowlist group must be an object")
            group = _build_group(entry)
            if group.id in seen_ids:
                raise InventoryError(f"duplicate allowlist group id: {group.id}")
            seen_ids.add(group.id)
            if group.exact is not None:
                for rel in sorted(group.exact):
                    if rel in claimed:
                        raise InventoryError(
                            f"path {rel} is listed by both {claimed[rel]} and {group.id}"
                        )
                    claimed[rel] = group.id
            groups.append(group)

        raw_exceptions = raw.get("exceptions", [])
        if not isinstance(raw_exceptions, list):
            raise InventoryError("allowlist 'exceptions' must be a list")
        exceptions: list[ApprovedException] = []
        for entry in raw_exceptions:
            exceptions.append(_build_exception(entry))

        return cls(
            schema_version=schema_version,
            groups=tuple(groups),
            exceptions=tuple(exceptions),
            approval=approval,
        )


REQUIRED_GROUP_KEYS = ("id", "owner", "purpose", "content", "scope")


def _build_group(entry: dict[str, Any]) -> Group:
    missing = [key for key in REQUIRED_GROUP_KEYS if not entry.get(key)]
    if missing:
        raise InventoryError(f"allowlist group missing {', '.join(missing)}: {entry.get('id')!r}")

    scope_raw = entry["scope"]
    if not isinstance(scope_raw, list) or not scope_raw:
        raise InventoryError(f"group {entry['id']}: 'scope' must be a non-empty list")
    scope = tuple(str(item) for item in scope_raw)
    unknown_scope = sorted(set(scope) - {"public", "dist"})
    if unknown_scope:
        raise InventoryError(f"group {entry['id']}: unknown scope {unknown_scope}")

    content = str(entry["content"])
    if content not in {*EXTENSION_KINDS.values(), KIND_BINARY}:
        raise InventoryError(f"group {entry['id']}: unknown content kind {content!r}")

    exact_raw = entry.get("exact")
    pattern_raw = entry.get("pattern")
    if (exact_raw is None) == (pattern_raw is None):
        raise InventoryError(
            f"group {entry['id']}: declare exactly one of 'exact' or 'pattern' "
            "(a permissive catch-all is deliberately not supported)"
        )
    exact: frozenset[str] | None = None
    pattern: re.Pattern[str] | None = None
    if exact_raw is not None:
        if not isinstance(exact_raw, list) or not exact_raw:
            raise InventoryError(f"group {entry['id']}: 'exact' must be a non-empty list")
        if any(not isinstance(item, str) for item in exact_raw):
            raise InventoryError(f"group {entry['id']}: 'exact' entries must be strings")
        exact = frozenset(exact_raw)
    else:
        if not isinstance(pattern_raw, str) or not pattern_raw:
            raise InventoryError(f"group {entry['id']}: 'pattern' must be a non-empty string")
        if ".*" in pattern_raw.replace("\\", "") and "**" not in pattern_raw:
            # Discourage an unbounded catch-all such as `data/.*` in a reviewed
            # inventory; use `exact` or a suffix-constrained pattern instead.
            raise InventoryError(
                f"group {entry['id']}: pattern {pattern_raw!r} looks like an unbounded catch-all"
            )
        try:
            compiled = re.compile(pattern_raw)
        except re.error as exc:
            raise InventoryError(f"group {entry['id']}: invalid pattern: {exc}") from exc
        if compiled.fullmatch("") is not None:
            raise InventoryError(f"group {entry['id']}: pattern must not match the empty path")
        pattern = compiled

    return Group(
        id=str(entry["id"]),
        owner=str(entry["owner"]),
        purpose=str(entry["purpose"]),
        content=content,
        scope=scope,
        exact=exact,
        pattern=pattern,
        max_files=entry.get("maxFiles"),
        max_bytes=entry.get("maxBytes"),
        required=bool(entry.get("required", True)),
    )


def _parse_date(value: Any, where: str, key: str) -> date:
    if not isinstance(value, str):
        raise InventoryError(f"{where}: '{key}' must be an ISO date string (YYYY-MM-DD)")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise InventoryError(f"{where}: '{key}' is not a valid ISO date: {value!r}") from exc


def _build_approval(raw: dict[str, Any], where: str) -> Approval:
    """Read the recorded approval block; absence is a configuration error."""
    block = raw.get("approval")
    if not isinstance(block, dict):
        raise InventoryError(
            f"{where}: missing 'approval' block; publication gating requires a recorded approval"
        )
    status = block.get("status")
    if not isinstance(status, str) or not status:
        raise InventoryError(f"{where}: 'approval.status' is required")
    if not block.get("authority"):
        raise InventoryError(f"{where}: 'approval.authority' is required (who approved)")
    approved_on = _parse_date(block.get("approvedOn"), f"{where} approval", "approvedOn")
    expires = (
        _parse_date(block["expires"], f"{where} approval", "expires")
        if block.get("expires") is not None
        else None
    )
    if expires is not None and expires < approved_on:
        raise InventoryError(f"{where}: 'approval.expires' precedes 'approvedOn'")
    return Approval(
        status=status,
        approved_on=approved_on,
        authority=str(block["authority"]),
        scope=str(block.get("scope", "")),
        expires=expires,
    )


def _build_exception(entry: Any) -> ApprovedException:
    if not isinstance(entry, dict):
        raise InventoryError("every allowlist exception must be an object")
    missing = [
        key
        for key in ("id", "rule", "file", "rationale", "owner", "approvedOn", "expires")
        if not entry.get(key)
    ]
    if missing:
        raise InventoryError(
            f"allowlist exception missing {', '.join(missing)}: {entry.get('id')!r} "
            "(an approved exception records who approved it and when it expires)"
        )
    prefixes = entry.get("pathPrefixes", [])
    if not isinstance(prefixes, list) or any(not isinstance(item, str) for item in prefixes):
        raise InventoryError(f"exception {entry['id']}: 'pathPrefixes' must be a list of strings")
    approved_on = _parse_date(entry["approvedOn"], f"exception {entry['id']}", "approvedOn")
    expires = _parse_date(entry["expires"], f"exception {entry['id']}", "expires")
    if expires < approved_on:
        raise InventoryError(f"exception {entry['id']}: 'expires' precedes 'approvedOn'")
    return ApprovedException(
        id=str(entry["id"]),
        rule=str(entry["rule"]),
        file=str(entry["file"]),
        path_prefixes=tuple(prefixes),
        rationale=str(entry["rationale"]),
        owner=str(entry["owner"]),
        approved_on=approved_on,
        expires=expires,
    )


@dataclass
class Inventory:
    """Measured inventory of one tree."""

    tree: str
    root: Path
    files: dict[str, int] = field(default_factory=dict)
    hashes: dict[str, str] = field(default_factory=dict)
    kinds: dict[str, str] = field(default_factory=dict)
    groups: dict[str, str] = field(default_factory=dict)
    compressed: dict[str, bool] = field(default_factory=dict)

    @property
    def total_bytes(self) -> int:
        return sum(self.files.values())


def walk_tree(root: Path, tree: str, findings: list[Finding]) -> Inventory:
    inventory = Inventory(tree=tree, root=root)
    if not root.exists():
        findings.append(
            Finding(
                kind="tree-missing",
                severity=SEVERITY_INCOMPLETE,
                file=f"{tree}:{root}",
                detail=(
                    f"{tree} tree not found at {root} — the inventory was not measured. "
                    "A missing tree is never a pass (build the artifact first)."
                ),
            )
        )
        return inventory
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for dirname in sorted(dirnames):
            # os.walk with followlinks=False does not descend into a symlinked
            # directory, so its contents would be published with neither an
            # inventory entry nor a scan. Report it and prune it explicitly.
            candidate = Path(dirpath) / dirname
            if candidate.is_symlink():
                rel_dir = candidate.relative_to(root).as_posix()
                findings.append(
                    Finding(
                        kind="symlinked-directory",
                        severity=SEVERITY_INCOMPLETE,
                        file=f"{tree}:{rel_dir}/",
                        detail=(
                            "symlinked directory is not followed, so its contents are neither "
                            "inventoried nor scanned while the artifact still publishes them; "
                            "replace it with real files or remove it"
                        ),
                    )
                )
        dirnames[:] = [name for name in dirnames if not (Path(dirpath) / name).is_symlink()]
        for filename in sorted(filenames):
            absolute = Path(dirpath) / filename
            rel = absolute.relative_to(root).as_posix()
            if absolute.is_symlink():
                findings.append(
                    Finding(
                        kind="symlinked-file",
                        severity=SEVERITY_VIOLATION,
                        file=f"{tree}:{rel}",
                        detail="symlinks are not part of the reviewed inventory",
                    )
                )
                continue
            kind, compressed = classify(rel)
            inventory.files[rel] = absolute.stat().st_size
            inventory.kinds[rel] = kind
            inventory.compressed[rel] = compressed
            inventory.hashes[rel] = _sha256_file(absolute)
    return inventory


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def assign_groups(
    inventory: Inventory, allowlist: Allowlist, findings: list[Finding]
) -> dict[str, list[str]]:
    """Match every inventoried file to exactly one group in its scope."""
    members: dict[str, list[str]] = {group.id: [] for group in allowlist.groups}
    for rel in sorted(inventory.files):
        matches = [
            group
            for group in allowlist.groups
            if inventory.tree in group.scope and group.matches(rel)
        ]
        if not matches:
            findings.append(
                Finding(
                    kind="unlisted-file",
                    severity=SEVERITY_VIOLATION,
                    file=f"{inventory.tree}:{rel}",
                    detail=(
                        "not in the reviewed publication inventory; add an owned entry to "
                        "scripts/tools/public_inventory_allowlist.json or remove the file"
                    ),
                )
            )
            continue
        if len(matches) > 1:
            findings.append(
                Finding(
                    kind="ambiguous-group",
                    severity=SEVERITY_VIOLATION,
                    file=f"{inventory.tree}:{rel}",
                    detail="matched by multiple inventory groups: "
                    + ", ".join(group.id for group in matches),
                )
            )
            continue
        group = matches[0]
        inventory.groups[rel] = group.id
        members[group.id].append(rel)
        detected = inventory.kinds[rel]
        if detected != group.content:
            findings.append(
                Finding(
                    kind="content-kind-mismatch",
                    severity=SEVERITY_VIOLATION,
                    file=f"{inventory.tree}:{rel}",
                    detail=(
                        f"group {group.id} declares content {group.content!r} but the file "
                        f"decodes as {detected!r}; declare the real kind so scanning is not skipped"
                    ),
                )
            )
    return members


def check_group_limits(
    inventory: Inventory,
    allowlist: Allowlist,
    members: dict[str, list[str]],
    findings: list[Finding],
) -> None:
    for group in allowlist.groups:
        if inventory.tree not in group.scope:
            continue
        claimed = members[group.id]
        if group.required and not claimed:
            findings.append(
                Finding(
                    kind="empty-group",
                    severity=SEVERITY_INCOMPLETE,
                    file=f"{inventory.tree}:{group.id}",
                    detail=(
                        "required group matched no file; the inventory or the tree drifted "
                        "(an empty group must not read as verified)"
                    ),
                )
            )
        if group.max_files is not None and len(claimed) > group.max_files:
            findings.append(
                Finding(
                    kind="group-file-limit",
                    severity=SEVERITY_VIOLATION,
                    file=f"{inventory.tree}:{group.id}",
                    detail=(
                        f"group holds {len(claimed)} files, inventory allows {group.max_files}; "
                        "a new generated group needs an explicit inventory change"
                    ),
                )
            )
        if group.max_bytes is not None:
            size = sum(inventory.files[rel] for rel in claimed)
            if size > group.max_bytes:
                findings.append(
                    Finding(
                        kind="group-byte-limit",
                        severity=SEVERITY_VIOLATION,
                        file=f"{inventory.tree}:{group.id}",
                        detail=(
                            f"group holds {size} bytes, inventory allows {group.max_bytes}; "
                            "re-review the inventory before publishing this size"
                        ),
                    )
                )
        if group.exact is not None and group.required:
            missing = sorted(path for path in group.exact if path not in inventory.files)
            for rel in missing:
                findings.append(
                    Finding(
                        kind="missing-declared-file",
                        severity=SEVERITY_INCOMPLETE,
                        file=f"{inventory.tree}:{rel}",
                        detail=(
                            f"declared by inventory group {group.id} ({group.owner}) but absent; "
                            "either the asset was removed without an inventory change or the "
                            "tree is incomplete"
                        ),
                    )
                )


def check_artifact_parity(
    public: Inventory, dist: Inventory, findings: list[Finding]
) -> tuple[int, int]:
    """Prove the artifact is the public tree plus declared generated output."""
    verified = 0
    generated = 0
    for rel in sorted(public.files):
        if rel not in dist.files:
            findings.append(
                Finding(
                    kind="artifact-missing",
                    severity=SEVERITY_VIOLATION,
                    file=f"dist:{rel}",
                    detail="public source file is absent from the built artifact",
                )
            )
            continue
        if public.hashes[rel] != dist.hashes[rel]:
            findings.append(
                Finding(
                    kind="artifact-drift",
                    severity=SEVERITY_VIOLATION,
                    file=f"dist:{rel}",
                    detail="artifact bytes differ from the public source file",
                )
            )
            continue
        verified += 1
    for rel in sorted(dist.files):
        if rel in public.files:
            continue
        if not dist.groups.get(rel):
            findings.append(
                Finding(
                    kind="unlisted-artifact",
                    severity=SEVERITY_VIOLATION,
                    file=f"dist:{rel}",
                    detail=(
                        "artifact file is neither a public source file nor a declared generated "
                        "group; an unlisted artifact file would be published unowned"
                    ),
                )
            )
            continue
        generated += 1
    return verified, generated


def decode_payload(path: Path, *, max_file_bytes: int, max_decoded_bytes: int) -> tuple[bytes, str]:
    """Return `(payload, problem)`; `problem` is a machine-readable reason."""
    size = path.stat().st_size
    if size > max_file_bytes:
        return b"", "file-size-limit-exceeded"
    raw = path.read_bytes()
    if not path.name.lower().endswith(".gz"):
        if len(raw) > max_decoded_bytes:
            return b"", "decoded-size-limit-exceeded"
        return raw, ""
    return _bounded_gunzip(raw, max_decoded_bytes)


def _bounded_gunzip(raw: bytes, limit: int) -> tuple[bytes, str]:
    """Decompress gzip with a hard output cap; report malformed/truncated input."""
    out = bytearray()
    remaining = raw
    members = 0
    while True:
        members += 1
        if members > MAX_GZIP_MEMBERS:
            return b"", "gzip-member-limit-exceeded"
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            piece = decompressor.decompress(remaining, limit + 1)
            while decompressor.unconsumed_tail:
                out.extend(piece)
                if len(out) > limit:
                    return b"", "decoded-size-limit-exceeded"
                piece = decompressor.decompress(decompressor.unconsumed_tail, limit + 1 - len(out))
            out.extend(piece)
            out.extend(decompressor.flush())
        except zlib.error:
            return b"", "malformed-gzip"
        if len(out) > limit:
            return b"", "decoded-size-limit-exceeded"
        if not decompressor.eof:
            return b"", "truncated-gzip"
        if not decompressor.unused_data:
            return bytes(out), ""
        # Concatenated gzip members are legal; continue with the next member.
        remaining = decompressor.unused_data


@dataclass
class ScanStats:
    decoded: int = 0
    opaque: int = 0
    characters: int = 0
    by_kind: Counter[str] = field(default_factory=Counter)


def scan_tree(
    inventory: Inventory,
    *,
    max_file_bytes: int,
    max_decoded_bytes: int,
    findings: list[Finding],
) -> ScanStats:
    stats = ScanStats()
    for rel in sorted(inventory.files):
        kind = inventory.kinds[rel]
        path = inventory.root / rel
        if kind == KIND_BINARY:
            stats.opaque += 1
            continue
        payload, problem = decode_payload(
            path, max_file_bytes=max_file_bytes, max_decoded_bytes=max_decoded_bytes
        )
        if problem:
            findings.append(
                Finding(
                    kind=problem,
                    severity=SEVERITY_INCOMPLETE,
                    file=f"{inventory.tree}:{rel}",
                    detail=(
                        f"payload could not be decoded within the declared limits ({problem}); "
                        "an unscannable asset is not a scanned-clean asset"
                    ),
                )
            )
            continue
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError:
            findings.append(
                Finding(
                    kind="undecodable-text",
                    severity=SEVERITY_INCOMPLETE,
                    file=f"{inventory.tree}:{rel}",
                    detail=(
                        "declared as text but is not valid UTF-8; declare it as binary after "
                        "review or fix the asset"
                    ),
                )
            )
            continue
        stats.decoded += 1
        stats.characters += len(text)
        stats.by_kind[kind] += 1
        scan_credentials(inventory.tree, rel, text, findings)
        if kind in {"json", "jsonl", "geojson"}:
            scan_person_fields(inventory.tree, rel, kind, text, findings)
    return stats


def scan_credentials(tree: str, rel: str, text: str, findings: list[Finding]) -> None:
    """Scan decoded text; findings keep only a redacted fingerprint."""
    for rule, pattern in CREDENTIAL_RULES:
        count = 0
        for match in pattern.finditer(text):
            count += 1
            if count > MAX_MATCHES_PER_RULE:
                findings.append(
                    Finding(
                        kind="match-limit-reached",
                        severity=SEVERITY_INCOMPLETE,
                        file=f"{tree}:{rel}",
                        rule=rule,
                        detail=(
                            f"more than {MAX_MATCHES_PER_RULE} matches for {rule}; the remaining "
                            "occurrences were not examined"
                        ),
                    )
                )
                break
            matched = match.group(0)
            findings.append(
                Finding(
                    kind="credential-pattern",
                    severity=SEVERITY_VIOLATION,
                    file=f"{tree}:{rel}",
                    rule=rule,
                    line=text.count("\n", 0, match.start()) + 1,
                    detail=(
                        f"{rule} match redacted (len={len(matched)}, "
                        f"sha256={_sha256_bytes(matched.encode())[:12]})"
                    ),
                )
            )


def scan_person_fields(tree: str, rel: str, kind: str, text: str, findings: list[Finding]) -> None:
    """Parse JSON/JSONL within limits and flag prohibited record field names."""
    documents: list[Any] = []
    if kind == "jsonl":
        lines = text.splitlines()
        if len(lines) > MAX_JSON_LINES:
            findings.append(
                Finding(
                    kind="json-line-limit-exceeded",
                    severity=SEVERITY_INCOMPLETE,
                    file=f"{tree}:{rel}",
                    detail=f"{len(lines)} JSONL lines exceeds the {MAX_JSON_LINES} line limit",
                )
            )
            return
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                documents.append(json.loads(line))
            except json.JSONDecodeError as exc:
                findings.append(
                    Finding(
                        kind="malformed-json",
                        severity=SEVERITY_INCOMPLETE,
                        file=f"{tree}:{rel}",
                        line=number,
                        detail=f"JSONL line is not valid JSON ({exc.msg})",
                    )
                )
                return
    else:
        try:
            documents.append(json.loads(text))
        except json.JSONDecodeError as exc:
            findings.append(
                Finding(
                    kind="malformed-json",
                    severity=SEVERITY_INCOMPLETE,
                    file=f"{tree}:{rel}",
                    line=exc.lineno,
                    detail=f"payload is not valid JSON ({exc.msg})",
                )
            )
            return

    budget = [MAX_JSON_NODES]
    hits: dict[tuple[str, str, str], Finding] = {}
    for document in documents:
        _walk_fields(document, "", 0, budget, hits, rel)
        if budget[0] <= 0:
            findings.append(
                Finding(
                    kind="json-node-limit-exceeded",
                    severity=SEVERITY_INCOMPLETE,
                    file=f"{tree}:{rel}",
                    detail=f"JSON walk exceeded the {MAX_JSON_NODES} node budget",
                )
            )
            break
    for key, hit in hits.items():
        hit.file = f"{tree}:{rel}"
        hit.detail = (
            f"prohibited person-level field name {key[1]!r} appears {hit.count} time(s); "
            "field names are reported, values never are"
        )
        findings.append(hit)


def _walk_fields(
    node: Any,
    path: str,
    depth: int,
    budget: list[int],
    hits: dict[tuple[str, str, str], Finding],
    rel: str,
) -> None:
    if budget[0] <= 0 or depth > MAX_JSON_DEPTH:
        budget[0] = 0
        return
    budget[0] -= 1
    if isinstance(node, dict):
        for key, value in node.items():
            budget[0] -= 1
            child = f"{path}.{key}"
            normalised = normalise_key(str(key))
            if normalised in PROHIBITED_FIELD_KEYS:
                # Aggregate per path shape (`[0]` -> `[]`): an exception scoped to one
                # prefix (catalog column metadata) must not absorb the same field name
                # where it appears in a record position.
                hit_key = (rel, normalised, re.sub(r"\[\d+\]", "[]", child))
                existing = hits.get(hit_key)
                if existing is None:
                    hits[hit_key] = Finding(
                        kind="person-field-key",
                        severity=SEVERITY_VIOLATION,
                        file=f"tree:{rel}",
                        detail="",
                        rule="person-field-key",
                        path=child,
                    )
                else:
                    existing.count += 1
            _walk_fields(value, child, depth + 1, budget, hits, rel)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _walk_fields(value, f"{path}[{index}]", depth + 1, budget, hits, rel)


def apply_exceptions(
    findings: list[Finding], exceptions: tuple[ApprovedException, ...], today: date
) -> tuple[list[Finding], Counter[str], list[Finding]]:
    """Suppress findings inside an approved, unexpired exception; fail closed otherwise.

    Returns the reported findings, per-exception suppression counts and
    incompleteness findings (expired approvals, unused entries). Suppression is
    scoped by rule, file glob and JSON path prefix, so an exception can never
    cover a finding outside what was approved.
    """
    suppressed: list[Finding] = []
    used: Counter[str] = Counter()
    extra: list[Finding] = []
    expired_ids: set[str] = set()

    for exception in exceptions:
        if not exception.expired(today):
            continue
        expired_ids.add(exception.id)
        extra.append(
            Finding(
                kind="expired-exception",
                severity=SEVERITY_INCOMPLETE,
                file=exception.file,
                rule=exception.rule,
                detail=(
                    f"exception {exception.id} ({exception.owner}) expired "
                    f"{exception.expires.isoformat() if exception.expires else 'unknown'}; "
                    "it FAILS CLOSED: it no longer suppresses anything and its findings are "
                    "violations until re-approved"
                ),
            )
        )

    for finding in findings:
        matched = [
            exception
            for exception in exceptions
            if exception.id not in expired_ids and exception.covers(finding)
        ]
        if not matched:
            suppressed.append(finding)
            continue
        exception = matched[0]
        finding.exception = exception.id
        finding.severity = SEVERITY_SUPPRESSED
        expiry = exception.expires.isoformat() if exception.expires else "no expiry"
        finding.detail = (
            f"{finding.detail} [approved exception {exception.id}; owner {exception.owner}; "
            f"approved {exception.approved_on.isoformat()}; expires {expiry}]"
        )
        used[exception.id] += finding.count
        suppressed.append(finding)

    for exception in exceptions:
        if used[exception.id] or exception.id in expired_ids:
            continue
        extra.append(
            Finding(
                kind="unused-exception",
                severity=SEVERITY_WARNING,
                file=exception.file,
                rule=exception.rule,
                detail=(
                    f"exception {exception.id} ({exception.owner}) suppressed nothing; it must be "
                    "retired or the scope corrected so it cannot mask a future match"
                ),
            )
        )
    return suppressed, used, extra


def manifest_coverage(public_dir: Path) -> dict[str, Any]:
    """Measure how much of the public data tree the existing manifests name."""
    data_dir = public_dir / "data"
    assets: dict[str, list[str]] = {}
    for manifest_name, key in (
        ("manifest.json", "assets"),
        ("dashboard-release.json", "assets"),
        ("dashboard-release-v2.json", "assets"),
    ):
        path = data_dir / manifest_name
        declared_paths: list[str] = []
        if path.is_file():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                payload = None
            declared = payload.get(key) if isinstance(payload, dict) else None
            if isinstance(declared, list):
                for entry in declared:
                    if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                        declared_paths.append(entry["path"])
                    elif isinstance(entry, str):
                        declared_paths.append(entry)
        assets[manifest_name] = sorted(declared_paths)

    data_files = (
        sorted(
            path.relative_to(data_dir).as_posix() for path in data_dir.rglob("*") if path.is_file()
        )
        if data_dir.is_dir()
        else []
    )
    covered: set[str] = set()
    for declared_paths in assets.values():
        covered.update(declared_paths)
    uncovered = [rel for rel in data_files if rel not in covered]
    return {
        "dataFiles": len(data_files),
        "manifestAssets": {name: len(declared_paths) for name, declared_paths in assets.items()},
        "covered": len([rel for rel in data_files if rel in covered]),
        "uncovered": len(uncovered),
        "uncoveredByDirectory": dict(
            sorted(
                Counter(
                    rel.split("/")[0] if "/" in rel else "(top level)" for rel in uncovered
                ).items()
            )
        ),
        "uncoveredExamples": uncovered[:12],
    }


def build_report(
    *,
    allowlist: Allowlist,
    public: Inventory,
    dist: Inventory | None,
    public_members: dict[str, list[str]],
    dist_members: dict[str, list[str]],
    public_stats: ScanStats,
    dist_stats: ScanStats | None,
    findings: list[Finding],
    exceptions_used: Counter[str],
    manifest: dict[str, Any],
    limits: dict[str, int],
    today: date,
) -> dict[str, Any]:
    def group_summary(members: dict[str, list[str]], inventory: Inventory) -> list[dict[str, Any]]:
        summary = []
        for group in allowlist.groups:
            if inventory.tree not in group.scope:
                continue
            files = sorted(members.get(group.id, []))
            summary.append(
                {
                    "id": group.id,
                    "owner": group.owner,
                    "purpose": group.purpose,
                    "scope": list(group.scope),
                    "content": group.content,
                    "files": len(files),
                    "bytes": sum(inventory.files[rel] for rel in files),
                    "sample": files[:5],
                }
            )
        return summary

    return {
        "schemaVersion": 1,
        "tool": "scripts/tools/public_inventory.py",
        "allowlistSchemaVersion": allowlist.schema_version,
        "approval": {
            "status": allowlist.approval.status,
            "approvedOn": allowlist.approval.approved_on.isoformat(),
            "authority": allowlist.approval.authority,
            "scope": allowlist.approval.scope,
            "expires": (
                allowlist.approval.expires.isoformat()
                if allowlist.approval.expires is not None
                else None
            ),
            "evaluatedOn": today.isoformat(),
        },
        "limits": limits,
        "manifests": manifest,
        "trees": {
            "public": {
                "files": len(public.files),
                "bytes": public.total_bytes,
                "decoded": public_stats.decoded,
                "opaque": public_stats.opaque,
                "scannedCharacters": public_stats.characters,
                "groups": group_summary(public_members, public),
            },
            "dist": (
                {
                    "files": len(dist.files),
                    "bytes": dist.total_bytes,
                    "decoded": dist_stats.decoded if dist_stats else 0,
                    "opaque": dist_stats.opaque if dist_stats else 0,
                    "scannedCharacters": dist_stats.characters if dist_stats else 0,
                    "groups": group_summary(dist_members, dist),
                }
                if dist is not None
                else None
            ),
        },
        "exceptions": [
            {
                "id": exception.id,
                "rule": exception.rule,
                "file": exception.file,
                "pathPrefixes": list(exception.path_prefixes),
                "owner": exception.owner,
                "rationale": exception.rationale,
                "approvedOn": exception.approved_on.isoformat(),
                "expires": exception.expires.isoformat() if exception.expires else None,
                "expired": exception.expired(today),
                "suppressed": exceptions_used.get(exception.id, 0),
            }
            for exception in allowlist.exceptions
        ],
        "files": {
            "public": [
                {
                    "path": rel,
                    "group": public.groups.get(rel, ""),
                    "kind": public.kinds[rel],
                    "bytes": public.files[rel],
                    "sha256": public.hashes[rel],
                }
                for rel in sorted(public.files)
            ],
            "dist": (
                [
                    {
                        "path": rel,
                        "group": dist.groups.get(rel, ""),
                        "source": "public" if rel in public.files else "generated",
                        "kind": dist.kinds[rel],
                        "bytes": dist.files[rel],
                        "sha256": dist.hashes[rel],
                    }
                    for rel in sorted(dist.files)
                ]
                if dist is not None
                else []
            ),
        },
        "findings": [
            {
                "kind": finding.kind,
                "severity": finding.severity,
                "file": finding.file,
                "rule": finding.rule,
                "path": finding.path,
                "line": finding.line,
                "count": finding.count,
                "exception": finding.exception,
                "detail": finding.detail,
            }
            for finding in findings
        ],
    }


def run_audit(
    *,
    allowlist_path: Path,
    public_dir: Path,
    dist_dir: Path,
    max_file_bytes: int = MAX_FILE_BYTES,
    max_decoded_bytes: int = MAX_DECODED_BYTES,
    today: date | None = None,
) -> tuple[list[Finding], dict[str, Any], Allowlist]:
    """Measure and scan both trees; return findings plus the report payload."""
    today = today or date.today()
    allowlist = Allowlist.load(allowlist_path)
    findings: list[Finding] = []

    public = walk_tree(public_dir, "public", findings)
    tree_exists = public_dir.is_dir()
    public_members = assign_groups(public, allowlist, findings)
    check_group_limits(public, allowlist, public_members, findings)
    public_stats = scan_tree(
        public,
        max_file_bytes=max_file_bytes,
        max_decoded_bytes=max_decoded_bytes,
        findings=findings,
    )

    dist: Inventory | None = None
    dist_members: dict[str, list[str]] = {}
    dist_stats: ScanStats | None = None
    if tree_exists:
        dist = walk_tree(dist_dir, "dist", findings)
        if dist_dir.is_dir():
            dist_members = assign_groups(dist, allowlist, findings)
            check_group_limits(dist, allowlist, dist_members, findings)
            dist_stats = scan_tree(
                dist,
                max_file_bytes=max_file_bytes,
                max_decoded_bytes=max_decoded_bytes,
                findings=findings,
            )
            check_artifact_parity(public, dist, findings)

    if allowlist.approval.expired(today):
        findings.append(
            Finding(
                kind="expired-inventory-approval",
                severity=SEVERITY_INCOMPLETE,
                file="public_inventory_allowlist.json",
                detail=(
                    f"the inventory approval expired {allowlist.approval.expires}; the recorded "
                    "surface can no longer gate publication until it is re-approved"
                ),
            )
        )
    findings, exceptions_used, unused = apply_exceptions(findings, allowlist.exceptions, today)
    findings = findings + unused
    findings.sort(key=Finding.sort_key)

    report = build_report(
        allowlist=allowlist,
        public=public,
        dist=dist,
        public_members=public_members,
        dist_members=dist_members,
        public_stats=public_stats,
        dist_stats=dist_stats,
        findings=findings,
        exceptions_used=exceptions_used,
        manifest=manifest_coverage(public_dir) if tree_exists else {},
        today=today,
        limits={
            "maxFileBytes": max_file_bytes,
            "maxDecodedBytes": max_decoded_bytes,
            "maxJsonLines": MAX_JSON_LINES,
            "maxJsonNodes": MAX_JSON_NODES,
            "maxMatchesPerRule": MAX_MATCHES_PER_RULE,
        },
    )
    return findings, report, allowlist


def _describe(finding: Finding) -> str:
    location = finding.file
    if finding.line:
        location = f"{location}:{finding.line}"
    if finding.path:
        location = f"{location} {finding.path}"
    label = f"[{finding.kind}]"
    if finding.exception:
        return f"{label} EXCEPTION {finding.exception} {location} — {finding.detail}"
    return f"{label} {location} — {finding.detail}"


def print_report(
    findings: list[Finding],
    report: dict[str, Any],
    allowlist: Allowlist,
    *,
    report_only: bool,
) -> int:
    violations = [finding for finding in findings if finding.severity == SEVERITY_VIOLATION]
    incomplete = [finding for finding in findings if finding.severity == SEVERITY_INCOMPLETE]
    warnings = [finding for finding in findings if finding.severity == SEVERITY_WARNING]
    exempted = [finding for finding in findings if finding.severity == SEVERITY_SUPPRESSED]

    trees = report["trees"]
    public = trees["public"]
    dist = trees["dist"]
    manifests = report.get("manifests") or {}

    approval = report.get("approval") or {}
    expiry = approval.get("expires")
    print(f"POLICY: {'report-only (NOT ENFORCED)' if report_only else 'enforcing'}")
    print(
        f"APPROVAL: inventory {approval.get('status', 'unknown')} on "
        f"{approval.get('approvedOn', 'unknown')}"
        + (f", approval expires {expiry}" if expiry else ", no expiry recorded")
        + f"; evaluated on {approval.get('evaluatedOn', 'unknown')}"
    )
    print(
        f"INVENTORY source: {public['files']} files, {public['bytes']} bytes, "
        f"{len(public['groups'])} groups declared, {public['opaque']} opaque assets"
    )
    if dist is None:
        print("ARTIFACT: not measured")
    else:
        print(
            f"ARTIFACT: {dist['files']} files, {dist['bytes']} bytes "
            f"({len([f for f in report['files']['dist'] if f['source'] == 'public'])} public-derived, "
            f"{len([f for f in report['files']['dist'] if f['source'] == 'generated'])} generated)"
        )
    print(
        f"SCAN: {public['decoded']} decoded source payloads"
        + (f", {dist['decoded']} decoded artifact payloads" if dist is not None else "")
        + f", {public['scannedCharacters']}"
        + (f" + {dist['scannedCharacters']}" if dist is not None else "")
        + " characters examined"
    )
    if manifests:
        assets = manifests["manifestAssets"]
        print(
            f"MANIFESTS: {manifests['dataFiles']} public data files; "
            f"{manifests['covered']} named by manifest.json ({assets.get('manifest.json', 0)}) / "
            f"dashboard-release.json ({assets.get('dashboard-release.json', 0)}) / "
            f"dashboard-release-v2.json ({assets.get('dashboard-release-v2.json', 0)}); "
            f"{manifests['uncovered']} outside every manifest "
            f"(groups make them explicit: {', '.join(f'{k}:{v}' for k, v in manifests['uncoveredByDirectory'].items())})"
        )

    for entry in report["exceptions"]:
        state = "EXPIRED" if entry["expired"] else "APPROVED"
        print(
            f"EXCEPTION {entry['id']}: {state} {entry['approvedOn']} -> {entry['expires']}, "
            f"{entry['suppressed']} finding(s) suppressed, owner {entry['owner']}"
        )

    for finding in violations:
        print(f"{'WOULD-FAIL' if report_only else 'FAIL'} {_describe(finding)}")
    for finding in incomplete:
        print(f"INCOMPLETE {_describe(finding)}")
    for finding in warnings:
        print(f"WARN {_describe(finding)}")
    for finding in exempted:
        print(f"EXEMPT {_describe(finding)}")

    if incomplete:
        print(
            f"STATUS: INCOMPLETE — {len(incomplete)} unscannable/skipped item(s) and "
            f"{len(violations)} violation(s). Unscannable data never counts as success."
        )
        return 1
    if violations:
        if report_only:
            print(
                f"STATUS: WOULD FAIL — {len(violations)} violation(s), not enforced in report-only "
                "mode. Enabling this gate needs the inventory/exception approval (spec §6)."
            )
            return 0
        print(f"STATUS: FAIL — {len(violations)} violation(s)")
        return 1
    print(
        f"STATUS: PASS — inventory, artifact parity and scan are complete "
        f"({len(warnings)} warning(s), {len(exempted)} finding(s) suppressed by approved "
        "exceptions and disclosed above)"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inventory and scan the public publication surface (R08/F10)",
        epilog=(
            "Report-only while staging: --report-only prints WOULD-FAIL findings without a "
            "non-zero exit for policy violations (incomplete scans still fail). Wiring this "
            "into CI/deploy requires the spec §6 inventory/exception approval."
        ),
    )
    parser.add_argument("--allowlist", type=Path, default=DEFAULT_ALLOWLIST)
    parser.add_argument("--public-dir", type=Path, default=DEFAULT_PUBLIC_DIR)
    parser.add_argument("--dist-dir", type=Path, default=DEFAULT_DIST_DIR)
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="write the full inventory (per-file hashes, groups, findings) as JSON",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="stage a rollout: policy violations are reported but not enforced",
    )
    parser.add_argument("--max-file-bytes", type=int, default=MAX_FILE_BYTES)
    parser.add_argument("--max-decoded-bytes", type=int, default=MAX_DECODED_BYTES)
    parser.add_argument(
        "--today",
        type=date.fromisoformat,
        default=None,
        metavar="YYYY-MM-DD",
        help="evaluate exception expiry against this date (default: the local date)",
    )
    args = parser.parse_args(argv)

    try:
        findings, report, allowlist = run_audit(
            allowlist_path=args.allowlist,
            public_dir=args.public_dir,
            dist_dir=args.dist_dir,
            max_file_bytes=args.max_file_bytes,
            max_decoded_bytes=args.max_decoded_bytes,
            today=args.today,
        )
    except InventoryError as exc:
        print(f"CONFIG {exc}")
        return 2

    exit_code = print_report(findings, report, allowlist, report_only=args.report_only)
    if args.json_report is not None:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"REPORT {args.json_report}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
