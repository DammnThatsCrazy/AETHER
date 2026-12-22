#!/usr/bin/env python3
"""Prove every backend test file is run by an ordinary-PR suite, or is baselined.

The failure mode this closes: ``services/api/tests/unit`` and
``tests/unit/experience360`` were owned only by the regression-lane aggregate,
so the PR verification disposition never ran them. A renamed episode index
method silently broke paid-order episode links and the Episode360 slot proofs
while every PR check stayed green.

A test file is *owned* when a CI pytest suite in the ``fast``, ``pr`` or
``integration`` lane actually runs it: one of the suite's runner arguments is
that file or a directory containing it. ``paths`` alone does not count; several
root-unit suites declare ``tests/unit`` but run an explicit file list.

Files that no ordinary-PR suite runs are listed in
``config/unowned_test_files.txt``. That baseline may only shrink: a new
unowned test file fails, and a baselined file that is now owned (or deleted)
must be removed from the list.

Usage: validate_test_file_ownership.py [--write-baseline]
Exit codes: 0 consistent; 1 drift.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.lib.test_suites import is_pytest_suite, load_suites  # noqa: E402

BASELINE = ROOT / "config" / "unowned_test_files.txt"
TEST_ROOTS = ("services/api/tests", "tests/unit", "tests/integration", "tests/chaos")
PR_LANES = frozenset({"fast", "pr", "integration"})


def test_files() -> set[str]:
    files: set[str] = set()
    for root in TEST_ROOTS:
        for path in (ROOT / root).rglob("test_*.py"):
            files.add(path.relative_to(ROOT).as_posix())
    return files


def owned_roots() -> set[str]:
    roots: set[str] = set()
    for suite in load_suites(str(ROOT / "config" / "test_suites.yaml")):
        if suite.lane not in PR_LANES or "ci" not in suite.environments or not is_pytest_suite(suite):
            continue
        for arg in suite.runner:
            candidate = arg.rstrip("/")
            if candidate and not candidate.startswith("-") and (ROOT / candidate).exists():
                roots.add(candidate)
    return roots


def unowned(files: set[str], roots: set[str]) -> set[str]:
    return {f for f in files if not any(f == r or f.startswith(r + "/") for r in roots)}


def read_baseline() -> set[str]:
    if not BASELINE.exists():
        return set()
    return {
        line.strip() for line in BASELINE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-baseline", action="store_true",
                        help="rewrite the baseline to the current unowned set (review the diff)")
    args = parser.parse_args()

    files = test_files()
    current = unowned(files, owned_roots())
    if args.write_baseline:
        header = (
            "# Test files no fast/pr/integration CI suite runs (scripts/validate_test_file_ownership.py).\n"
            "# This list may only shrink: give a file a PR-lane suite owner, then remove it here.\n"
        )
        BASELINE.write_text(header + "".join(f"{f}\n" for f in sorted(current)), encoding="utf-8")
        print(f"wrote {len(current)} unowned test files to {BASELINE.relative_to(ROOT)}")
        return 0

    baseline = read_baseline()
    new = sorted(current - baseline)
    stale = sorted(baseline - current)
    print(f"test files: {len(files)}; unowned by a PR-lane suite: {len(current)} (baseline {len(baseline)})")
    if new:
        print("\nFAIL — test files no ordinary-PR suite runs (add a suite owner):")
        for path in new:
            print(f"  - {path}")
    if stale:
        print(f"\nFAIL — baselined files now owned or deleted; remove them from {BASELINE.relative_to(ROOT)}:")
        for path in stale:
            print(f"  - {path}")
    if new or stale:
        return 1
    print("test-file ownership OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
