"""Canonical test-suite registry loader.

``config/test_suites.yaml`` is the single source of truth for every automated
test suite in the repo: where it lives, how to run it, which environments it
is expected to run in, and what happens when it cannot run there. This module
is the only supported way to read that registry.

Two consumers exist today:

- ``scripts/repo_doctor.py`` replaces its two previously hardcoded pytest
  invocations (root ``tests/`` and ``services/ml/tests``) with a
  registry-driven loop over every pytest-runner suite that applies to the
  current mode (``--check``/``--fix`` -> environment ``local``, ``--ci`` ->
  environment ``ci``).
- ``.github/workflows/repo-health.yml``'s ``backend-tests`` job, which calls
  ``suites_for(suites, "backend")`` to get the single full-backend-tree suite
  and ``build_command(suite)`` to get its argv. That call predates this
  module (it ships a full-tree fallback for the time before this file
  existed) -- ``suites_for`` is written to satisfy it exactly, see the
  docstring on ``suites_for`` for how.

Everything here is strict and fails loudly: unknown keys, bad enum values,
paths that don't exist, and a ``documented_quarantine`` suite missing its
required ``quarantine`` block are all typed ``TestSuiteConfigError``\\s, never
silently-defaulted or coerced. Runtime-aware metadata is part of this same
registry; it is not a second suite registry.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional, Sequence

import yaml

ROOT = Path(__file__).resolve().parents[2]

ENVIRONMENTS = ("local", "ci", "release")
SKIP_POLICIES = ("never", "local_only", "documented_quarantine")
RELEASE_CLASSES = ("pr_gate", "live_certification", "advisory")
ISOLATION_MODES = ("process", "workspace", "serial", "parallel")
LANES = ("fast", "pr", "integration", "regression", "release")
RUNTIME_CLASSES = ("tiny", "small", "medium", "heavy")
SUITE_ROLES = ("component", "aggregate")
DEPENDENCY_PROFILES = (
    "ci-control",
    "python-root",
    "python-all",
    "python-backend",
    "python-agent",
    "python-ml",
    "python-security",
    "node-frontend",
    "node-sdk",
    "node-contracts",
    "docker-backend",
)

_REQUIRES_KEYS = {"python_packages", "services", "docker", "credentials"}
_QUARANTINE_KEYS = {"reason", "owner", "expires"}
_SUITE_KEYS = {
    "id",
    "suite_role",
    "paths",
    "runner",
    "subsystem",
    "owner",
    "components",
    "contracts",
    "dependencies",
    "dependency_profile",
    "runtime_class",
    "isolation",
    "lane",
    "profiles",
    "expected_runtime_seconds",
    "hard_runtime_budget_seconds",
    "requires",
    "environments",
    "skip_policy",
    "release_class",
    "evidence_artifact",
    "quarantine",
}
_TOP_LEVEL_KEYS = {"schema_version", "canonical_source", "suites"}


class TestSuiteConfigError(ValueError):
    """The test-suite registry is malformed. Never caught-and-defaulted."""


@dataclass(frozen=True)
class Requires:
    python_packages: tuple[str, ...] = ()
    services: tuple[str, ...] = ()
    docker: bool = False
    credentials: tuple[str, ...] = ()

    @property
    def needs_live_infra(self) -> bool:
        """True when this suite structurally depends on something CI can't
        fabricate on its own (a live service, Docker, or real credentials).

        Consumed by ``load_suites`` to enforce that such a suite can never be
        declared ``skip_policy: never`` -- "never skip" means "must always be
        runnable in its declared environments", which a live-infra dependency
        cannot honestly promise.
        """
        return bool(self.services) or self.docker or bool(self.credentials)


@dataclass(frozen=True)
class Quarantine:
    reason: str
    owner: str
    expires: str


@dataclass(frozen=True)
class TestSuite:
    id: str
    suite_role: str
    paths: tuple[str, ...]
    runner: tuple[str, ...]
    subsystem: str
    owner: str
    components: tuple[str, ...]
    contracts: tuple[str, ...]
    dependencies: tuple[str, ...]
    dependency_profile: str
    runtime_class: str
    isolation: str
    lane: str
    profiles: tuple[str, ...]
    expected_runtime_seconds: float
    hard_runtime_budget_seconds: float
    requires: Requires
    environments: tuple[str, ...]
    skip_policy: str
    release_class: str
    evidence_artifact: Optional[str] = None
    quarantine: Optional[Quarantine] = None


def _err(where: str, message: str) -> TestSuiteConfigError:
    return TestSuiteConfigError(f"{where}: {message}")


def _require_keys(data: dict, allowed: set, where: str) -> None:
    if not isinstance(data, dict):
        raise _err(where, f"expected a mapping, got {type(data).__name__}")
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise _err(where, f"unknown key(s): {', '.join(unknown)} (allowed: {sorted(allowed)})")


def _require_str(data: dict, key: str, where: str, *, allow_empty: bool = False) -> str:
    if key not in data:
        raise _err(where, f"missing required key '{key}'")
    value = data[key]
    if not isinstance(value, str):
        raise _err(where, f"'{key}' must be a string, got {type(value).__name__}")
    if not allow_empty and not value.strip():
        raise _err(where, f"'{key}' must not be empty")
    return value


def _require_str_list(data: dict, key: str, where: str, *, allow_empty: bool = False) -> tuple[str, ...]:
    if key not in data:
        raise _err(where, f"missing required key '{key}'")
    value = data[key]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _err(where, f"'{key}' must be a list of strings")
    if not allow_empty and not value:
        raise _err(where, f"'{key}' must not be empty")
    return tuple(value)


def _require_positive_number(data: dict, key: str, where: str) -> float:
    if key not in data:
        raise _err(where, f"missing required key '{key}'")
    value = data[key]
    # bool is an int subclass, but is never a meaningful runtime budget.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _err(where, f"'{key}' must be a positive finite number")
    if value <= 0 or value != value or value in (float("inf"), float("-inf")):
        raise _err(where, f"'{key}' must be a positive finite number")
    return float(value)


def _declared_dependency_profiles(root: Path) -> dict[str, dict[str, Any]]:
    """Load the execution profile registry when present.

    Focused loader tests construct temporary registries without the repository
    config tree, so the enum remains the local fallback for those fixtures.
    The real registry is always checked against config/dependency_profiles.yaml.
    """
    path = root / "config" / "dependency_profiles.yaml"
    if not path.exists():
        return {name: {} for name in DEPENDENCY_PROFILES}
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise _err(str(path), f"invalid dependency profile YAML: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise _err(str(path), "dependency profile registry must declare schema_version: 1")
    profiles = raw.get("profiles")
    if not isinstance(profiles, dict) or set(profiles) != set(DEPENDENCY_PROFILES):
        raise _err(str(path), f"profiles must define exactly {DEPENDENCY_PROFILES}")
    for profile_id, profile in profiles.items():
        if not isinstance(profile, dict):
            raise _err(str(path), f"profile {profile_id!r} must be a mapping")
        if profile.get("runtime_class") not in RUNTIME_CLASSES:
            raise _err(str(path), f"profile {profile_id!r} has an invalid runtime_class")
        if not isinstance(profile.get("node"), bool) or not isinstance(profile.get("docker"), bool):
            raise _err(str(path), f"profile {profile_id!r} node/docker flags must be booleans")
    return profiles


def load_dependency_profiles(root: str | Path = ROOT) -> dict[str, dict[str, Any]]:
    """Load the canonical dependency-profile registry for execution planners.

    Dependency profiles describe setup inputs only; they never select suites.
    Keeping this accessor beside the suite loader ensures planners and workers
    validate the same profile contract as the canonical registry.
    """
    return _declared_dependency_profiles(Path(root))


@lru_cache(maxsize=1)
def _all_extras() -> frozenset[str]:
    """The extras that pyproject's ``all`` extra pulls in."""
    import tomllib  # only CI planning needs it, and Python 3.10 lacks it

    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    return frozenset(name.strip() for dep in extras["all"]
                     for name in dep.partition("[")[2].partition("]")[0].split(","))


