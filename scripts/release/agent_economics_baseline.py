#!/usr/bin/env python3
"""Compare what each branch holds for agent economics (EC-01).

For every ref: the git object of each path that matters, the Work Evidence
flags its release profiles turn on, its Alembic head, and whether the
checked-in staging apply policy names the Access Kit roles. It reads committed
objects only. It never fetches, switches branches or contacts a running
service, so what only a running service can show is listed as still unknown.

A ref that is not in this clone is reported as absent. Run
``git fetch origin development staging main`` first if you need it.

Usage:
  python scripts/release/agent_economics_baseline.py
  python scripts/release/agent_economics_baseline.py --json development origin/main
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from fnmatch import fnmatchcase
from itertools import combinations
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REFS = ("origin/development", "origin/staging", "origin/main")
PATHS = (
    "services/api/intelligence/work_evidence",
    "services/api/intelligence/work_evidence/economics",
    "services/api/actions/agent_attribution",
    "services/api/actions/agent_correlation",
    "services/api/actions/agent_lineage",
    "services/api/actions/agent_marketplace",
    "services/api/actions/agent_sessions",
    "services/api/value/x402",
    "services/api/graph/interop",
    "services/api/alembic/versions",
    "config/release/feature_flags/staging.yaml",
    "config/release/feature_flags/production.yaml",
    "config/founding_tenant_release.yaml",
    "config/runtime_deployment.yaml",
    "config/staging_apply_iam_policy.yaml",
    ".github/workflows/deploy.yml",
)
MIGRATIONS = "services/api/alembic/versions"
FLAG_PREFIX = "FEATURE_WORK_EVIDENCE"
ECONOMICS_FLAG = "FEATURE_WORK_EVIDENCE_ECONOMICS"
POLICY = "config/staging_apply_iam_policy.yaml"
ACCESS_ROLES = ("role/AETHER-staging-access-mcp-execution", "role/AETHER-staging-access-mcp-task")
STILL_UNKNOWN = (
    "The image digests that the API and the workers are running.",
    "The flags in effect in each running environment.",
    "The migration head in each running database.",
    "The policy that is attached to the staging apply role in AWS. Only the checked-in file was read.",
)


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def _commit(root: Path, ref: str) -> str | None:
    try:
        return git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}").strip()
    except subprocess.CalledProcessError:
        return None


def _objects(root: Path, sha: str) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for path in PATHS:
        entry = git(root, "ls-tree", sha, "--", path).split()
        out[path] = entry[2] if entry else None
    return out


def _yaml_at(root: Path, sha: str, path: str) -> Any:
    if not git(root, "ls-tree", sha, "--", path):
        return None
    return yaml.safe_load(git(root, "show", f"{sha}:{path}"))


def _flags(root: Path, sha: str, profile: str) -> dict[str, Any] | None:
    held = _yaml_at(root, sha, f"config/release/feature_flags/{profile}.yaml")
    if held is None:
        return None
    flags = held["runtime"]["flags"]
    on = sorted(f for f in flags.get("on") or [] if f.startswith(FLAG_PREFIX))
    off = sorted(f for f in flags.get("off") or [] if f.startswith(FLAG_PREFIX))
    default = str(flags.get("unlisted_default", "unknown"))
    economics = "on" if ECONOMICS_FLAG in on else "off" if ECONOMICS_FLAG in off else f"unlisted (default {default})"
    return {"on": on, "off": off, "unlisted_default": default, "economics": economics}


def _migration_heads(root: Path, sha: str) -> list[str]:
    """The revisions that no other revision builds on, read from the files as committed."""
    names = git(root, "ls-tree", "-r", "--name-only", sha, "--", MIGRATIONS).splitlines()
    revisions: set[str] = set()
    built_on: set[str] = set()
    for name in (n for n in names if n.endswith(".py")):
        for node in ast.parse(git(root, "show", f"{sha}:{name}")).body:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(
                node, ast.AnnAssign) else []
            for target in targets:
                if not isinstance(target, ast.Name) or target.id not in ("revision", "down_revision"):
                    continue
                held = ast.literal_eval(node.value) if node.value is not None else None
                values = {held} if isinstance(held, str) else set(held or ())
                (revisions if target.id == "revision" else built_on).update(values)
    return sorted(revisions - built_on)


def _access_roles(root: Path, sha: str) -> dict[str, Any]:
    """Whether the checked-in policy lets the apply role read, create and pass each Access Kit role."""
    policy = _yaml_at(root, sha, POLICY)
    if policy is None:
        return {"state": "no_policy_file", "roles": {}}
    roles: dict[str, list[str]] = {}
    for role in ACCESS_ROLES:
        actions: set[str] = set()
        for statement in policy.get("statements") or []:
            held = statement.get("resource") or []
            names = [str(arn).rpartition(":")[2] for arn in ([held] if isinstance(held, str) else held)]
            if any(fnmatchcase(role, name) for name in names):
                actions.update(statement.get("actions") or [])
        roles[role] = sorted(actions & {"iam:CreateRole", "iam:GetRole", "iam:PassRole"})
    whole = all(len(found) == 3 for found in roles.values())
    return {"state": "covered" if whole else "partly_covered" if any(roles.values()) else "not_covered", "roles": roles}


def _pair(root: Path, a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    left, right = git(root, "rev-list", "--left-right", "--count", f"{a['commit']}...{b['commit']}").split()
    return {"left": a["ref"], "right": b["ref"], "only_left": int(left), "only_right": int(right),
            "different_paths": [p for p in PATHS if a["objects"][p] != b["objects"][p]]}


def compare(refs: tuple[str, ...] = DEFAULT_REFS, root: Path = ROOT) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for ref in refs:
        sha = _commit(root, ref)
        if sha is None:
            rows.append({"ref": ref, "state": "absent"})
            continue
        rows.append({
            "ref": ref, "state": "present", "commit": sha,
            "committed_on": git(root, "show", "-s", "--format=%cs", sha).strip(),
            "objects": _objects(root, sha),
            "profiles": {name: _flags(root, sha, name) for name in ("staging", "production")},
            "migration_heads": _migration_heads(root, sha), "access_roles": _access_roles(root, sha),
        })
    present = [row for row in rows if row["state"] == "present"]
    return {"refs": rows, "pairs": [_pair(root, a, b) for a, b in combinations(present, 2)],
            "still_unknown": list(STILL_UNKNOWN)}


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(line) + " |" for line in (head, ["---"] * len(head), *rows)]


def markdown(result: dict[str, Any]) -> str:
    present = [row for row in result["refs"] if row["state"] == "present"]
    names = [row["ref"] for row in present]
    out = ["# Agent economics baseline", "",
           "Committed objects only. Local edits and running services are not read.", ""]
    out += [f"- {row['ref']} `{row['commit']}` ({row['committed_on']})" if row["state"] == "present"
            else f"- {row['ref']} is not in this clone" for row in result["refs"]]
    if present:
        out += ["", "## Source", "", *_table(["Path", *names], [
            [f"`{path}`", *((row["objects"][path] or "absent")[:12] for row in present)] for path in PATHS])]
        out += ["", "## Settings", "", *_table(["Setting", *names], [
            *([f"{profile} profile, Work Evidence flags on", *(
                "no profile" if row["profiles"][profile] is None
                else "<br>".join(row["profiles"][profile]["on"]) or "none" for row in present)]
              for profile in ("staging", "production")),
            *([f"{profile} profile, `{ECONOMICS_FLAG}`", *(
                "no profile" if row["profiles"][profile] is None
                else row["profiles"][profile]["economics"] for row in present)]
              for profile in ("staging", "production")),
            ["Alembic head", *("<br>".join(row["migration_heads"]) or "none" for row in present)],
            ["Access Kit roles in the staging apply policy", *(
                row["access_roles"]["state"].replace("_", " ") for row in present)],
        ])]
    if result["pairs"]:
        out += ["", "## Distance", "", *_table(["Pair", "Only left", "Only right", "Paths that differ"], [
            [f"{p['left']} and {p['right']}", str(p["only_left"]), str(p["only_right"]), str(len(p["different_paths"]))]
            for p in result["pairs"]])]
    out += ["", "## Still unknown", "", *(f"- {line}" for line in result["still_unknown"]), "",
            "This report approves nothing."]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("refs", nargs="*", help=f"refs to compare (default: {' '.join(DEFAULT_REFS)})")
    parser.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    parser.add_argument("--root", type=Path, default=ROOT, help="the clone to read")
    args = parser.parse_args(argv)
    result = compare(tuple(args.refs) or DEFAULT_REFS, args.root)
    print(json.dumps(result, indent=2) if args.json else markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
