#!/usr/bin/env python3
"""Benchmark knowledge-time replay (C2) before adding checkpoint materialization.

Replays synthetic ledgers of N mutations (60% node versions over N/4 vertices,
30% edges, 10% revocations) through ``replay_state``: the same pure function
``GraphHistoryReplay`` uses for KNOWN_THEN / KNOWN_NOW. Reports wall time,
rows/sec and peak memory per tier. Pure CPU/memory; no database.

Usage:
  python scripts/benchmark_graph_replay.py                 # 1k, 10k, 100k
  python scripts/benchmark_graph_replay.py --tiers 1000000 # one large tier
  python scripts/benchmark_graph_replay.py --json out.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services" / "api"))

from shared.graph.mutation_gateway import replay_state  # noqa: E402

TENANT = "bench"


def synthetic_ledger(n: int) -> list[dict]:
    vertices = max(1, n // 4)
    rows: list[dict] = []
    edges: list[tuple[str, str]] = []
    for i in range(n):
        bucket = i % 10
        if bucket < 6 or not edges and bucket >= 9:
            v = f"v{i % vertices}"
            rows.append({"tenant_id": TENANT, "operation": "node_versioned", "ledger_offset": i,
                         "payload": {"kind": "node", "vertex_type": "User", "vertex_id": v,
                                     "properties": {"tenant_id": TENANT, "seq": i}}})
        elif bucket < 9:
            a, b = f"v{i % vertices}", f"v{(i * 7 + 3) % vertices}"
            edges.append((a, b))
            rows.append({"tenant_id": TENANT, "operation": "edge_created", "ledger_offset": i,
                         "payload": {"kind": "edge", "edge_type": "KNOWS", "from_vertex_id": a,
                                     "to_vertex_id": b, "properties": {"tenant_id": TENANT}}})
        else:
            a, b = edges[i % len(edges)]
            rows.append({"tenant_id": TENANT, "operation": "edge_tombstoned", "ledger_offset": i,
                         "payload": {"kind": "edge_revocation", "edge_type": "KNOWS",
                                     "from_vertex_id": a, "to_vertex_id": b, "reason": "bench"}})
    return rows


def run(n: int) -> dict:
    rows = synthetic_ledger(n)
    tracemalloc.start()
    started = time.perf_counter()
    state = replay_state(rows)
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"mutations": n, "seconds": round(elapsed, 3),
            "rows_per_second": int(n / elapsed) if elapsed else None,
            "peak_mib": round(peak / 2**20, 1), "vertices": len(state.vertices),
            "edges": len(state.edges)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tiers", type=int, nargs="+", default=[1_000, 10_000, 100_000])
    parser.add_argument("--json", metavar="PATH")
    args = parser.parse_args()
    results = [run(n) for n in args.tiers]
    for r in results:
        print(f"{r['mutations']:>9} mutations  {r['seconds']:>8}s  "
              f"{r['rows_per_second']:>9} rows/s  peak {r['peak_mib']} MiB")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
