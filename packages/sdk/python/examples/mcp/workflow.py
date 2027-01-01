"""Manage approved local sources, collection windows and private snapshot files."""
import argparse
import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path

from aether_agentic.feed_workflows import (
    check_graph_plan, discover, instant, intervals, read_source, require_submission_identity, resource_pages, session_for, template,
)
from aether_agentic.feed_sync import (
    COLLECTOR_HEALTH_PATH, collector_health, connector_status, sync_windows, validate_receipt,
)
from aether_agentic.mcp_feed import MCP_OBSERVATIONS_PATH
from aether_agentic.public_feeds import PUBLIC_SOURCES


def snapshots(path, at):
    cutoff = instant(at) if at else datetime.now(timezone.utc)
    with path.open() as saved:
        for line in saved:
            item = json.loads(line)
            if instant(item["captured_at"]) <= cutoff and instant(item["report"]["observed_at"]) <= cutoff:
                yield item


def aether():
    import httpx

    url = os.environ["AETHER_API"]
    if not url.startswith("https://"):
        raise ValueError("use HTTPS for Aether")
    return httpx.AsyncClient(base_url=url, headers={"Authorization": "Bearer " + os.environ["AETHER_KEY"]}, timeout=30)


async def report_health(api, checkpoint, cases, expected_every):
    response = await api.post(COLLECTOR_HEALTH_PATH, json=collector_health(
        checkpoint, cases, tenant=os.environ["AETHER_TENANT"], expected_every=expected_every))
    response.raise_for_status()