def profile_covers(worker: dict[str, Any], suite: dict[str, Any]) -> bool:
    """Whether a worker set up for one dependency profile can run another profile's suite.

    Every worker installs the ci-control extra first. ``all`` covers only the
    extras pyproject lists under it (``agent-celery`` is not one of them).
    """
    if suite.get("node", False) and not worker.get("node", False):
        return False
    if suite.get("docker", False) and not worker.get("docker", False):
        return False
    installed = set((worker.get("python_extra") or "").split(","))
    if "all" in installed:
        installed |= _all_extras()
    needed = set((suite.get("python_extra") or "").split(",")) - {"", "ci-control"}
    return needed <= installed


def _parse_requires(data: Any, where: str) -> Requires:
    if data is None:
        raise _err(where, "missing required key 'requires'")
    _require_keys(data, _REQUIRES_KEYS, where)
    python_packages = tuple(data.get("python_packages", []) or [])
    services = tuple(data.get("services", []) or [])
    docker = data.get("docker", False)
    credentials = tuple(data.get("credentials", []) or [])
    if not isinstance(docker, bool):
        raise _err(where, f"'docker' must be a bool, got {type(docker).__name__}")
    for name, val in (("python_packages", python_packages), ("services", services), ("credentials", credentials)):
        if not all(isinstance(v, str) for v in val):
            raise _err(where, f"'{name}' must be a list of strings")
    return Requires(python_packages=python_packages, services=services, docker=docker, credentials=credentials)


