"""Each switch of the agent program turns on what it says and nothing else, and off again (WO-03)."""
from __future__ import annotations

import copy
import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from config.settings import settings

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_agent_switches import check, load  # noqa: E402

SWITCHES, PROFILES = load()


def _set(monkeypatch, name, on):
    section, attribute = SWITCHES[name]["setting"].split(".")
    value = (("owner/model",) if on else ()) if isinstance(SWITCHES[name]["default"], list) else on
    monkeypatch.setattr(settings, section, dataclasses.replace(getattr(settings, section), **{attribute: value}))


def _paths(monkeypatch, on):
    import main

    for name in SWITCHES:
        _set(monkeypatch, name, name in on)
    paths, stack = set(), list(main.create_app().routes)
    while stack:
        route = stack.pop()
        paths.add(getattr(route, "path", None) or "")
        stack.extend(getattr(getattr(route, "original_router", None), "routes", []))
    return paths


ROUTED = [name for name, row in SWITCHES.items() if "routes" in row["makes"]]


@pytest.fixture(scope="module")
def everything():
    with pytest.MonkeyPatch.context() as patch:
        return _paths(patch, set(SWITCHES))


@pytest.mark.parametrize("name", ROUTED)
def test_a_switch_brings_its_routes_and_only_what_needs_it_goes_with_it(monkeypatch, everything, name):
    prefix = SWITCHES[name]["makes"]["routes"]
    assert any(path.startswith(prefix) for path in everything)
    dependents = {name} | {other for other, row in SWITCHES.items() if name in (row.get("needs") or [])}
    left = _paths(monkeypatch, set(SWITCHES) - dependents)
    assert not any(path.startswith(prefix) and not _belongs_elsewhere(path, dependents) for path in left)
    for other in set(ROUTED) - dependents:
        assert any(path.startswith(SWITCHES[other]["makes"]["routes"]) for path in left), other


def _belongs_elsewhere(path, gone):
    return any(path.startswith(SWITCHES[other]["makes"]["routes"]) for other in set(ROUTED) - gone)


@pytest.mark.parametrize("name", [n for n, row in SWITCHES.items() if "worker" in row["makes"]])
def test_a_switch_starts_and_stops_its_worker(monkeypatch, name):
    from workers.runtime.specs import build_worker_specs

    [spec] = [s for s in build_worker_specs(registry=None, settings=settings) if s.name == SWITCHES[name]["makes"]["worker"]]
    for on in (True, False):
        _set(monkeypatch, name, on)
        assert spec.enabled() is on


def test_each_default_is_what_a_process_without_settings_gets():
    env = {k: v for k, v in os.environ.items() if k not in SWITCHES}
    said = subprocess.run([sys.executable, "-c", (
        "from config.settings import settings as s; import functools, json, sys;"
        "print(json.dumps([functools.reduce(getattr, p.split('.'), s) for p in sys.argv[1:]]))"),
        *(row["setting"] for row in SWITCHES.values())],
        env=env, cwd=ROOT / "services/api", capture_output=True, text=True, check=True).stdout
    assert json.loads(said.splitlines()[-1]) == [row["default"] for row in SWITCHES.values()]


def test_the_committed_map_and_profiles_are_consistent():
    assert check(SWITCHES, settings, PROFILES) == []


@pytest.mark.parametrize("change, said", [
    (lambda s, p: p["production"].add("CHOICE360_ENABLED"), "production: CHOICE360_ENABLED is for development only"),
    (lambda s, p: p["staging"].discard("AGENTIC_OBSERVABILITY_ENABLED"), "so it does nothing"),
    (lambda s, p: p["production"].update(s), "is for development only"),                       # everything on
    (lambda s, p: s["CHOICE360_ENABLED"].update(setting="choice360.gone"), "does not exist"),
    (lambda s, p: s["AGENT_CITY_ENABLED"].update(needs=["NOBODY"]), "needs unknown switch NOBODY"),
    (lambda s, p: s["CHOICE360_ENABLED"].pop("owner"), "says no owner"),
    (lambda s, p: s["CHOICE360_ALERT_EMAILS_ENABLED"].pop("test"), "needs an existing test file")])
def test_a_setting_that_is_unknown_or_cannot_work_is_refused(change, said):
    switches, profiles = copy.deepcopy(SWITCHES), copy.deepcopy(PROFILES)
    change(switches, profiles)
    assert any(said in error for error in check(switches, settings, profiles))
