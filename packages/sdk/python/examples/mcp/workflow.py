"""Manage approved local sources, collection windows and private snapshot files."""
import argparse
import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from aether_agentic.feed_workflows import (
    check_graph_plan, discover, instant, intervals, read_source, require_submission_identity, resource_pages, session_for, template,
)
from aether_agentic.feed_sync import sync_windows, validate_receipt
from aether_agentic.mcp_feed import MCP_OBSERVATIONS_PATH
from aether_agentic.public_feeds import PUBLIC_SOURCES


def snapshots(path, at):
    cutoff = instant(at) if at else datetime.now(timezone.utc)
    with path.open() as saved:
        for line in saved:
            item = json.loads(line)
            if instant(item["captured_at"]) <= cutoff and instant(item["report"]["observed_at"]) <= cutoff:
                yield item


async def run(args):
    if args.check_plan:
        plan = args.check_plan
        results = await check_graph_plan(json.loads(plan.read_text()), base=plan.parent)
        print(json.dumps(results, indent=2))
        return int(any(r["state"] != "ok" for r in results.values()))
    if args.account_plan:
        from aether_agentic.account_reads import account_plan
        accounts = json.loads(Path(__file__).with_name("accounts.json").read_text())
        print(json.dumps(account_plan(accounts, *args.account_plan), indent=2))
        return 0
    if args.discover:
        async with session_for(args.discover) as session:
            async for tool in discover(session):
                print(json.dumps(tool))
        return 0
    if args.replay:
        for item in snapshots(args.replay, args.as_of):
            print(json.dumps(item))
        return 0
    library = json.loads(Path(__file__).with_name("library.json").read_text())
    if args.catalog:
        guide = json.loads(Path(__file__).with_name("measurements.json").read_text())
        print(json.dumps({**library, "live_public": list(PUBLIC_SOURCES), "measurement_guide": guide}, indent=2))
        return 0
    if args.template:
        profile, provider = args.template
        case = template(library, profile, provider, args.network)
        print(json.dumps({provider: {"reader": "fixture", **case}}, indent=2))
        return 0
    cases = json.loads(args.plan.read_text())
    if not cases or len(cases) > 50:
        raise ValueError("use 1 to 50 reviewed readers")
    if args.send and any(c["reader"] == "fixture" for c in cases.values()):
        raise ValueError("fixture submission disabled")
    if args.subscribe and (len(cases) != 1 or next(iter(cases.values()))["reader"] not in ("subscription", "resource")):
        raise ValueError("use a single subscription mapping")
    windows = list(intervals(*args.backfill, args.hours)) if args.backfill and not args.checkpoint else [None]
    tenant = os.environ["AETHER_TENANT"] if args.send else "preview"
    failed = False
    async with AsyncExitStack() as stack:
        api = saved = None
        if args.send:
            import httpx

            url = os.environ["AETHER_API"]
            if not url.startswith("https://"):
                raise ValueError("use HTTPS for Aether")
            api = await stack.enter_async_context(httpx.AsyncClient(
                base_url=url, headers={"Authorization": "Bearer " + os.environ["AETHER_KEY"]}, timeout=30,
            ))
        if args.snapshot:
            fd = os.open(args.snapshot, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            saved = stack.enter_context(os.fdopen(fd, "w"))

        async def collect(name, case, window=None, page=None):
            nonlocal failed
            counts = {"source": name, "mapped": 0, "queued": 0, "duplicates": 0}
            if window:
                counts["window"] = [at.isoformat() for at in window]
            try:
                async for row in read_source(case, tenant_id=tenant, base=args.plan.parent, page=page, window=window):
                    item = {"captured_at": datetime.now(timezone.utc).isoformat(), "report": row}
                    counts["mapped"] += 1
                    if api:
                        require_submission_identity(row)
                        response = await api.post(MCP_OBSERVATIONS_PATH, json=row)
                        response.raise_for_status()
                        receipt = response.json()
                        counts[validate_receipt(receipt, tenant)] += 1
                        item["receipt"] = receipt["observation_id"]
                    if saved:
                        print(json.dumps(item), file=saved, flush=True)
                    print(json.dumps({"receipt": item["receipt"]} if api else item), flush=True)
                counts["state"] = "ok" if counts["mapped"] else "empty"
            except Exception as exc:
                failed = True
                completed = counts["queued"] + counts["duplicates"] if api else counts["mapped"]
                counts.update(state="partial" if completed else "failed", error=type(exc).__name__)
                if hasattr(exc, "response"):
                    counts["http_status"] = exc.response.status_code
            print(json.dumps(counts), file=sys.stderr, flush=True)
            return counts["state"] in ("ok", "empty")

        if args.subscribe and next(iter(cases.values()))["reader"] == "resource":
            name, case = next(iter(cases.items()))
            async for page in resource_pages(case):
                await collect(name, case, page=page)
                if failed:
                    return 1
        elif args.subscribe:
            while line := sys.stdin.buffer.readline(8_388_609):
                if len(line) > 8_388_608:
                    raise ValueError("subscription page too large")
                await collect(*next(iter(cases.items())), page=json.loads(line, parse_float=Decimal))
        else:
            cycle = 0
            while True:
                if args.checkpoint:
                    left, right = args.backfill
                    statuses = await sync_windows(
                        args.checkpoint, cases, collect, tenant=tenant, destination=url if api else None,
                        base=args.plan.parent, start=instant(left),
                        stop=datetime.now(timezone.utc) if right == "now" else instant(right),
                        hours=args.hours, overlap_seconds=args.overlap_seconds,
                    )
                    for status in statuses:
                        print(json.dumps(status), file=sys.stderr, flush=True)
                    failed = any(s["state"] != "current" for s in statuses)
                else:
                    for window in windows:
                        for name, case in cases.items():
                            await collect(name, case, window)
                cycle += 1
                if not args.watch or (args.cycles and cycle >= args.cycles):
                    break
                await asyncio.sleep(args.watch)
    return int(failed)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--catalog", action="store_true")
    mode.add_argument("--template", nargs=2, metavar=("PROFILE", "PROVIDER"))
    mode.add_argument("--account-plan", nargs=2, metavar=("PROVIDER", "SYMBOL"))
    mode.add_argument("--discover", metavar="ENV_PREFIX")
    mode.add_argument("--check-plan", type=Path, help="read graph sources and report coverage without sending")
    mode.add_argument("--plan", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--as-of")
    parser.add_argument("--network")
    schedule = parser.add_mutually_exclusive_group()
    parser.add_argument("--checkpoint", type=Path, help="private local sync state for --backfill")
    parser.add_argument("--overlap-seconds", type=int, default=0, help="recheck late records on resume")
    parser.add_argument("--watch", type=int, metavar="SECONDS")
    schedule.add_argument("--backfill", nargs=2, metavar=("SINCE", "UNTIL"))
    schedule.add_argument("--subscribe", action="store_true")
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--cycles", type=int)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    if not args.plan and (args.send or args.watch or args.subscribe or args.backfill or args.snapshot):
        parser.error("collection options require --plan")
    if args.checkpoint and not args.backfill:
        parser.error("use --checkpoint with --backfill START END or START now")
    if args.overlap_seconds and not args.checkpoint:
        parser.error("use --overlap-seconds with --checkpoint")
    if args.watch and (args.subscribe or (args.backfill and (not args.checkpoint or args.backfill[1] != "now"))):
        parser.error("combine --watch only with a checkpointed backfill ending now or a regular plan")
    if args.as_of and not args.replay:
        parser.error("--as-of requires --replay")
    if (args.watch is not None and args.watch < 30) or (args.cycles is not None and (not args.watch or args.cycles < 1)):
        parser.error("use --watch at least 30 seconds and a positive cycle count")
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print(f"{type(error).__name__}: check local plan, options, credentials and input", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