def _parse_quarantine(data: Any, where: str) -> Quarantine:
    if not isinstance(data, dict):
        raise _err(where, f"'quarantine' must be a mapping, got {type(data).__name__}")
    _require_keys(data, _QUARANTINE_KEYS, where)
    reason = _require_str(data, "reason", where)
    owner = _require_str(data, "owner", where)
    expires = _require_str(data, "expires", where)
    return Quarantine(reason=reason, owner=owner, expires=expires)


def _parse_suite(data: Any, index: int, root: Path) -> TestSuite:
    where = f"suites[{index}]"
    if not isinstance(data, dict):
        raise _err(where, f"expected a mapping, got {type(data).__name__}")
    _require_keys(data, _SUITE_KEYS, where)

    suite_id = _require_str(data, "id", where)
    where = f"suite '{suite_id}'"

    suite_role = _require_str(data, "suite_role", where)
    if suite_role not in SUITE_ROLES:
        raise _err(where, f"invalid suite_role {suite_role!r} (allowed: {SUITE_ROLES})")

    paths = _require_str_list(data, "paths", where)
    for p in paths:
        if not (root / p).exists():
            raise _err(where, f"path does not exist: {p!r} (resolved: {root / p})")

    runner = _require_str_list(data, "runner", where)
    subsystem = _require_str(data, "subsystem", where)
    owner = _require_str(data, "owner", where)
    components = _require_str_list(data, "components", where)
    contracts = _require_str_list(data, "contracts", where, allow_empty=True)
    dependencies = _require_str_list(data, "dependencies", where, allow_empty=True)
    dependency_profile = _require_str(data, "dependency_profile", where)
    if dependency_profile not in DEPENDENCY_PROFILES:
        raise _err(
            where,
            f"'dependency_profile' must be one of {DEPENDENCY_PROFILES}, got {dependency_profile!r}",
        )
    runtime_class = _require_str(data, "runtime_class", where)
    if runtime_class not in RUNTIME_CLASSES:
        raise _err(
            where,
            f"'runtime_class' must be one of {RUNTIME_CLASSES}, got {runtime_class!r}",
        )
    isolation = _require_str(data, "isolation", where)
    if isolation not in ISOLATION_MODES:
        raise _err(where, f"invalid isolation {isolation!r} (allowed: {ISOLATION_MODES})")
    lane = _require_str(data, "lane", where)
    if lane not in LANES:
        raise _err(where, f"invalid lane {lane!r} (allowed: {LANES})")
    profiles = _require_str_list(data, "profiles", where)
    expected_runtime_seconds = _require_positive_number(data, "expected_runtime_seconds", where)
    hard_runtime_budget_seconds = _require_positive_number(data, "hard_runtime_budget_seconds", where)
    if expected_runtime_seconds > hard_runtime_budget_seconds:
        raise _err(
            where,
            "'expected_runtime_seconds' must not exceed 'hard_runtime_budget_seconds'",
        )
    requires = _parse_requires(data.get("requires"), where)

    environments = _require_str_list(data, "environments", where)
    bad_envs = sorted(set(environments) - set(ENVIRONMENTS))
    if bad_envs:
        raise _err(where, f"invalid environment(s): {bad_envs} (allowed: {ENVIRONMENTS})")
    if len(set(environments)) != len(environments):
        raise _err(where, "'environments' contains duplicates")
    if suite_role == "aggregate" and lane in {"fast", "pr", "integration"}:
        raise _err(where, "aggregate suites must remain regression/release-only")
    if suite_role == "aggregate" and "ci" in environments:
        raise _err(where, "aggregate suites must not be part of the ordinary ci environment")

    skip_policy = _require_str(data, "skip_policy", where)
    if skip_policy not in SKIP_POLICIES:
        raise _err(where, f"invalid skip_policy {skip_policy!r} (allowed: {SKIP_POLICIES})")

    release_class = _require_str(data, "release_class", where)
    if release_class not in RELEASE_CLASSES:
        raise _err(where, f"invalid release_class {release_class!r} (allowed: {RELEASE_CLASSES})")

    if "evidence_artifact" not in data:
        raise _err(where, "missing required key 'evidence_artifact' (use null if none)")
    evidence_artifact = data["evidence_artifact"]
    if evidence_artifact is not None and not isinstance(evidence_artifact, str):
        raise _err(where, "'evidence_artifact' must be a string or null")
    if isinstance(evidence_artifact, str):
        if (
            not evidence_artifact.strip()
            or evidence_artifact.startswith(("/", "\\"))
            or "://" in evidence_artifact
        ):
            raise _err(where, "'evidence_artifact' must be a non-empty repository-relative path")
        if ".." in Path(evidence_artifact).parts:
            raise _err(where, "'evidence_artifact' must not escape the repository")
    if release_class == "pr_gate" and evidence_artifact is None:
        raise _err(
            where,
            "blocking pr_gate suites must declare an evidence_artifact; use an explicit "
            "repository-relative JSON/JSONL destination",
        )

    if "quarantine" not in data:
        raise _err(where, "missing required key 'quarantine' (use null if not quarantined)")
    quarantine_raw = data["quarantine"]
    quarantine: Optional[Quarantine]
    if skip_policy == "documented_quarantine":
        if quarantine_raw is None:
            raise _err(where, "skip_policy is 'documented_quarantine' but 'quarantine' is null; "
                               "a reason/owner/expires block is required")
        quarantine = _parse_quarantine(quarantine_raw, where)
    else:
        if quarantine_raw is not None:
            raise _err(where, f"'quarantine' must be null when skip_policy is {skip_policy!r} "
                               "(quarantine metadata is only meaningful for documented_quarantine suites)")
        quarantine = None

    if requires.needs_live_infra and skip_policy == "never":
        raise _err(
            where,
            "declares live-infra requirements (services/docker/credentials) but "
            "skip_policy is 'never' -- a suite that structurally cannot run without "
            "live services/Docker/credentials can never honestly promise it always "
            "runs; use 'local_only' or 'documented_quarantine' instead",
        )

    return TestSuite(
        id=suite_id,
        suite_role=suite_role,
        paths=paths,
        runner=runner,
        subsystem=subsystem,
        owner=owner,
        components=components,
        contracts=contracts,
        dependencies=dependencies,
        dependency_profile=dependency_profile,
        runtime_class=runtime_class,
        isolation=isolation,
        lane=lane,
        profiles=profiles,
        expected_runtime_seconds=expected_runtime_seconds,
        hard_runtime_budget_seconds=hard_runtime_budget_seconds,
        requires=requires,
        environments=environments,
        skip_policy=skip_policy,
        release_class=release_class,
        evidence_artifact=evidence_artifact,
        quarantine=quarantine,
    )


