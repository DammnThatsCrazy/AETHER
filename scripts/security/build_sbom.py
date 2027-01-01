#!/usr/bin/env python3
"""Build a CycloneDX SBOM of the JavaScript dependencies from the lockfiles (PC-11).

Reads package-lock.json and pnpm-lock.yaml and writes one CycloneDX 1.5 JSON
document listing every locked third-party package with its version, package URL
and SHA-512 hash. It runs on every pull request that changes a lockfile, so the
inventory is produced before merge rather than only at release.

The output is deterministic: the same lockfiles give the same bytes (no clock,
no random serial number), so a diff of two SBOMs shows a dependency change.

It fails, and writes nothing, when a locked package has no integrity hash: a
package whose contents the lockfile does not pin cannot be accounted for.

The Python SBOM is still `make sbom` (cyclonedx_py over the installed
environment) in the release gate; this covers the lockfile side without an
install or network access.

    python scripts/security/build_sbom.py [--output sbom-js.cdx.json]
    python scripts/security/build_sbom.py --check   # build and validate, write nothing
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import uuid
from pathlib import Path
from urllib.parse import quote

import yaml

ROOT = Path(__file__).resolve().parents[2]
NPM_LOCK = "package-lock.json"
PNPM_LOCK = "pnpm-lock.yaml"
_NAMESPACE = uuid.UUID("6f1c7c39-0c2e-4d0e-9a4b-2f3b5d7e8a10")


def _sha512_hex(integrity: str) -> str | None:
    for part in integrity.split():
        algo, _, digest = part.partition("-")
        if algo == "sha512":
            return base64.b64decode(digest).hex()
    return None


def _purl(name: str, version: str) -> str:
    if name.startswith("@"):
        scope, _, bare = name[1:].partition("/")
        return f"pkg:npm/{quote('@' + scope, safe='')}/{quote(bare, safe='')}@{quote(version, safe='')}"
    return f"pkg:npm/{quote(name, safe='')}@{quote(version, safe='')}"


def _npm_packages(lock: dict, errors: list[str]) -> dict[tuple[str, str], dict]:
    found: dict[tuple[str, str], dict] = {}
    for path, meta in (lock.get("packages") or {}).items():
        if "node_modules/" not in path or meta.get("link"):
            continue  # the root and the workspaces are this repository, not dependencies
        name = meta.get("name") or path.rsplit("node_modules/", 1)[1]
        version = meta.get("version")
        integrity = meta.get("integrity")
        if not version or not integrity:
            errors.append(f"{NPM_LOCK}: {path} has no {'version' if not version else 'integrity hash'}")
            continue
        entry = found.setdefault((name, version), {"integrity": integrity, "dev_only": True})
        entry["dev_only"] = entry["dev_only"] and bool(meta.get("dev"))
    return found


def _pnpm_key(key: str) -> tuple[str, str]:
    key = key.split("(", 1)[0]  # peer-dependency suffix
    at = key.rfind("@")
    return key[:at], key[at + 1:]


def _pnpm_packages(lock: dict, errors: list[str]) -> dict[tuple[str, str], dict]:
    found: dict[tuple[str, str], dict] = {}
    for key, meta in (lock.get("packages") or {}).items():
        name, version = _pnpm_key(str(key))
        integrity = (meta.get("resolution") or {}).get("integrity")
        if not integrity:
            errors.append(f"{PNPM_LOCK}: {key} has no integrity hash")
            continue
        # pnpm's package list does not say whether a package is dev-only.
        found.setdefault((name, version), {"integrity": integrity, "dev_only": None})
    return found


def build(npm_lock: dict | None, pnpm_lock: dict | None, digest: str) -> tuple[dict | None, list[str]]:
    errors: list[str] = []
    packages: dict[tuple[str, str], dict] = {}
    sources: dict[tuple[str, str], set[str]] = {}
    for label, lock, reader in ((NPM_LOCK, npm_lock, _npm_packages), (PNPM_LOCK, pnpm_lock, _pnpm_packages)):
        if lock is None:
            continue
        for ident, meta in reader(lock, errors).items():
            held = packages.get(ident)
            if held and held["integrity"] != meta["integrity"]:
                errors.append(f"{ident[0]}@{ident[1]} has different integrity hashes in the two lockfiles")
                continue
            if held:
                if held["dev_only"] is None or meta["dev_only"] is None:
                    held["dev_only"] = held["dev_only"] if meta["dev_only"] is None else meta["dev_only"]
                else:
                    held["dev_only"] = held["dev_only"] and meta["dev_only"]
            else:
                packages[ident] = dict(meta)
            sources.setdefault(ident, set()).add(label)
    if errors:
        return None, errors
    components = []
    for (name, version) in sorted(packages):
        meta = packages[(name, version)]
        component: dict = {
            "type": "library",
            "bom-ref": _purl(name, version),
            "name": name,
            "version": version,
            "purl": _purl(name, version),
            "properties": [{"name": "aether:lockfile", "value": src} for src in sorted(sources[(name, version)])],
        }
        if meta["dev_only"] is not None:
            component["scope"] = "optional" if meta["dev_only"] else "required"
        sha512 = _sha512_hex(meta["integrity"])
        if sha512:
            component["hashes"] = [{"alg": "SHA-512", "content": sha512}]
        else:
            component["properties"].append({"name": "aether:integrity", "value": meta["integrity"]})
        components.append(component)
    bom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid5(_NAMESPACE, digest)}",
        "version": 1,
        "metadata": {
            "component": {"type": "application", "bom-ref": "aether", "name": "aether"},
            "properties": [{"name": "aether:lockfiles-sha256", "value": digest}],
        },
        "components": components,
    }
    return bom, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--output", default="sbom-js.cdx.json")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--check", action="store_true", help="build and validate only; write nothing")
    args = parser.parse_args(argv)
    root = Path(args.root)
    hasher = hashlib.sha256()
    locks: dict[str, dict | None] = {}
    for name in (NPM_LOCK, PNPM_LOCK):
        path = root / name
        if not path.exists():
            locks[name] = None
            continue
        raw = path.read_bytes()
        hasher.update(name.encode() + b"\0" + raw)
        locks[name] = json.loads(raw) if name.endswith(".json") else yaml.safe_load(raw)
    if not any(locks.values()):
        print("sbom: no lockfile found", file=sys.stderr)
        return 1
    bom, errors = build(locks[NPM_LOCK], locks[PNPM_LOCK], hasher.hexdigest())
    if errors:
        print("sbom: FAIL")
        for err in errors:
            print(f"  - {err}")
        return 1
    required = sum(1 for c in bom["components"] if c.get("scope") == "required")
    summary = f"sbom: {len(bom['components'])} components ({required} required by production code in {NPM_LOCK})"
    if args.check:
        print(f"{summary}, every one pinned by an integrity hash")
        return 0
    out = Path(args.output)
    out.write_text(json.dumps(bom, indent=2, sort_keys=True) + "\n")
    print(f"{summary} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
