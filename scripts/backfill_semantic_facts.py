#!/usr/bin/env python3
"""Backfill ``semantic_facts`` from Bronze for one tenant (or all tenants).

Usage:
  DATABASE_URL=postgresql://... python scripts/backfill_semantic_facts.py --tenant TENANT_ID
  DATABASE_URL=postgresql://... python scripts/backfill_semantic_facts.py --all
  DATABASE_URL=postgresql://... python scripts/backfill_semantic_facts.py --all --check

Idempotent: re-running writes no duplicate facts. ``--check`` writes nothing and
reports the facts that are missing; it exits 1 when there are any.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))


async def main(tenant: str | None, all_tenants: bool, check: bool = False) -> int:
    from repositories.repos import get_pool
    from shared.semantic.backfill import backfill_tenant, reconcile_tenant_facts

    pool = await get_pool()
    if pool is None:
        raise SystemExit("DATABASE_URL must point at the Aether database")
    tenants = [tenant] if tenant else [r["tenant_id"] for r in await pool.fetch(
        "SELECT DISTINCT tenant_id FROM bronze_sdk_events WHERE tenant_id IS NOT NULL")]
    missing = 0
    for item in tenants:
        counts = (await reconcile_tenant_facts(item, pool=pool, repair=False) if check
                  else await backfill_tenant(item, pool=pool))
        missing += counts["facts_missing"]
        print(json.dumps({"tenant_id": item, **counts}))
    return 1 if missing else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--tenant")
    group.add_argument("--all", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.tenant, args.all, args.check)))
