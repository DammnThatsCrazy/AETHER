"""Preview local fixtures, collect public reads, or read an approved MCP server."""
import argparse
import asyncio
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

from aether_agentic import MCPFeed, MCP_OBSERVATIONS_PATH, pull_mcp
from aether_agentic.feed_workflows import read_export, require_submission_identity
from aether_agentic.public_feeds import PUBLIC_SOURCES, pull_public


async def records(args, name, case, tenant, session):
    if args.public:
        for item in await asyncio.to_thread(pull_public, name, tenant_id=tenant):
            yield item
        return
    feed = MCPFeed(**case["feed"])
    scope = dict(tenant_id=tenant, subjects=case.get("subjects"), prior_ids=case.get("prior_ids"))
    if session:
        async for item in pull_mcp(session, feed, arguments=case["arguments"], **scope):
            yield item
    else:
        data = read_export(args.input) if args.input else case["result"]
        for item in feed.map_page(data, channel="import" if args.input else "mcp", **scope):
            yield item


async def collect(args, cases, session=None, api=None):
    tenant = os.environ["AETHER_TENANT"] if args.send else "demo"
    names = [args.feed] if args.feed else list(cases)
    failed = False
    for name in names:
        summary = {"feed": name, "mapped": 0, "queued": 0, "duplicates": 0, "newest": None}
        try:
            async for item in records(args, name, cases[name], tenant, session):
                summary["mapped"] += 1
                summary["newest"] = max(summary["newest"] or "", item["observed_at"])
                if not args.send:
                    print(json.dumps(item))
                    continue
                require_submission_identity(item)
                response = await api.post(MCP_OBSERVATIONS_PATH, json=item)
                response.raise_for_status()
                receipt = response.json()
                summary["queued" if receipt["graph_mutations_queued"] else "duplicates"] += 1
                print(json.dumps({"feed": name, "record_id": item["record_id"],
                                  "observation_id": receipt["observation_id"]}))
            summary["status"] = ("submitted" if args.send else "preview") if summary["mapped"] else "empty"
        except Exception as error:
            # Avoid echoing provider content, request URLs, subject aliases or credentials.
            completed = summary["queued"] + summary["duplicates"] if args.send else summary["mapped"]
            summary["status"] = "partial" if completed else "failed"
            summary["error"] = type(error).__name__
            if hasattr(error, "response"):
                summary["http_status"] = error.response.status_code
            failed = True
        print(json.dumps(summary), file=sys.stderr)
    return int(failed)


async def main():
    from contextlib import AsyncExitStack

    parser = argparse.ArgumentParser()
    parser.add_argument("feed", nargs="?", help="one named mapping or public source")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("feeds.json"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stdio", action="store_true", help="exercise the local MCP quote server")
    mode.add_argument("--http", action="store_true", help="read the configured HTTPS MCP_URL")
    mode.add_argument("--public", action="store_true", help="read public snapshots and bounded windows")
    mode.add_argument("--input", type=Path, help="map an existing JSON export")
    parser.add_argument("--all", action="store_true", help="read all reviewed mappings on the same MCP server")
    parser.add_argument("--send", action="store_true", help="post mapped observations to Aether")
    args = parser.parse_args()
    if args.send and not (args.http or args.public or args.input):
        parser.error("fixture submission is disabled")
    if args.all and (not args.http or args.feed):
        parser.error("--all requires --http without a feed name")
    if (args.http and not args.all or args.input) and not args.feed:
        parser.error("select a feed")
    cases = PUBLIC_SOURCES if args.public else json.loads(args.config.read_text(), parse_float=Decimal)
    if args.feed and args.feed not in cases:
        parser.error("choose from " + ", ".join(cases))
    if args.all and len({case["feed"]["server_name"] for case in cases.values()}) != 1:
        parser.error("use one reviewed MCP server per config")
    async with AsyncExitStack() as stack:
        api = session = None
        if args.send:
            import httpx

            origin = os.environ["AETHER_API"]
            if not origin.startswith("https://"):
                parser.error("use HTTPS for Aether")
            api = await stack.enter_async_context(httpx.AsyncClient(
                base_url=origin, headers={"Authorization": "Bearer " + os.environ["AETHER_KEY"]}, timeout=30,
            ))
        if args.stdio or args.http:
            from mcp import ClientSession

            if args.stdio:
                from mcp import StdioServerParameters
                from mcp.client.stdio import stdio_client

                if args.feed and args.feed != "quotes":
                    parser.error("local server supports quotes only")
                args.feed = "quotes"
                config = StdioServerParameters(command=sys.executable, args=[str(Path(__file__).with_name("local_server.py"))])
                streams = await stack.enter_async_context(stdio_client(config))
            else:
                import httpx
                from mcp.client.streamable_http import streamable_http_client

                url = os.environ["MCP_URL"]
                if not url.startswith("https://"):
                    parser.error("use HTTPS for MCP")
                token = os.getenv("MCP_TOKEN")
                headers = {"Authorization": "Bearer " + token} if token else {}
                client = await stack.enter_async_context(httpx.AsyncClient(headers=headers, timeout=30))
                streams = await stack.enter_async_context(streamable_http_client(url, http_client=client))
            session = await stack.enter_async_context(ClientSession(*streams[:2]))
            await session.initialize()
        return await collect(args, cases, session, api)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
