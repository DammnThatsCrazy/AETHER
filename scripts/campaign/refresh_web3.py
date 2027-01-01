"""Refresh campaign receipt evidence for one tenant and bounded interval."""

import argparse
import asyncio
import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "api"))

from journeys.measurement.refresh_web3 import refresh_window
from journeys.measurement.web3_receipts import Policy, ReceiptWorker, Route
from repositories.repos import close_pool, get_pool
from shared.common.common import parse_event_time, utc_now


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True)
    given = parser.add_mutually_exclusive_group(required=True)
    given.add_argument("--route", type=Path, help="JSON file with one bridge route")
    given.add_argument("--policy", type=Path, help="JSON file with every approved route and action")
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--last-hours", type=int, help="Rolling window for scheduled rechecks")
    args = parser.parse_args()
    if args.last_hours is not None:
        if args.start or args.end or not 1 <= args.last_hours <= 720:
            parser.error("use --last-hours 1..720 alone or provide --start and --end")
        end = utc_now()
        start = end - timedelta(hours=args.last_hours)
    else:
        start, end = parse_event_time(args.start), parse_event_time(args.end)
        if not start or not end or start >= end:
            parser.error("provide an increasing --start and --end or use --last-hours")
    policy = (Policy.model_validate_json(args.policy.read_text()) if args.policy
              else Route.model_validate_json(args.route.read_text()))
    if not args.tenant or await get_pool() is None:
        raise RuntimeError("a tenant and persistent database are required")
    try:
        counts = await refresh_window(ReceiptWorker(args.tenant, policy), start, end)
        print(json.dumps(counts, sort_keys=True))
        if counts.get("unavailable") or counts.get("malformed"):
            raise SystemExit(1)
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
