from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from scripts import ci_select
from scripts.lib.test_suites import load_dependency_profiles, profile_covers

RULES, SUITES = ci_select.load()
PROFILES = load_dependency_profiles()
PR = {i for i, s in SUITES.items() if s["lane"] == "pr"}
CONTAINED_SUITES = {i for e in RULES["self_contained"] for i in e.get("suites", [])}
CONTAINED_CHECKS = {i for e in RULES["self_contained"] for i in e.get("checks", [])}


def sel(*paths: str) -> dict:
    return ci_select.select(list(paths), RULES, SUITES)


def test_docs_only_selects_only_docs_suite() -> None:
    r = sel("README.md", "docs/engineering/ci-v2/baseline.md")
    assert r["mode"] == "docs-only"
    assert list(r["suites"]) == ["docs"]


def test_frontend_component_selects_app_suites_and_critical_not_backend_matrix() -> None:
    r = sel("apps/kyber-web/src/components/Button.tsx")
    assert "frontend-kyber" in r["suites"]
    assert set(RULES["critical"]) <= set(r["suites"])
    assert "backend-value" not in r["suites"]
    assert r["mode"] == "targeted"


def test_auth_change_selects_identity_group() -> None:
    r = sel("services/api/identity/identity/service.py")
    assert {"backend-identity", "root-unit-security", "compliance"} <= set(r["suites"])


def test_sdk_change_selects_sdk_and_ingestion_contract() -> None:
    r = sel("packages/sdk/web/src/index.ts")
    assert {"sdk-web", "functionality-proof-ts", "backend-ingestion"} <= set(r["suites"])


@pytest.mark.parametrize("path", ["package-lock.json", "pyproject.toml", "Makefile",
                                  ".github/workflows/ci.yml", "scripts/anything.py",
                                  "packages/shared/src/x.ts", "config/ci/ownership.yaml"])
def test_fanout_paths_select_every_pr_suite(path: str) -> None:
    r = sel(path)
    assert r["mode"] == "broad-safe"
    assert PR - CONTAINED_SUITES <= set(r["suites"])


def test_unknown_executable_path_fails_closed_to_broad() -> None:
    r = sel("brand_new_dir/thing.py")
    assert r["mode"] == "broad-safe"
    assert PR - CONTAINED_SUITES <= set(r["suites"])
    assert any("unclassified" in x for x in r["reasons"])


def test_text_mixed_with_code_is_not_docs_only() -> None:
    r = sel("README.md", "apps/status/src/a.ts")
    assert r["mode"] == "targeted"
    assert "docs" in r["suites"] and "frontend-status" in r["suites"]


def test_conflicting_paths_union_suites() -> None:
    r = sel("apps/status/src/a.ts", "services/api/billing/x.py")
    assert {"frontend-status", "backend-value"} <= set(r["suites"])


def test_empty_diff_is_explicit_not_silent() -> None:
    assert sel()["mode"] == "empty"


def test_unknown_suite_in_rules_is_an_error() -> None:
    bad = {**RULES, "critical": ["does-not-exist"]}
    with pytest.raises(ValueError):
        ci_select.select(["apps/status/a.ts"], bad, SUITES)


def test_regression_lane_suites_never_selected_for_pr() -> None:
    assert not (set(sel("scripts/x.py")["suites"]) & {"root", "backend", "datalake-backend"})


def test_workers_hold_every_selected_suite() -> None:
    r = sel("apps/status/src/a.ts")
    ws = ci_select.workers(r, SUITES)
    assert all(w["suite_ids"] for w in ws)
    assert {sid for w in ws for sid in w["suite_ids"]} == set(r["suites"])


def _git(cwd: Path, *a: str) -> None:
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)


