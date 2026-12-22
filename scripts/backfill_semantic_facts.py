#!/usr/bin/env python3
"""Backfill ``semantic_facts`` from Bronze for one tenant (or all tenants).

Usage:
  DATABASE_URL=postgresql://... python scripts/backfill_semantic_facts.py --tenant TENANT_ID
  DATABASE_URL=postgresql://... python scripts/backfill_semantic_facts.py --all

Idempotent: re-running writes no duplicate facts.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))


async def main(tenant: str | None, all_tenants: bool) -> int:
    from repositories.repos import get_pool
    from shared.semantic.backfill import backfill_tenant

    pool = await get_pool()
    if pool is None:
        raise SystemExit("DATABASE_URL must point at the Aether database")
    tenants = [tenant] if tenant else [r["tenant_id"] for r in await pool.fetch(
        "SELECT DISTINCT tenant_id FROM bronze_sdk_events WHERE tenant_id IS NOT NULL")]
    for item in tenants:
        print(json.dumps({"tenant_id": item, **await backfill_tenant(item, pool=pool)}))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--tenant")
    group.add_argument("--all", action="store_true")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.tenant, args.all)))
