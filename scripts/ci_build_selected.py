#!/usr/bin/env python3
"""Build only what a change affects (CI V2; replaces legacy ``build-node`` and ``build-backend-image``).

Uses the same Build Selection v2 the legacy authority consumed, derived from the
Impact Graph by ``scripts/verification_execution_plan.py``: dependency-first npm
workspace builds, plus the backend image when ``services/api`` or the Python
dependency graph changed. Nothing is archived or published. A build starts as
soon as every selected workspace it depends on is built; independent ones, and
the image, run at the same time.

    python scripts/ci_build_selected.py --base <sha>
    python scripts/ci_build_selected.py --base <sha> --dry-run
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.lib.build_selection import _workspace_dependencies, _workspace_metadata  # noqa: E402


def selection(base: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "plan.json"
        proc = subprocess.run(
            [sys.executable, "scripts/verification_execution_plan.py", "--base", base, "--output", str(out)],
            cwd=ROOT, capture_output=True, text=True)
        if not out.exists():
            raise SystemExit(f"cannot derive the build selection: {proc.stderr.strip()}")
        plan = json.loads(out.read_text(encoding="utf-8"))
    if plan.get("status") != "READY":
        raise SystemExit(f"execution plan is {plan.get('status')}: {plan.get('reason', 'unknown')}")
    return plan["build"]


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    if subprocess.run(cmd, cwd=ROOT, env=os.environ).returncode:
        raise SystemExit(1)


def build_graph(workspaces: list[str]) -> dict[str, set[str]]:
    """Each workspace with the listed ones it needs, also through packages that have no build."""
    direct = _workspace_dependencies(_workspace_metadata())
    graph: dict[str, set[str]] = {}
    for workspace in workspaces:
        needs: set[str] = set()
        frontier = [workspace]
        while frontier:
            for dependency in direct.get(frontier.pop(), set()) - needs:
                needs.add(dependency)
                frontier.append(dependency)
        graph[workspace] = needs & set(workspaces)
    return graph


def source_bytes(workspace: str) -> int:
    """Size of the tracked source: a stand-in for build time that needs no table of timings."""
    listed = subprocess.run(["git", "ls-files", "-z", "--", f"{workspace}/src"],
                            cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return sum((ROOT / name).stat().st_size for name in listed.split("\0") if name and (ROOT / name).is_file())


def longest_chain_first(needs: dict[str, set[str]], cost: dict[str, int]) -> list[str]:
    """Order builds by the work still hanging on them, so the longest chain never starts last."""
    chain: dict[str, int] = {}

    def remaining(name: str) -> int:
        if name not in chain:
            chain[name] = 0  # a cycle is reported by run_parallel
            chain[name] = cost[name] + max((remaining(n) for n in needs if name in needs[n]), default=0)
        return chain[name]

    return sorted(needs, key=lambda name: (-remaining(name), name))


def run_parallel(commands: dict[str, list[str]], needs: dict[str, set[str]], limit: int) -> None:
    """Run every command after those it needs. The first failure starts nothing more."""
    def execute(name: str) -> tuple[str, int, str, float]:
        started = time.monotonic()
        proc = subprocess.run(commands[name], cwd=ROOT, env=os.environ, text=True, errors="replace",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return name, proc.returncode, proc.stdout, time.monotonic() - started

    waiting, done, failed = list(commands), set(), []
    running: set[concurrent.futures.Future] = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=limit) as pool:
        while running or (waiting and not failed):
            ready = [] if failed else [n for n in waiting if needs.get(n, set()) <= done]
            if not ready and not running:
                raise SystemExit(f"build dependency cycle: {', '.join(sorted(waiting))}")
            # Only as many as can start now: the pool would still run a queued build after a failure.
            for name in ready[:limit - len(running)]:
                waiting.remove(name)
                running.add(pool.submit(execute, name))
            finished, running = concurrent.futures.wait(
                running, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in finished:
                name, code, output, seconds = future.result()
                print(f"+ {' '.join(commands[name])}\n{output}"
                      f"{'PASS' if code == 0 else 'FAIL'} {name} ({seconds:.1f}s)", flush=True)
                if code:
                    failed.append(name)
                else:
                    done.add(name)
    if failed:
        raise SystemExit(f"selected builds failed: {', '.join(sorted(failed))}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default=os.environ.get("CI_BASE_SHA"), required=not os.environ.get("CI_BASE_SHA"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    build = selection(args.base)
    workspaces = list(build.get("workspaces") or []) if build.get("node_required") else []
    print(f"workspaces: {workspaces or 'none'}; backend_image: {bool(build.get('backend_image'))}")
    if args.dry_run:
        return 0
    commands: dict[str, list[str]] = {}
    if workspaces:
        if not (ROOT / "node_modules").is_dir():  # the CI checks job has already installed
            run(["npm", "ci", "--ignore-scripts"])
        for ws in workspaces:
            manifest = json.loads((ROOT / ws / "package.json").read_text(encoding="utf-8"))
            if (manifest.get("scripts") or {}).get("build"):
                commands[ws] = ["npm", "run", "build", f"--workspace={ws}"]
    needs = build_graph(list(commands))
    commands = {ws: commands[ws] for ws in longest_chain_first(needs, {ws: source_bytes(ws) for ws in commands})}
    if build.get("backend_image"):
        if not (ROOT / "services/api/Dockerfile").is_file():
            raise SystemExit("services/api/Dockerfile is missing")
        # First in line: it is the longest single build and mostly waits on downloads.
        commands = {"backend-image": ["docker", "build", "--file", "services/api/Dockerfile",
                                      "--tag", "aether-backend:ci", "."], **commands}
    run_parallel(commands, needs, limit=max(2, os.cpu_count() or 1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