def test_rename_and_delete_contribute_old_and_new_paths(tmp_path: Path, monkeypatch) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@t")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "old.py").write_text("print('x')\n" * 20)
    (tmp_path / "gone.py").write_text("y=1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    _git(tmp_path, "checkout", "-qb", "feat")
    _git(tmp_path, "mv", "old.py", "new.py")
    _git(tmp_path, "rm", "-q", "gone.py")
    _git(tmp_path, "commit", "-qm", "change")
    monkeypatch.setattr(ci_select, "ROOT", tmp_path)
    assert ci_select.changed_paths("main", "feat") == ["gone.py", "new.py", "old.py"]


def test_workers_shard_long_groups_and_install_what_every_suite_needs() -> None:
    r = sel("scripts/x.py")  # broad-safe: every PR-lane suite
    ws = ci_select.workers(r, SUITES)
    ids = [sid for w in ws for sid in w["suite_ids"]]
    assert sorted(ids) == sorted(set(ids)) == sorted(r["suites"])  # no loss, no duplicates
    assert len({w["id"] for w in ws}) == len(ws)
    for w in ws:
        for s in w["suite_ids"]:
            assert profile_covers(PROFILES[w["dependency_profile"]], PROFILES[SUITES[s]["dependency_profile"]]), (w["id"], s)
    backend = [w for w in ws if w["dependency_profile"] == "python-backend"]
    assert len(backend) > 1, "17 backend suites must not run serially in one worker"
    for w in backend:
        total = sum(SUITES[s]["expected_runtime_seconds"] for s in w["suite_ids"])
        assert total <= ci_select.SHARD_TARGET_SECONDS + max(
            SUITES[s]["expected_runtime_seconds"] for s in w["suite_ids"]
        )


def test_a_group_too_short_for_its_own_setup_joins_a_worker_that_covers_it() -> None:
    ws = ci_select.workers(sel("scripts/x.py"), SUITES)
    where = {s: w["id"] for w in ws for s in w["suite_ids"]}
    assert where["compliance"] == where["agent-layer"] == where["root-unit-platform"]
    assert where["ml"] == "python-ml"  # long enough for its own setup
    # Nothing selected covers it: it keeps a worker of its own profile.
    (alone,) = ci_select.workers({"suites": {"compliance": []}}, SUITES)
    assert (alone["id"], alone["python_extra"]) == ("python-security", "security,dev")


def test_a_profile_covers_only_what_it_installs() -> None:
    covers = {(w, s) for w in PROFILES for s in PROFILES if profile_covers(PROFILES[w], PROFILES[s])}
    assert {("python-all", p) for p in ("python-ml", "python-agent", "python-security", "ci-control")} <= covers
    assert ("node-sdk", "node-frontend") in covers
    assert not covers & {("python-backend", "python-ml"), ("python-backend", "python-agent"),
                         ("python-all", "node-frontend"), ("node-frontend", "python-backend"),
                         ("python-backend", "docker-backend"), ("ci-control", "python-security")}
    # `all` is not every extra: a worker without Celery would skip the worker tests.
    bare_all = {**PROFILES["python-all"], "python_extra": "all"}
    assert not profile_covers(bare_all, PROFILES["python-agent"])
    assert profile_covers(bare_all, PROFILES["python-ml"])


def test_kyber_change_selects_e2e_check_but_not_aether_typecheck() -> None:
    ids = [c["id"] for c in sel("apps/kyber-web/src/a.tsx")["checks"]]
    assert "kyber-web-e2e" in ids and "aether-web-typecheck" not in ids


def test_broad_safe_selects_every_check() -> None:
    ids = {c["id"] for c in sel("scripts/x.py")["checks"]}
    assert ids == {c["id"] for c in RULES["checks"]} - CONTAINED_CHECKS


def test_only_the_solidity_jobs_are_self_contained() -> None:
    assert (CONTAINED_SUITES, CONTAINED_CHECKS) == ({"smart-contracts"}, {"contracts-slither"})


@pytest.mark.parametrize("path", ["packages/contracts/smart-contracts/contracts/AnalyticsRewards.sol",
                                  "packages/contracts/smart-contracts/package-lock.json",
                                  ".github/workflows/ci.yml", "config/ci/ownership.yaml", "scripts/ci_select.py",
                                  "config/test_suites.yaml", "config/dependency_profiles.yaml"])
def test_a_self_contained_job_runs_when_an_input_changes(path: str) -> None:
    r = sel("scripts/x.py", path)
    assert PR <= set(r["suites"])
    assert {c["id"] for c in r["checks"]} == {c["id"] for c in RULES["checks"]}


def test_a_left_out_self_contained_job_is_reported() -> None:
    assert any("smart-contracts" in x and "no input changed" in x for x in sel("scripts/x.py")["reasons"])


def test_the_solidity_tree_imports_nothing_from_outside_itself() -> None:
    """What makes leaving its jobs out safe. If this fails, list the new input in ownership.yaml."""
    tree = ci_select.ROOT / "packages/contracts/smart-contracts"
    package = json.loads((ci_select.ROOT / "package.json").read_text(encoding="utf-8"))
    assert str(tree.relative_to(ci_select.ROOT)) not in package["workspaces"]
    assert (tree / "package-lock.json").is_file()
    manifest = json.loads((tree / "package.json").read_text(encoding="utf-8"))
    for group in ("dependencies", "devDependencies"):
        for version in manifest.get(group, {}).values():
            assert not version.startswith(("file:", "link:", "workspace:", "..")), version
    for source in tree.rglob("*"):
        if not source.is_file() or source.suffix not in {".js", ".sol"} or "node_modules" in source.parts:
            continue
        for target in re.findall(r"""(?:require\(|from |import )\s*['"](\.[^'"]+)['"]""", source.read_text(encoding="utf-8")):
            assert (source.parent / target).resolve().is_relative_to(tree), f"{source}: {target}"


def test_docs_only_selects_only_always_on_checks() -> None:
    always = {c["id"] for c in RULES["checks"] if c.get("always")}
    assert {c["id"] for c in sel("README.md")["checks"]} == always


def test_malformed_check_rule_is_an_error() -> None:
    bad = {**RULES, "checks": [{"id": "x", "include": ["a/**"]}]}  # no `run`
    with pytest.raises(ValueError):
        ci_select.select(["a/b.ts"], bad, SUITES)


def test_identity_change_selects_python_backed_identity_check() -> None:
    r = sel("services/api/identity/identity/routes.py")
    chk = {c["id"]: c for c in r["checks"]}
    assert "identity-continuity" in chk
    assert chk["identity-continuity"]["node"] is False
    assert chk["identity-continuity"]["python_extra"] == "dev,backend"
    assert "backend-identity" in r["suites"]  # the suite and the check both run


def test_provider_identity_evidence_tests_trigger_the_check() -> None:
    ids = [c["id"] for c in sel("services/api/tests/providers/test_identity_evidence.py")["checks"]]
    assert "identity-continuity" in ids


def test_node_checks_still_default_to_node() -> None:
    c = {c["id"]: c for c in sel("apps/kyber-web/src/a.tsx")["checks"]}["kyber-web-e2e"]
    assert c["node"] is True and c["python_extra"] is None


def test_no_check_command_mixes_pytest_conftest_trees() -> None:
    """services/api/tests and tests/ conftest files cannot share one pytest session."""
    for check in RULES["checks"]:
        for cmd in check["run"]:
            if "pytest" not in cmd:
                continue
            roots = {a.split("/")[0] + ("/" + a.split("/")[1] if a.startswith("services/") else "")
                     for a in cmd.split() if a.startswith(("tests/", "services/"))}
            assert len(roots) <= 1, f"{check['id']}: one pytest call spans {sorted(roots)}"


def test_proof_package_change_selects_pnpm_check() -> None:
    c = {c["id"]: c for c in sel("tests/e2e/proof/packages/reporting/src/markdown.ts")["checks"]}
    assert c["functionality-proof"]["pnpm"] is True
    assert c["functionality-proof"]["node"] is False
    assert any("proof-reporting" in cmd and "run test" in cmd for cmd in c["functionality-proof"]["run"])
    assert sel("apps/kyber-web/src/a.tsx")["checks"][0]["pnpm"] is False


def test_control_gates_run_on_docs_only_changes() -> None:
    r = sel("docs/operations/CICD.md")
    assert r["mode"] == "docs-only"
    assert "control-gates" in [c["id"] for c in r["checks"]]
    assert "build-selected" not in [c["id"] for c in r["checks"]]


def test_control_gates_skip_empty_selection() -> None:
    assert ci_select.select([], RULES, SUITES)["checks"] == []


def test_build_selected_needs_history_and_python() -> None:
    c = {c["id"]: c for c in sel("services/api/main.py")["checks"]}
    assert c["build-selected"]["base"] is True and c["build-selected"]["python"] is True
    assert c["control-gates"]["node"] is False and c["control-gates"]["python"] is True


def test_backend_changes_run_the_suites_that_guard_agent_attribution() -> None:
    r = sel("services/api/actions/agent_attribution/timeline.py")
    assert {
        "agent-correlation-journeys", "backend-unit", "experience360-journeys", "root-baseline-contracts",
    } <= set(r["suites"])


def test_split_suites_cover_every_part_once_on_different_workers() -> None:
    r = sel("scripts/x.py")
    split = RULES["shards"]
    ws = ci_select.workers(r, SUITES, split=split)
    assert {sid for w in ws for sid in w["suite_ids"]} == set(r["suites"])
    for sid, count in split.items():
        owners = [w for w in ws if sid in w["suite_ids"]]
        assert sorted(w["shards"][sid] for w in owners) == [f"{n}/{count}" for n in range(1, count + 1)]
        assert all(w["suite_ids"].count(sid) == 1 for w in owners)
    whole = [sid for w in ws for sid in w["suite_ids"] if sid not in split]
    assert len(whole) == len(set(whole))
    assert all(set(w["shards"]) <= set(split) for w in ws)


def test_the_longest_worker_is_queued_first() -> None:
    ws = ci_select.workers(sel("scripts/x.py"), SUITES, split=RULES["shards"])
    seconds = [w["expected_seconds"] for w in ws]
    assert seconds == sorted(seconds, reverse=True)


def test_a_bad_shard_rule_is_an_error() -> None:
    for shards in ({"no-such-suite": 2}, {"backend-unit": 1}, {"backend-unit": "2"}):
        with pytest.raises(ValueError):
            ci_select.select(["scripts/x.py"], {**RULES, "shards": shards}, SUITES)


def test_every_split_suite_has_a_runner_that_can_be_split() -> None:
    from scripts import suite_worker

    for sid in RULES["shards"]:
        command = list(SUITES[sid]["runner"])
        assert suite_worker._shard_command(command, None) == command
        assert suite_worker._shard_command(command, "1/2")[-1].endswith("1/2")
    with pytest.raises(ValueError, match="cannot be sharded"):
        suite_worker._shard_command(["python", "-m", "pytest", "x"], "1/2")


def test_shards_partition_the_files() -> None:
    from scripts.run_pytest_files import select_shard

    files = [Path(f"test_{n}.py") for n in range(11)]
    shards = [select_shard(files, f"{n}/3") for n in (1, 2, 3)]
    assert sorted(f for shard in shards for f in shard) == sorted(files)
    assert max(map(len, shards)) - min(map(len, shards)) <= 1
    for bad in ("0/3", "4/3", "x"):
        with pytest.raises(ValueError):
            select_shard(files, bad)
