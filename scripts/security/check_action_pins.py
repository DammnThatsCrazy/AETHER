#!/usr/bin/env python3
"""Every third-party GitHub Action is pinned to a full commit SHA (PC-11).

A tag such as ``@v4`` can be moved to different code after review; a 40-hex
commit SHA cannot. Local actions (``./...``) and Docker images pinned by digest
are allowed. The readable tag stays in a trailing comment (``# v4``) so
Dependabot can propose updates.

Usage: python scripts/security/check_action_pins.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
USES = re.compile(r"^\s*-?\s*uses:\s*['\"]?([^'\"\s#]+)", re.M)
SHA = re.compile(r"@[0-9a-f]{40}$")


def violations(root: Path = ROOT) -> list[str]:
    out = []
    for path in sorted((root / ".github").rglob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        for match in USES.finditer(text):
            ref = match.group(1)
            if ref.startswith("./") or ref.startswith("docker://") and "@sha256:" in ref:
                continue
            if not SHA.search(ref):
                line = text.count("\n", 0, match.start()) + 1
                out.append(f"{path.relative_to(root)}:{line}: {ref} is not pinned to a commit SHA")
    return out


def main() -> int:
    found = violations()
    if found:
        print("action pins: FAIL")
        for item in found:
            print(f"  - {item}")
        return 1
    print("action pins: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
