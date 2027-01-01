from __future__ import annotations

import scripts.verification_disposition as disposition_module
from scripts.verification_disposition import CommandResult, build_disposition


def _ids(result: dict) -> set[str]:
    return {check["check_id"] for check in result["checks"]}


def test_frontend_change_has_one_planned_disposition_and_scoped_builds() -> None:
    result = build_disposition(["apps/aether-web/src/pages/profile.tsx"])

    assert result["authority"] == "verification"
    assert result["blocking"] is True
    assert result["status"] == "PLANNED"
    assert {"ci_control_toolchain", "repository_metadata", "test_inventory", "delivery_metadata"} <= _ids(result)
    assert "frontend-aether" in _ids(result)
    assert "backend" not in _ids(result)
    assert result["build_selection"]["packages"] == ["shared"]
    assert result["build_selection"]["applications"] == ["aether"]
    assert result["build_selection"]["workspaces"] == [
        "packages/shared",
        "packages/ui/brand",
        "packages/sdk/web",
        "packages/ui/core",
        "apps/aether-web",
    ]
    assert result["build_selection"]["backend_image"] is False
    assert result["build_selection"]["sdk"] == {
        "ios": False,
        "android": False,
        "js": False,
    }


def test_package_workspace_change_selects_its_build_and_dependencies() -> None:
    result = build_disposition(["packages/sdk/server/src/index.ts"])

    assert result["build_selection"]["workspaces"] == [
        "packages/shared",
        "packages/sdk/server",
    ]


def test_brand_mark_change_rebuilds_the_unified_site() -> None:
    result = build_disposition(["packages/ui/brand/src/identity/marks/logo-olympus-arch.svg"])

    assert "site" in result["build_selection"]["applications"]
    assert "apps/public-site" in result["build_selection"]["workspaces"]


def test_global_node_dependency_change_selects_every_buildable_workspace() -> None:
    result = build_disposition(["package-lock.json"])

    buildable = {
        "packages/shared",
        "packages/sdk/web",
        "packages/sdk/server",
        "packages/sdk/react-native",
        "packages/sdk/mobile-core",
        "apps/aether-web",
        "apps/kyber-web",
        "apps/docs",
        "apps/demo",
        "apps/marketing-olympus",
        "apps/marketing-aether",
    }
    assert buildable <= set(result["build_selection"]["workspaces"])


def test_registry_change_skips_release_only_quarantined_suite() -> None:
    result = build_disposition(["config/test_suites.yaml"])

    assert "datalake-backend" not in result["suites"]["planned_ids"]
    assert {
        row["suite"] for row in result["suites"]["skipped"]
    } >= {"datalake-backend"}


def test_advisory_suite_is_non_blocking_in_disposition() -> None:
    result = build_disposition(["apps/docs/src/main.tsx"])

    advisory = [check for check in result["checks"] if check["check_id"] == "frontend-docs"]
    assert advisory and advisory[0]["blocking"] is False
    assert result["status"] == "PLANNED"


def test_advisory_failure_does_not_fail_blocking_disposition(monkeypatch) -> None:
    def advisory_failure(checks, *, execute):
        return [
            CommandResult(
                check_id="frontend-docs",
                lane="pr",
                command=("advisory-doc-check",),
                status="FAILED",
                returncode=1,
                duration_seconds=0.1,
                output="informational failure",
                blocking=False,
                release_class="advisory",
            )
        ]

    monkeypatch.setattr(disposition_module, "_run_parallel", advisory_failure)
    result = build_disposition(["apps/docs/src/main.tsx"], execute=True)

    assert result["status"] == "PASS"
    assert result["advisory_failures"][0]["check_id"] == "frontend-docs"


def test_backend_change_selects_backend_build_without_unrelated_apps() -> None:
    result = build_disposition(["services/api/identity/profile/routes.py"])

    assert result["impact"]["selected_lane"] == "pr"
    assert "backend-profile360" in _ids(result)
    assert "backend" not in _ids(result)
    assert result["build_selection"]["backend_image"] is True
    assert result["build_selection"]["applications"] == []
    assert result["build_selection"]["sdk"] == {
        "ios": False,
        "android": False,
        "js": False,
    }


def test_unresolved_executable_change_blocks_pr_only_disposition(monkeypatch) -> None:
    import scripts.lib.impact_graph as impact_module

    monkeypatch.setattr(impact_module, "_path_exists", lambda path: path == "new-runtime-surface/worker.py")
    result = build_disposition(["new-runtime-surface/worker.py"])

    assert result["status"] == "BLOCKED"
    assert result["unresolved_paths"] == ["new-runtime-surface/worker.py"]
    assert result["impact"]["risk"] == "R3"


def test_ci_architecture_change_runs_universal_controls_and_escalates() -> None:
    result = build_disposition([".github/workflows/repo-consistency.yml"])

    assert result["status"] == "PLANNED"
    assert result["impact"]["risk"] == "R3"
    assert result["impact"]["selected_lane"] == "integration"
    assert "workflow_authority" in _ids(result)


