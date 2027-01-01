#!/usr/bin/env python3
"""Run pytest files in isolated processes with bounded parallelism.

Every file gets its own process. Where the platform can fork, that process is
forked from a parent that has imported only third-party libraries, so a file
does not pay again for importing FastAPI, SQLAlchemy or botocore. No repository
module is ever imported in the parent: application state still starts empty in
each file, exactly as with a fresh interpreter. ``--spawn`` starts a fresh
interpreter per file instead.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import faulthandler
import gc
import importlib
import multiprocessing
import multiprocessing.connection
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "services" / "api"

# Third-party only. A missing one is skipped (profiles install different extras).
# Never add a repository module: the parent's state is shared by every file.
PRELOAD = (
    "pytest", "_pytest.assertion.rewrite", "_pytest.terminal", "_pytest.junitxml",
    "fastapi", "fastapi.testclient", "fastapi.middleware.cors", "pydantic", "httpx",
    "sqlalchemy", "asyncpg", "redis.asyncio", "boto3", "botocore.client", "aiokafka",
    "cryptography.x509", "cryptography.fernet", "jwt", "numpy", "opentelemetry.trace",
    "gremlin_python.driver.client", "yaml", "jsonschema", "alembic", "prometheus_client",
)


#: Several times the slowest file on a busy machine, and under every suite's budget.
FILE_TIMEOUT_SECONDS = 300


def discover_test_files(paths: list[Path]) -> list[Path]:
    """Expand directory roots and preserve explicitly selected test files."""
    files: set[Path] = set()
    for path in paths:
        if path.is_file():
            if path.name.startswith("test_") and path.suffix == ".py":
                files.add(path)
            continue
        if path.is_dir():
            files.update(
                candidate
                for candidate in path.rglob("test_*.py")
                if "__pycache__" not in candidate.parts
            )
    return sorted(files)


def _pytest_args(path: Path) -> list[str]:
    return [str(path), "-q", "-n", "0", "--tb=short"]


def run_file(path: Path) -> tuple[Path, int, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(BACKEND) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", *_pytest_args(path)],
        cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    return path, proc.returncode, proc.stdout


def preload() -> bool:
    """Import the third-party libraries; False if forking afterwards is unsafe."""
    for name in PRELOAD:
        with contextlib.suppress(ImportError):
            importlib.import_module(name)
    # Keep each child's collector off the preloaded objects: pytest collects at
    # exit, and walking (and copying) all of them there costs more than it frees.
    gc.collect()
    gc.freeze()
    # A fork copies only the calling thread, so locks held by any other would hang.
    return threading.active_count() == 1


def _forked_file(path: Path, log: str, timeout: float) -> None:
    fd = os.open(log, os.O_WRONLY | os.O_APPEND)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    # A file that hangs fails with its stack, instead of using up the whole suite's
    # budget without a word. The log itself: pytest captures descriptors 1 and 2.
    faulthandler.dump_traceback_later(timeout, exit=True, file=fd)
    os.chdir(ROOT)
    # What `PYTHONPATH=<backend> python -m pytest` run from the root would set up.
    pythonpath = str(BACKEND) + os.pathsep + os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = pythonpath
    scripts = str(ROOT / "scripts")
    sys.path[:] = [str(ROOT), str(BACKEND), *(p for p in sys.path if p not in (scripts, str(ROOT), str(BACKEND)))]
    args = _pytest_args(path)
    sys.argv[:] = ["pytest", *args]
    import pytest

    code = int(pytest.main(args))
    sys.stdout.flush()
    sys.stderr.flush()
    sys.exit(code)


def run_forked(files: list[Path], workers: int, timeout: float = FILE_TIMEOUT_SECONDS) -> Iterator[tuple[Path, int, str]]:
    context = multiprocessing.get_context("fork")
    pending = list(reversed(files))
    running: dict[int, tuple[multiprocessing.process.BaseProcess, Path, Path]] = {}
    with tempfile.TemporaryDirectory(prefix="pytest-files-") as logs:
        started = 0
        while pending or running:
            while pending and len(running) < workers:
                path = pending.pop()
                log = Path(logs) / f"{started}.log"
                log.touch()
                started += 1
                process = context.Process(target=_forked_file, args=(path, str(log), timeout))
                process.start()
                running[process.sentinel] = (process, path, log)
            for sentinel in multiprocessing.connection.wait(list(running)):
                process, path, log = running.pop(sentinel)
                process.join()
                # A negative exit code is a signal (a crash): still a failure.
                yield path, process.exitcode, log.read_text(encoding="utf-8", errors="replace")
                process.close()
                log.unlink()


def run_spawned(files: list[Path], workers: int) -> Iterator[tuple[Path, int, str]]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for future in concurrent.futures.as_completed([pool.submit(run_file, path) for path in files]):
            yield future.result()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--shard", default="1/1", help="run only shard n of count, as 'n/count'")
    parser.add_argument("--workers", type=int, default=min(16, os.cpu_count() or 1))
    parser.add_argument("--spawn", action="store_true", help="fresh interpreter per file, no preloading")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    files = select_shard(discover_test_files(args.paths), args.shard)
    if not files:
        print(f"no test files found below {', '.join(map(str, args.paths))}", file=sys.stderr)
        return 2
    started = time.monotonic()
    # macOS lists fork too, but its system frameworks are not fork-safe.
    fork = not args.spawn and sys.platform == "linux" and preload()
    failures = []
    completed = 0
    with tempfile.TemporaryDirectory(prefix="pytest-files-run-") as shared:
        # New for every invocation: files may leave an expensive result here for
        # another file of the same run, never for a later one.
        os.environ["PYTEST_FILES_RUN_DIR"] = shared
        for path, code, output in (run_forked if fork else run_spawned)(files, args.workers):
            completed += 1
            print("." if code == 0 else "F", end="", flush=True)
            if code:
                failures.append((path, output))
            if completed % 72 == 0:
                print(f" {completed}/{len(files)}", flush=True)
    print(f" {completed}/{len(files)}")
    for path, output in failures:
        print(f"\n{'=' * 72}\nFAILED FILE: {path}\n{'=' * 72}\n{output}")
    print(f"isolated pytest files: {len(files) - len(failures)} passed, {len(failures)} failed "
          f"in {time.monotonic() - started:.0f}s ({'forked' if fork else 'spawned'})")
    return 1 if failures else 0


def select_shard(files: list[Path], shard: str) -> list[Path]:
    """Every count-th file from the n-th on: together the shards are exactly `files`."""
    n, count = (int(part) for part in shard.split("/"))
    if not 1 <= n <= count:
        raise ValueError(f"shard {shard!r} is out of range")
    return files[n - 1::count]


if __name__ == "__main__":
    raise SystemExit(main())
