"""Run one read-only function over many items on every core.

The source-scanning gates parse thousands of files in pure Python, so threads do
not help and a single process leaves the other cores idle. ``forked_map`` forks
workers, which inherit the caller's data without pickling it; only the results
travel back, so they must be plain picklable data. Results keep the order of the
items, and a failure in any worker is raised in the caller, so a gate can never
pass on a partial scan.
"""

from __future__ import annotations

import multiprocessing
import os
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

T = TypeVar("T")
R = TypeVar("R")

# Below this, starting workers costs more than it saves.
MIN_ITEMS = 200


def _work(function: Callable[[Any], Any], items: Sequence[Any], pipe: Any) -> None:
    try:
        pipe.send((True, [function(item) for item in items]))
    except BaseException as exc:  # noqa: BLE001 - reported to, and raised in, the parent
        # A result that cannot be pickled lands here too: pickling finishes before sending starts.
        pipe.send((False, f"{type(exc).__name__}: {exc}"))
    pipe.close()


def forked_map(
    function: Callable[[T], R], items: Sequence[T], *, workers: int | None = None, min_items: int = MIN_ITEMS
) -> list[R]:
    """``[function(item) for item in items]``, spread over forked processes."""
    items = list(items)
    count = min(workers or os.cpu_count() or 1, len(items))
    if count < 2 or len(items) < min_items or "fork" not in multiprocessing.get_all_start_methods():
        return [function(item) for item in items]
    context = multiprocessing.get_context("fork")
    running = []
    for index in range(count):
        receiver, sender = context.Pipe(duplex=False)
        # Every count-th item, so neighbouring large files land on different workers.
        process = context.Process(target=_work, args=(function, items[index::count], sender), daemon=True)
        process.start()
        sender.close()
        running.append((process, receiver))
    results: list[Any] = [None] * len(items)
    errors: list[str] = []
    for index, (process, receiver) in enumerate(running):
        try:
            ok, value = receiver.recv()
        except EOFError:
            ok, value = False, "worker exited without a result"
        process.join()
        if ok:
            results[index::count] = value
        else:
            errors.append(value)
    if errors:
        raise RuntimeError("parallel scan failed: " + "; ".join(errors))
    return results
