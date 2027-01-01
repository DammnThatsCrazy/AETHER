"""PC-11: the lockfile SBOM is complete, deterministic and refuses unpinned packages."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("build_sbom", ROOT / "scripts/security/build_sbom.py")
sbom = importlib.util.module_from_spec(_spec)
sys.modules["build_sbom"] = sbom
_spec.loader.exec_module(sbom)

_SHA = "sha512-" + "A" * 86 + "=="


def _npm(**packages):
    return {"packages": {"": {"name": "root"}, "apps/web": {"version": "1.0.0"}, **packages}}


def test_components_carry_purl_hash_and_scope():
    lock = _npm(**{
        "node_modules/@scope/pkg": {"version": "1.2.3", "integrity": _SHA},
        "node_modules/left-pad": {"version": "1.0.0", "integrity": _SHA, "dev": True},
        "node_modules/ws-link": {"link": True},
    })
    bom, errors = sbom.build(lock, None, "d")
    assert errors == []
    by_name = {c["name"]: c for c in bom["components"]}
    assert set(by_name) == {"@scope/pkg", "left-pad"}
    assert by_name["@scope/pkg"]["purl"] == "pkg:npm/%40scope/pkg@1.2.3"
    assert by_name["@scope/pkg"]["scope"] == "required"
    assert by_name["left-pad"]["scope"] == "optional"
    assert by_name["left-pad"]["hashes"][0]["alg"] == "SHA-512"


def test_a_package_without_an_integrity_hash_fails():
    bom, errors = sbom.build(_npm(**{"node_modules/x": {"version": "1.0.0"}}), None, "d")
    assert bom is None and "node_modules/x" in errors[0]
    bom, errors = sbom.build(None, {"packages": {"y@2.0.0": {"resolution": {}}}}, "d")
    assert bom is None and "y@2.0.0" in errors[0]


def test_the_two_lockfiles_are_merged_and_must_agree():
    pnpm = {"packages": {"left-pad@1.0.0": {"resolution": {"integrity": _SHA}},
                         "@a/b@3.0.0(react@18.0.0)": {"resolution": {"integrity": _SHA}}}}
    bom, _ = sbom.build(_npm(**{"node_modules/left-pad": {"version": "1.0.0", "integrity": _SHA}}), pnpm, "d")
    by_name = {c["name"]: c for c in bom["components"]}
    assert by_name["@a/b"]["version"] == "3.0.0" and "scope" not in by_name["@a/b"]
    assert [p["value"] for p in by_name["left-pad"]["properties"]] == ["package-lock.json", "pnpm-lock.yaml"]
    other = {"packages": {"left-pad@1.0.0": {"resolution": {"integrity": "sha512-" + "B" * 86 + "=="}}}}
    _, errors = sbom.build(_npm(**{"node_modules/left-pad": {"version": "1.0.0", "integrity": _SHA}}), other, "d")
    assert errors and "different integrity" in errors[0]


def test_the_repository_sbom_is_deterministic(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert sbom.main(["--output", str(a)]) == 0
    assert sbom.main(["--output", str(b)]) == 0
    assert a.read_bytes() == b.read_bytes()
    doc = json.loads(a.read_text())
    assert doc["bomFormat"] == "CycloneDX" and doc["components"]
