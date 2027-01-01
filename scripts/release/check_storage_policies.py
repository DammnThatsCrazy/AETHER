#!/usr/bin/env python3
"""Validate the storage policy registry — schema, coherence, and coverage.

FT-7-STORAGE-DESCRIPTORS upgraded this gate from the PR-0 seed (schema-only)
to full enforcement:

  1. Schema + coherence (unchanged from the seed gate, never weakened):
     every policy has the required fields, no duplicate resource types,
     delete_behavior is a known value, and legal-retention data can never be
     hard-deleted.

  2. Coverage (new, fail-closed): the persistent-resource inventory is derived
     from the repo itself — BaseRepository-backed store names declared
     anywhere under ``services/api`` (``super().__init__("<table>")``) plus every
     table created by ``services/api/alembic/versions``
     migrations (literal ``CREATE TABLE IF NOT EXISTS`` statements and the
     ``*TABLES*`` list/tuple/dict constants used by loop-style migrations).
     Every inventory entry MUST have a policy, and every policy MUST map to an
     inventory entry (no stale/typo'd policies masking coverage). Adding a new
     repository or migration-created table without a policy fails CI.

  3. Enforcement flag: ``enforcement_status`` must be ``enforced``. Flipping it
     back to ``seed`` does not bypass coverage — coverage always runs.

Usage: python scripts/release/check_storage_policies.py
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import Reporter, load_yaml, main_guard, repo_root  # noqa: E402

REQUIRED_FIELDS = [
    "resource_type", "authoritative_store", "metadata_store",
    "projection_stores", "codec", "format", "retention_class",
    "delete_behavior", "legal_hold_supported",
    # FT-7: the full seed schema is now mandatory on every policy.
    "cache_ttl_seconds", "materialization_mode",
    "allow_adaptive_materialization", "allow_object_externalization",
    "allow_historical_table_storage", "requires_consent_invalidation",
    "requires_permission_hash",
]
VALID_DELETE = {"hard_delete", "tombstone", "preserve"}
VALID_CODEC = {"zstd", "none"}

_BACKEND_REL = Path("services") / "api"
_STORE_RE = re.compile(r'super\(\)\.__init__\(\s*"([A-Za-z_][A-Za-z0-9_]*)"')
# The opening parenthesis keeps prose about "CREATE TABLE" statements out.
_CREATE_RE = re.compile(r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(")
# One-table migrations name it once: ``TABLE = "x"`` and ``CREATE TABLE {TABLE} (``.
_CREATE_CONST_RE = re.compile(r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?\{([A-Za-z_][A-Za-z0-9_]*)\}\s*\(")
_TABLE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,62}$")


def repo_store_names(root: Path) -> set[str]:
    """BaseRepository-backed store names declared anywhere in the backend.

    Most stores live in ``repositories/repos.py``, but domain modules subclass
    ``BaseRepository`` with ``super().__init__("<table>")`` too, and their
    runtime-created tables are just as persistent. Tests and migrations are
    skipped (migrations are covered by :func:`alembic_table_names`).
    """
    backend = root / _BACKEND_REL
    names: set[str] = set()
    for path in sorted(backend.rglob("*.py")):
        parts = path.relative_to(backend).parts
        if parts[0] in {"tests", "alembic"} or "__pycache__" in parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name in _STORE_RE.findall(text):
            if _TABLE_NAME_RE.match(name):
                names.add(name)
        names.update(direct_store_names(text))
    return names


def _module_string_constants(tree: ast.Module) -> dict[str, str]:
    """Module-level ``NAME = "value"`` (and annotated) string constants."""
    constants: dict[str, str] = {}
    for node in tree.body:
        value = getattr(node, "value", None)
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        for target in targets:
            if isinstance(target, ast.Name):
                constants[target.id] = value.value
    return constants


def _table_arg(call: ast.Call) -> ast.AST | None:
    if call.args:
        return call.args[0]
    for keyword in call.keywords:
        if keyword.arg in {"table", "table_name"}:
            return keyword.value
    return None


def _is_super_init(call: ast.Call) -> bool:
    func = call.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "__init__"
        and isinstance(func.value, ast.Call)
        and isinstance(func.value.func, ast.Name)
        and func.value.func.id == "super"
    )


def direct_store_names(source: str) -> set[str]:
    """Store names the ``super().__init__("<table>")`` text match misses.

    * ``BaseRepository(<table>)`` constructed directly, on one line or several,
      positionally or as ``table=``/``table_name=``;
    * ``super().__init__(<CONSTANT>)`` inside a class whose bases name a
      repository (``...Repository``/``...Repo``), so other classes passing a
      string constant to their parent are not mistaken for stores.

    ``<table>`` is a string literal or a module-level string constant. A table
    name computed at run time (``BaseRepository(table)`` over a parameter) is
    not resolvable statically and is left to the store that declares it.
    """
    # Either form needs these names in the text, so most modules need no parse.
    if "BaseRepository" not in source and not ("Repo" in source and "super" in source):
        return set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    constants = _module_string_constants(tree)

    def resolve(node: ast.AST | None) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
        elif isinstance(node, ast.Name) and node.id in constants:
            value = constants[node.id]
        else:
            return None
        return value if _TABLE_NAME_RE.match(value) else None

    names: set[str] = set()

    def visit(node: ast.AST, repo_class: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                bases = {
                    base.attr if isinstance(base, ast.Attribute) else getattr(base, "id", "")
                    for base in child.bases
                }
                visit(child, any(b.endswith(("Repository", "Repo")) for b in bases))
                continue
            if isinstance(child, ast.Call):
                callee = child.func
                callee_name = callee.attr if isinstance(callee, ast.Attribute) else getattr(callee, "id", "")
                if callee_name == "BaseRepository" or (repo_class and _is_super_init(child)):
                    name = resolve(_table_arg(child))
                    if name:
                        names.add(name)
            visit(child, repo_class)

    visit(tree, False)
    return names


def _strings_from_node(node: ast.AST) -> list[str]:
    """String constants inside a list/tuple/set literal, or dict keys."""
    out: list[str] = []
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                out.append(elt.value)
    elif isinstance(node, ast.Dict):
        for key in node.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                out.append(key.value)
    return out


def alembic_table_names(root: Path) -> set[str]:
    """Tables created by alembic migrations.

    Covers literal ``CREATE TABLE IF NOT EXISTS <name>`` DDL, literal
    ``op.create_table("<name>", ...)`` calls, and the loop-style migrations
    that render ``CREATE TABLE IF NOT EXISTS {table}`` from a
    ``TABLES = [...]`` / ``_TABLES = {...}`` constant: any assignment whose
    target name contains "table" contributes its string list items / dict
    keys, filtered to valid table-name shapes.
    """
    names: set[str] = set()
    versions = root / _BACKEND_REL / "alembic" / "versions"
    for path in sorted(versions.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        names.update(_CREATE_RE.findall(text))
        tree = ast.parse(text)
        constants = _module_string_constants(tree)
        names.update(constants[c] for c in _CREATE_CONST_RE.findall(text) if c in constants)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and node.args:
                callee = node.func
                callee_name = callee.attr if isinstance(callee, ast.Attribute) else getattr(callee, "id", "")
                first = node.args[0]
                if (
                    callee_name == "create_table"
                    and isinstance(first, ast.Constant)
                    and isinstance(first.value, str)
                    and _TABLE_NAME_RE.match(first.value)
                ):
                    names.add(first.value)
                continue
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and "table" in target.id.lower():
                    for value in _strings_from_node(node.value):
                        if _TABLE_NAME_RE.match(value):
                            names.add(value)
    return names


UNCOVERED_BASELINE = Path("scripts") / "allowlists" / "storage_policy_uncovered.json"


def uncovered_baseline(root: Path) -> set[str]:
    """Persistent tables that predate this check and still have no storage policy.

    Shrink-only, like the other ``scripts/allowlists`` files: a NEW table without
    a policy fails the gate, and an entry that gains a policy (or stops being a
    persistent resource) must be removed from the baseline.
    """
    path = root / UNCOVERED_BASELINE
    if not path.exists():
        return set()
    return set(json.loads(path.read_text(encoding="utf-8")))


def persistent_resource_inventory(root: Path | None = None) -> set[str]:
    """Every persistent resource type the repo actually declares."""
    root = root or repo_root()
    return repo_store_names(root) | alembic_table_names(root)


def check() -> int:
    r = Reporter("STORAGE POLICIES — config/storage_policies.yaml schema + coverage")

    try:
        data = load_yaml("config/storage_policies.yaml")
    except FileNotFoundError:
        r.fail("config/storage_policies.yaml not found")
        return r.finish()

    policies = (data or {}).get("policies", [])
    r.require(isinstance(policies, list) and bool(policies),
              "policies list present", "policies list missing or empty")

    seen: set[str] = set()
    for idx, pol in enumerate(policies or []):
        rt = (pol or {}).get("resource_type", f"#{idx}")
        missing = [f for f in REQUIRED_FIELDS if f not in (pol or {})]
        r.require(not missing, f"{rt}: all policy fields present",
                  f"{rt}: missing fields {missing}")

        if rt in seen:
            r.fail(f"{rt}: duplicate resource_type policy")
        seen.add(rt)

        delete = (pol or {}).get("delete_behavior")
        if delete is not None and delete not in VALID_DELETE:
            r.fail(f"{rt}: invalid delete_behavior {delete!r}")

        codec = (pol or {}).get("codec")
        if codec is not None and codec not in VALID_CODEC:
            r.fail(f"{rt}: invalid codec {codec!r} (must be one of {sorted(VALID_CODEC)})")

        # Legal/audit data must not be hard-deletable.
        if (pol or {}).get("retention_class") == "legal" and delete == "hard_delete":
            r.fail(f"{rt}: legal retention_class cannot use hard_delete")

    # ------------------------------------------------------------------
    # FT-7 enforcement: registry must be flipped to enforced, and coverage
    # runs regardless of the declared status (fail-closed either way).
    # ------------------------------------------------------------------
    status = (data or {}).get("enforcement_status")
    r.require(status == "enforced",
              "enforcement_status is 'enforced'",
              f"enforcement_status must be 'enforced', found {status!r}")

    inventory = persistent_resource_inventory()
    r.require(bool(inventory),
              f"persistent-resource inventory derived ({len(inventory)} types)",
              "persistent-resource inventory came back empty — extractor broken")

    baseline = uncovered_baseline(repo_root())
    missing_policies = sorted(inventory - seen - baseline)
    if missing_policies:
        for name in missing_policies:
            r.fail(f"{name}: persistent resource type has NO storage policy")
    else:
        r.ok("every persistent resource type has a storage policy")

    for name in sorted(baseline):
        if name not in inventory:
            r.fail(f"{name}: baseline entry is not a persistent resource — REMOVE it (shrink-only)")
        elif name in seen:
            r.fail(f"{name}: baseline entry now has a storage policy — REMOVE it (shrink-only)")
    if baseline and not any(n not in inventory or n in seen for n in baseline):
        r.ok(f"{len(baseline)} pre-existing uncovered tables baselined (shrink-only)")

    unknown_policies = sorted(seen - inventory)
    if unknown_policies:
        for name in unknown_policies:
            r.fail(
                f"{name}: policy does not match any persistent resource type "
                "(stale policy or typo — remove or fix it)"
            )
    else:
        r.ok("every policy maps to a real persistent resource type")

    return r.finish()


if __name__ == "__main__":
    main_guard(check)