def load_suites(path: str | Path, *, root: Path = ROOT) -> list[TestSuite]:
    """Load and strictly validate the canonical test-suite registry.

    Raises ``TestSuiteConfigError`` (never returns a partial/defaulted result)
    on: unknown top-level or per-suite keys, missing or invalid runtime-aware
    metadata, invalid enum values, a suite path that doesn't exist on disk, a
    ``documented_quarantine`` suite missing its ``quarantine`` block (or a
    non-quarantined suite carrying one), a duplicate suite id, or a suite that
    both needs live infra and claims ``skip_policy: never``.
    """
    resolved = Path(path)
    if not resolved.is_absolute():
        resolved = root / resolved
    if not resolved.exists():
        raise _err(str(resolved), "registry file does not exist")

    try:
        raw = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise _err(str(resolved), f"invalid YAML: {exc}") from exc

    if not isinstance(raw, dict):
        raise _err(str(resolved), f"expected a top-level mapping, got {type(raw).__name__}")
    _require_keys(raw, _TOP_LEVEL_KEYS, str(resolved))

    if "suites" not in raw or not isinstance(raw["suites"], list):
        raise _err(str(resolved), "missing required top-level key 'suites' (must be a list)")

    _declared_dependency_profiles(root)
    suites = [_parse_suite(entry, i, root) for i, entry in enumerate(raw["suites"])]

    seen: dict[str, int] = {}
    for i, suite in enumerate(suites):
        if suite.id in seen:
            raise _err(str(resolved), f"duplicate suite id {suite.id!r} (suites[{seen[suite.id]}] and suites[{i}])")
        seen[suite.id] = i

    return suites