async def run(args):
    if args.check_plan:
        plan = args.check_plan
        results = await check_graph_plan(json.loads(plan.read_text()), base=plan.parent)
        print(json.dumps(results, indent=2))
        return int(any(r["state"] != "ok" for r in results.values()))
    if args.compare_plans:
        from aether_agentic.schema_drift import compare_plans
        old, new = (json.loads(path.read_text()) for path in args.compare_plans)
        results = compare_plans(old, new)
        print(json.dumps(results, indent=2))
        return int(any(r["state"] == "needs_new_integration_id" for r in results.values()))
    if args.openapi or args.graphql:
        from aether_agentic import connector_engine as engine
        document = engine.load_document(args.openapi or args.graphql)
        listing, draft = ((engine.openapi_operations, engine.openapi_plan) if args.openapi else
                          (engine.graphql_operations, engine.graphql_plan))
        if not args.operation:
            print(json.dumps(listing(document), indent=2))
            return 0
        choices = {key: value for key, value in (("rows", args.rows), ("id", args.id), ("timestamp", args.time)) if value}
        if args.metric:
            choices["metrics"] = dict(item.split("=", 1) for item in args.metric)
        result = draft(document, args.operation, provider=args.provider, env=args.env, category=args.category,
                       activity=args.activity, choices=choices)
        # The plan can be redirected to a file. The open questions stay in the terminal.
        print(json.dumps(result["review"], indent=2), file=sys.stderr)
        if result["plan"] is None:
            return 1
        print(json.dumps(result["plan"], indent=2))
        return 0
    if args.graphql_schema:
        from aether_agentic.graphql_reads import introspect
        print(json.dumps(await introspect(args.graphql_schema)))
        return 0
    if args.stream_plan:
        from aether_agentic.stream_reads import stream_plan
        print(json.dumps(stream_plan(*args.stream_plan), indent=2))
        return 0
    if args.position_plan:
        from aether_agentic.position_reads import position_plan
        print(json.dumps(position_plan(*args.position_plan), indent=2))
        return 0
    if args.payment_plan:
        from aether_agentic.payment_reads import payment_plan
        print(json.dumps(payment_plan(args.payment_plan), indent=2))
        return 0
    if args.transfer_plan:
        from aether_agentic.transfer_reads import transfer_plan
        print(json.dumps(transfer_plan(*args.transfer_plan), indent=2))
        return 0
    if args.check_key:
        from aether_agentic.key_checks import key_access
        access = await key_access(args.check_key)
        print(json.dumps({"provider": args.check_key, "access": access}))
        return int(access == "can_act")
    if args.chain_plan:
        from aether_agentic.chain_reads import chain_plan
        print(json.dumps(chain_plan(*args.chain_plan), indent=2))
        return 0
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
        from aether_agentic.account_reads import SUPPORTED
        from aether_agentic.venue_reads import VENUES
        from aether_agentic.chain_reads import EVM
        from aether_agentic.payment_reads import PAYMENTS
        from aether_agentic.position_reads import BALANCES, POSITIONS
        from aether_agentic.stream_reads import STREAMS
        from aether_agentic.transfer_reads import TRANSFERS
        accounts = json.loads(Path(__file__).with_name("accounts.json").read_text())
        symbols = {name: list(VENUES[name] if name in VENUES else accounts[name]["feed"]["instruments"])
                   for name in SUPPORTED}
        print(json.dumps({**library, "live_public": list(PUBLIC_SOURCES), "measurement_guide": guide,
                          "account_history": symbols, "chain_history": [*EVM, "bitcoin", "solana"],
                          "streams": list(STREAMS), "position_snapshots": list(POSITIONS),
                          "balance_snapshots": list(BALANCES), "payment_history": list(PAYMENTS),
                          "transfer_history": list(TRANSFERS)}, indent=2))
        return 0
    if args.template:
        profile, provider = args.template
        case = template(library, profile, provider, args.network)
        print(json.dumps({provider: {"reader": "fixture", **case}}, indent=2))
        return 0
    cases = json.loads(args.plan.read_text())
    if not cases or len(cases) > 50:
        raise ValueError("use 1 to 50 reviewed readers")
    if args.health:
        statuses = connector_status(args.health, cases, pause=args.pause, resume=args.resume,
                                    accept_schema=args.accept_schema)
        print(json.dumps(statuses, indent=2))
        if args.report_health:
            async with aether() as api:
                await report_health(api, args.health, cases, args.expect_every)
        return int(any(not item["paused"] and (item["failures"] or item["through"] != item["target"]
                   or item["seconds_since_check"] > args.stale_after) for item in statuses))
    if args.send and any(c["reader"] == "fixture" for c in cases.values()):
        raise ValueError("fixture submission disabled")
    if args.subscribe and (len(cases) != 1 or next(iter(cases.values()))["reader"] not in ("subscription", "resource", "stream")):
        raise ValueError("use a single subscription mapping")
    windows = list(intervals(*args.backfill, args.hours)) if args.backfill and not args.checkpoint else [None]
    tenant = os.environ["AETHER_TENANT"] if args.send else "preview"
    failed = False
    async with AsyncExitStack() as stack:
        api = saved = None
        if args.send:
            api = await stack.enter_async_context(aether())
        if args.snapshot:
            fd = os.open(args.snapshot, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            saved = stack.enter_context(os.fdopen(fd, "w"))

        async def source_rows(case, window, batch, page):
            if batch is not None:
                for row in batch:
                    yield row
            else:
                async for row in read_source(case, tenant_id=tenant, base=args.plan.parent, page=page, window=window):
                    yield row

        async def collect(name, case, window=None, batch=None, page=None):
            nonlocal failed
            counts = {"source": name, "mapped": 0, "queued": 0, "duplicates": 0}
            if window:
                counts["window"] = [at.isoformat() for at in window]
            try:
                async for row in source_rows(case, window, batch, page):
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
        elif args.subscribe and next(iter(cases.values()))["reader"] == "stream":
            from aether_agentic.stream_reads import follow_stream

            name, case = next(iter(cases.items()))
            scope = {"tenant_id": tenant, "subjects": case.get("subjects"), "prior_ids": None}

            def report(event):
                print(json.dumps({"source": name, **event}), file=sys.stderr, flush=True)

            async for batch in follow_stream(case, scope, on_event=report):
                await collect(name, case, batch=batch)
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
                        args.checkpoint, cases, collect, tenant=tenant, destination=os.environ["AETHER_API"] if api else None,
                        base=args.plan.parent, start=instant(left),
                        stop=datetime.now(timezone.utc)-timedelta(seconds=args.lag) if right == "now" else instant(right),
                        hours=args.hours, overlap_seconds=args.overlap_seconds, audit=True, recheck=args.recheck,
                        corrections=args.corrections,
                    )
                    for status in statuses:
                        print(json.dumps(status), file=sys.stderr, flush=True)
                    failed = any(s["state"] not in {"current", "paused"} for s in statuses)
                    if args.report_health:
                        try:
                            await report_health(api, args.checkpoint, cases, args.expect_every)
                        except Exception as exc:  # Collecting goes on. Aether shows the collector as silent.
                            print(json.dumps({"health_report": "failed", "error": type(exc).__name__}),
                                  file=sys.stderr, flush=True)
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
    mode.add_argument("--chain-plan", nargs=2, metavar=("NETWORK", "ENV_PREFIX"))
    mode.add_argument("--account-plan", nargs=2, metavar=("PROVIDER", "SYMBOL"))
    mode.add_argument("--openapi", type=Path, metavar="FILE", help="list GET operations, or draft a plan with --operation")
    mode.add_argument("--graphql", type=Path, metavar="FILE", help="list queries, or draft a plan with --operation")
    mode.add_argument("--graphql-schema", metavar="ENV_PREFIX", help="save a GraphQL schema for --graphql")
    mode.add_argument("--stream-plan", nargs=2, metavar=("VENUE", "SYMBOL"))
    mode.add_argument("--position-plan", nargs=2, metavar=("PROVIDER", "KIND"), help="KIND is positions or balances")
    mode.add_argument("--payment-plan", metavar="PROVIDER")
    mode.add_argument("--transfer-plan", nargs="+", metavar="ARG", help="PROVIDER, and for privy also NETWORK ASSET")
    mode.add_argument("--check-key", metavar="PROVIDER", help="ask the provider whether the local key can only read")
    mode.add_argument("--compare-plans", nargs=2, type=Path, metavar=("OLD", "NEW"))
    mode.add_argument("--discover", metavar="ENV_PREFIX")
    mode.add_argument("--check-plan", type=Path, help="read graph sources and report coverage without sending")
    mode.add_argument("--plan", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--operation", help="operation to draft from a schema document")
    parser.add_argument("--provider")
    parser.add_argument("--env", metavar="ENV_PREFIX")
    parser.add_argument("--category", default="other")
    parser.add_argument("--activity")
    parser.add_argument("--rows", metavar="POINTER", help="record list to draft when several match")
    parser.add_argument("--id", metavar="POINTER", help="stable record ID to draft")
    parser.add_argument("--time", metavar="POINTER", help="event time to draft")
    parser.add_argument("--metric", action="append", metavar="NAME=POINTER", help="metric to draft. Repeat as needed")
    parser.add_argument("--as-of")
    parser.add_argument("--network")
    schedule = parser.add_mutually_exclusive_group()
    parser.add_argument("--checkpoint", type=Path, help="private local sync state for --backfill")
    parser.add_argument("--health", type=Path, help="inspect an existing checkpoint without contacting providers")
    parser.add_argument("--report-health", action="store_true",
                        help="tell Aether the state of this collector, with --health or a sending --checkpoint run")
    parser.add_argument("--expect-every", type=int, default=86400, metavar="SECONDS",
                        help="after this long without a health report Aether shows the collector as silent")
    parser.add_argument("--pause", metavar="SOURCE")
    parser.add_argument("--resume", metavar="SOURCE")
    parser.add_argument("--accept-schema", metavar="SOURCE", help="accept a reviewed source schema change")
    parser.add_argument("--corrections", action="store_true",
                        help="submit changed or removed records as linked revisions")
    parser.add_argument("--stale-after", type=int, default=3600)
    parser.add_argument("--recheck", action="store_true", help="recheck the final step on a completed fixed interval")
    parser.add_argument("--lag", type=int, default=0, help="leave finality delay before now, in seconds")
    parser.add_argument("--overlap-seconds", type=int, default=0, help="recheck late records on resume")
    parser.add_argument("--watch", type=int, metavar="SECONDS")
    schedule.add_argument("--backfill", nargs=2, metavar=("SINCE", "UNTIL"))
    schedule.add_argument("--subscribe", action="store_true")
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--cycles", type=int)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    if args.report_health and not (args.health or (args.checkpoint and args.send)):
        parser.error("use --report-health with --health, or with --checkpoint and --send")
    if args.health and (not args.plan or args.send or args.watch or args.backfill or args.snapshot or args.subscribe or args.checkpoint):
        parser.error("use --health only with --plan and optional --pause or --resume")
    if args.operation and not ((args.openapi or args.graphql) and args.provider and args.env):
        parser.error("use --operation with --openapi or --graphql, --provider and --env")
    if any((args.rows, args.id, args.time, args.metric)) and not args.operation:
        parser.error("use field choices with --operation")
    if any("=" not in item for item in args.metric or ()):
        parser.error("use --metric NAME=POINTER")
    if args.corrections and not args.checkpoint:
        parser.error("use --corrections with --checkpoint")
    if (args.pause or args.resume or args.accept_schema) and not args.health:
        parser.error("use --health to manage a source")
    if args.recheck and (not args.checkpoint or not args.backfill or args.backfill[1] == "now"):
        parser.error("use --recheck with a checkpoint and fixed end time")
    if args.lag and (args.lag < 0 or not args.checkpoint or not args.backfill or args.backfill[1] != "now"):
        parser.error("use a positive lag with checkpointed backfill to now")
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