def test_risk_comes_from_selected_lane_policy() -> None:
    result = build_disposition([".github/workflows/repo-consistency.yml"])
    assert result["impact"]["selected_lane"] == "integration"
    assert result["impact"]["risk"] == "R3"


def test_failed_check_is_named_last_on_stderr_and_stdout_stays_json(
    monkeypatch, capsys, tmp_path
) -> None:
    import json

    def one_failure(checks, *, execute):
        return [
            CommandResult(
                check_id="backend-unit",
                lane="pr",
                command=("pytest", "services/api/tests"),
                status="FAILED",
                returncode=1,
                duration_seconds=0.2,
                output="\n".join(f"noise {i}" for i in range(400)) + "\nFAILED test_x.py::test_y",
            )
        ]

    monkeypatch.setattr(disposition_module, "_run_parallel", one_failure)
    output = tmp_path / "disposition.json"
    code = disposition_module.main(
        ["--changed-file", "services/api/main.py", "--execute", "--output", str(output)]
    )
    captured = capsys.readouterr()

    assert code == 1
    assert json.loads(captured.out)["status"] == "FAILED"
    summary = captured.err.strip().splitlines()
    assert summary[0] == "verification disposition: FAILED"
    assert any("blocking failure: backend-unit [FAILED, exit 1] pytest" in line for line in summary)
    # The failing assertion survives a `| tail -20` of the combined stream.
    assert any("FAILED test_x.py::test_y" in line for line in summary[-20:])
    assert summary[-1] == f"  full evidence: {output}"


def test_summary_reports_blocked_reason_without_checks() -> None:
    text = disposition_module.render_summary({"status": "BLOCKED", "reason": "unresolved path"})
    assert text == "verification disposition: BLOCKED\n  reason: unresolved path\n"


def test_validators_overlap_and_suites_run_alone_afterwards(monkeypatch) -> None:
    import threading
    import time

    from scripts.verification_disposition import PlannedCheck

    monkeypatch.setattr(disposition_module.os, "cpu_count", lambda: 4)
    lock = threading.Lock()
    both_running = threading.Barrier(2, timeout=10)
    running: set[str] = set()
    beside: dict[str, set[str]] = {}
    order: list[str] = []

    def fake_run_one(check, *, execute):
        with lock:
            running.add(check.check_id)
            beside[check.check_id] = set(running)
            order.append(check.check_id)
        if check.validator:
            both_running.wait()  # passes only if two validators are in flight together
        else:
            time.sleep(0.02)
        with lock:
            running.discard(check.check_id)
        return CommandResult(check.check_id, check.lane, check.command, "PASS", 0, 0.0, "")

    monkeypatch.setattr(disposition_module, "_run_one", fake_run_one)
    checks = [
        PlannedCheck("a_suite", ("pytest",), 60, "pr"),
        PlannedCheck("m_validator", ("python", "x.py"), 60, "fast", validator=True),
        PlannedCheck("n_validator", ("python", "y.py"), 60, "fast", validator=True),
        PlannedCheck("z_suite", ("pytest",), 60, "pr"),
    ]
    results = disposition_module._run_parallel(checks, execute=True)

    assert [r.check_id for r in results] == ["a_suite", "m_validator", "n_validator", "z_suite"]
    assert set(order[:2]) == {"m_validator", "n_validator"}
    assert beside["a_suite"] == {"a_suite"} and beside["z_suite"] == {"z_suite"}


def test_only_python_router_checks_are_planned_as_validators() -> None:
    from scripts.lib.test_suites import load_suites
    from scripts.lib.verification_router import load_router_registry
    from scripts.verification_disposition import ROOT, _planned_checks

    router = load_router_registry(ROOT / "config/verification_router.yaml")
    suites = {suite.id: suite for suite in load_suites(ROOT / "config/test_suites.yaml")}
    planned, _ = _planned_checks(router, suites, router.checks, "release")
    validators = {check.check_id for check in planned if check.validator}

    assert {"settings_flags", "backend_reachability", "secret_scan"} <= validators
    assert not validators & (set(suites) | {"docs", "integration", "regression", "release"})


def test_a_validator_that_times_out_beside_others_is_judged_alone(monkeypatch) -> None:
    from scripts.verification_disposition import PlannedCheck

    monkeypatch.setattr(disposition_module.os, "cpu_count", lambda: 4)
    calls: list[str] = []

    def fake_run_one(check, *, execute):
        calls.append(check.check_id)
        slow = check.check_id == "hangs" or (check.check_id == "crowded" and calls.count("crowded") == 1)
        return CommandResult(check.check_id, check.lane, check.command, "TIMEOUT" if slow else "PASS", 124 if slow else 0, 0.0, "")

    monkeypatch.setattr(disposition_module, "_run_one", fake_run_one)
    names = ("crowded", "hangs", "quick")
    checks = [PlannedCheck(name, ("python", "x.py"), 60, "fast", validator=True) for name in names]
    results = disposition_module._run_parallel(checks, execute=True)

    assert {r.check_id: r.status for r in results} == {"crowded": "PASS", "hangs": "TIMEOUT", "quick": "PASS"}
    assert calls[3:] == ["crowded", "hangs"]
