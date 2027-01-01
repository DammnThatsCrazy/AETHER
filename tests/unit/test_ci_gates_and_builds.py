"""CI V2 control gates and selected-build wrapper."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import ci_build_selected, ci_control_gates
from scripts.lib.verification_router import load_router_registry

ROOT = Path(__file__).resolve().parents[2]


def test_control_gates_cover_the_legacy_universal_fast_set() -> None:
    registry = load_router_registry(ROOT / "config/verification_router.yaml")
    ids = ci_control_gates.gate_ids(registry)
    assert set(registry.lanes["fast"]) <= set(ids)
    assert "contracts" in ids
    assert len(ids) == len(set(ids))


def test_control_gates_fail_closed_on_an_unknown_gate() -> None:
    registry = load_router_registry(ROOT / "config/verification_router.yaml")

    class Stub:
        lanes = {"fast": ["not_a_registered_check"]}
        checks = registry.checks

    with pytest.raises(ValueError, match="not_a_registered_check"):
        ci_control_gates.gate_ids(Stub())


def test_build_selection_is_empty_for_a_docs_only_diff(tmp_path: Path) -> None:
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
    sel = ci_build_selected.selection(out.stdout.strip())  # no diff against HEAD
    assert not sel.get("workspaces") and not sel.get("backend_image")


def test_build_selected_dry_run_prints_the_selection(capsys: pytest.CaptureFixture[str]) -> None:
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
    assert ci_build_selected.main(["--base", head.stdout.strip(), "--dry-run"]) == 0
    assert "backend_image: False" in capsys.readouterr().out


def test_build_selected_blocks_when_the_plan_is_not_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    class Proc:
        stderr = "boom"

    def fake_run(cmd, **kw):  # writes a BLOCKED plan
        Path(cmd[cmd.index("--output") + 1]).write_text(json.dumps({"status": "BLOCKED", "reason": "x"}))
        return Proc()

    monkeypatch.setattr(ci_build_selected.subprocess, "run", fake_run)
    with pytest.raises(SystemExit, match="BLOCKED"):
        ci_build_selected.selection("HEAD")


def test_build_graph_follows_dependencies_through_packages_without_a_build() -> None:
    # aether-web -> packages/ui/core (no build script) -> packages/shared
    graph = ci_build_selected.build_graph(["packages/shared", "packages/sdk/web", "apps/aether-web", "apps/docs"])
    assert graph["packages/shared"] == set()
    assert graph["packages/sdk/web"] == {"packages/shared"}
    assert graph["apps/aether-web"] == {"packages/shared", "packages/sdk/web"}
    assert graph["apps/docs"] == set()


def _script(body: str) -> list[str]:
    return [sys.executable, "-c", body]


def test_parallel_builds_wait_for_what_they_need(tmp_path: Path) -> None:
    built = tmp_path / "shared"
    ci_build_selected.run_parallel(
        {"app": _script(f"open({str(built)!r})"),
         "shared": _script(f"import time; time.sleep(0.3); open({str(built)!r}, 'w')")},
        {"app": {"shared"}}, limit=4)


def test_a_failed_build_fails_the_check_and_skips_its_dependents(tmp_path: Path) -> None:
    ran = tmp_path / "app"
    with pytest.raises(SystemExit, match="selected builds failed: shared"):
        ci_build_selected.run_parallel(
            {"shared": _script("raise SystemExit(3)"), "app": _script(f"open({str(ran)!r}, 'w')")},
            {"app": {"shared"}}, limit=4)
    assert not ran.exists()


def test_a_failed_build_stops_independent_builds_that_wait_for_a_slot(tmp_path: Path) -> None:
    ran = tmp_path / "third"
    with pytest.raises(SystemExit, match="selected builds failed: first"):
        ci_build_selected.run_parallel(
            {"first": _script("raise SystemExit(3)"), "second": _script("import time; time.sleep(1)"),
             "third": _script(f"open({str(ran)!r}, 'w')")}, {}, limit=2)
    assert not ran.exists()


def test_a_build_cycle_is_an_error() -> None:
    with pytest.raises(SystemExit, match="cycle"):
        ci_build_selected.run_parallel({"a": _script(""), "b": _script("")}, {"a": {"b"}, "b": {"a"}}, limit=2)


def test_the_longest_chain_of_builds_starts_first() -> None:
    needs = {"small": set(), "shared": set(), "sdk": {"shared"}, "app": {"shared", "sdk"}, "site": set()}
    cost = {"small": 1, "shared": 1, "sdk": 5, "app": 40, "site": 30}
    assert ci_build_selected.longest_chain_first(needs, cost) == ["shared", "sdk", "app", "site", "small"]


def _gate_registry(**commands: str):
    checks = {name: SimpleNamespace(command=("python", "-c", code), runtime_budget_seconds=2) for name, code in commands.items()}
    return SimpleNamespace(lanes={"fast": list(commands)}, checks=checks)


def test_control_gates_report_in_order_and_fail_on_any_failure_or_timeout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry = _gate_registry(
        slow_ok="import time; time.sleep(0.3)",
        broken="print('why it broke'); raise SystemExit(3)",
        hangs="import time; time.sleep(60)",
        quick_ok="pass",
    )
    monkeypatch.setattr(ci_control_gates, "load_router_registry", lambda _: registry)
    monkeypatch.setattr(ci_control_gates, "EXTRA_GATES", ())

    assert ci_control_gates.main([]) == 1
    captured = capsys.readouterr()
    verdicts = [line.split(" (")[0] for line in captured.out.splitlines() if line.startswith(("PASS", "FAIL"))]
    assert verdicts == ["PASS slow_ok", "FAIL broken", "FAIL hangs", "PASS quick_ok"]
    assert "why it broke" in captured.out
    assert "control gates failed: broken, hangs" in captured.err


@pytest.mark.parametrize("alone_code", [0, 124])
def test_a_gate_that_times_out_beside_others_is_judged_alone(monkeypatch, capsys, alone_code) -> None:
    ids = ["first", "slow", "last"]
    calls: list[str] = []

    def fake_run(check):
        calls.append(check)
        if check == "slow":
            return (124 if calls.count("slow") == 1 else alone_code), "slow output", 20.0
        return 0, "", 0.1

    monkeypatch.setattr(ci_control_gates.os, "cpu_count", lambda: 4)
    monkeypatch.setattr(ci_control_gates, "gate_ids", lambda registry: ids)
    monkeypatch.setattr(ci_control_gates, "load_router_registry", lambda path: SimpleNamespace(checks={i: i for i in ids}))
    monkeypatch.setattr(ci_control_gates, "run_gate", fake_run)

    assert ci_control_gates.main([]) == (1 if alone_code else 0)
    assert calls[-1] == "slow" and len(calls) == 4  # only the timeout ran again, after the rest
    assert f"{'FAIL' if alone_code else 'PASS'} slow (20.0s, alone after timing out" in capsys.readouterr().out