def is_pytest_suite(suite: TestSuite) -> bool:
    """True when this suite's runner is a Python/pytest invocation.

    ``scripts/repo_doctor.py`` only ever drives pytest-runner suites from the
    registry (its non-pytest checks -- npm workspaces, Hardhat -- are
    deliberately left untouched); ``scripts/validate_test_suite_coverage.py``
    uses this same predicate so its notion of "invoked by repo_doctor" can
    never drift from what repo_doctor actually runs.
    """
    return (
        "pytest" in suite.runner
        or "scripts/run_pytest_files.py" in suite.runner
        or "scripts/run_backend_tests.py" in suite.runner
        or "scripts/run_ml_tests.py" in suite.runner
    )


def suites_for(
    suites: Sequence[TestSuite],
    selector: str,
    release_class: Optional[str] = None,
) -> list[TestSuite]:
    """Filter suites by environment or by subsystem, then optionally by release_class.

    ``selector`` is matched two ways, in order:

    1. If it is one of the declared environment enum values (``local``,
       ``ci``, ``release``), suites whose ``environments`` list contains it
       are returned.
    2. Otherwise it is treated as an exact ``subsystem`` match.

    This dual behavior exists for a concrete, already-shipped reason:
    ``.github/workflows/repo-health.yml``'s ``backend-tests`` job calls
    ``suites_for(suites, "backend")`` expecting "the backend suite(s)", not
    "suites tagged for an environment named backend" (no such environment
    exists in ``ENVIRONMENTS`` -- that call would otherwise raise). Environment
    selection stays enum-validated (a typo like ``"backedn"`` is not silently
    treated as a subsystem) by virtue of falling through to exact subsystem
    matching, which simply returns an empty list for a subsystem nobody
    declared -- callers that need to distinguish "no such subsystem" from
    "no suites in this environment" should inspect the result.
    """
    if selector in ENVIRONMENTS:
        result = [s for s in suites if selector in s.environments]
    else:
        result = [s for s in suites if s.subsystem == selector]
    if release_class is not None:
        if release_class not in RELEASE_CLASSES:
            raise _err("suites_for", f"invalid release_class {release_class!r} (allowed: {RELEASE_CLASSES})")
        result = [s for s in result if s.release_class == release_class]
    return result


def build_command(suite: TestSuite) -> list[str]:
    """The argv to execute this suite, run with cwd at the repo root.

    A plain, validated passthrough of ``suite.runner`` -- suites whose runner
    needs a different working directory (Hardhat, standalone npm projects)
    encode that themselves (e.g. ``["bash", "-lc", "cd '<dir>' && ..."]``) so
    every suite's command is self-sufficient when run from the repo root.
    """
    if not suite.runner:
        raise _err(f"suite '{suite.id}'", "runner is empty; cannot build a command")
    return list(suite.runner)
