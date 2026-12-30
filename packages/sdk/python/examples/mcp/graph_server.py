"""Local read-only MCP bridge for Aether Explore. No Aether credentials needed."""
import argparse
import asyncio
import hmac
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import Response

from aether_agentic import MCPFeed, pull_mcp
from aether_agentic.feed_workflows import read_export, read_source
from aether_agentic.public_feeds import PUBLIC_SOURCES, pull_public


async def upstream(feed, arguments):
    url = os.environ["MCP_URL"]
    if urlsplit(url).scheme != "https":
        raise ValueError("Use HTTPS for the upstream server")
    headers = {}
    if token := os.getenv("MCP_TOKEN"):
        headers["Authorization"] = "Bearer " + token
    rows = []
    async with httpx.AsyncClient(headers=headers, timeout=30) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(*streams[:2]) as session:
                await session.initialize()
                async for row in pull_mcp(session, feed, arguments=arguments, tenant_id="local"):
                    rows.append(row)
                    if len(rows) > 100:
                        raise ValueError("Narrow the upstream read")
    return rows


def create_app(origin, token, case=None, export=None, plan=None):
    server = FastMCP(
        "aether-graph", stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1:8765"], allowed_origins=[origin],
        ),
    )
    readonly = ToolAnnotations(readOnlyHint=True, destructiveHint=False)

    def register(name, description, read):
        @server.tool(name=name, description=description, annotations=readonly)
        async def preview() -> dict[str, list[dict]]:
            try:
                rows = await read()
                if len(rows) > 100:
                    raise ValueError("Narrow the read")
                for row in rows:
                    del row["tenant_id"]
                return {"reports": rows}
            except Exception:
                # MCP errors are visible to the browser. Never relay upstream content.
                raise ValueError("Check source access, mapping and the 100-record limit") from None

    def public_tool(name, source):
        async def read():
            rows = await asyncio.to_thread(pull_public, name, tenant_id="local")
            for row in rows:
                row.update(channel="mcp", server_name="aether-public", tool_name=f"aether_{name}")
            return rows

        register(f"aether_{name}", f"{source.feed.provider} · {source.feed.activity}", read)

    for name, source in PUBLIC_SOURCES.items():
        public_tool(name, source)
    if case:
        feed = MCPFeed(**case["feed"])
        if feed.subject_path is not None or feed.subject_alias is not None or feed.role_paths or feed.prior_path is not None:
            raise ValueError("Use the SDK for preassigned subjects, roles and prior reports")

        async def configured():
            if export is None:
                return await upstream(feed, case["arguments"])
            data = read_export(export)
            return feed.map_page(data, tenant_id="local", channel="import")

        kind = "export" if export else "upstream"
        register("aether_configured", f"{feed.provider} · {feed.activity} ({kind})", configured)

    def plan_tool(name, entry):
        import re

        if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", name)
                or entry["reader"] not in {"mcp", "dune", "coinmarketcap", "export", "account"}):
            raise ValueError("select reviewed read tools, fixed API readers or single-account exports")
        mapped = MCPFeed(**entry["feed"])
        if mapped.subject_path is not None or mapped.subject_alias is not None or mapped.role_paths or mapped.prior_path is not None:
            raise ValueError("use workflow.py for preassigned identities")

        async def read():
            rows = []
            async for row in read_source(entry, tenant_id="local", base=plan.parent):
                rows.append(row)
                if len(rows) > 100:
                    raise ValueError("narrow the read")
            return rows

        register("aether_plan_" + name, f"{mapped.provider} · {mapped.activity} ({name})", read)

    if plan:
        sources = json.loads(plan.read_text())
        if not 1 <= len(sources) <= 50:
            raise ValueError("expected 1–50 reviewed readers")
        for name, entry in sources.items():
            plan_tool(name, entry)

    app = server.streamable_http_app()

    async def authorized(scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            if (scope["method"] != "POST" or headers.get(b"origin") != origin.encode()
                    or not hmac.compare_digest(headers.get(b"authorization", b""), f"Bearer {token}".encode())):
                return await Response(status_code=403)(scope, receive, send)
        await app(scope, receive, send)

    return CORSMiddleware(
        authorized, allow_origins=[origin], allow_methods=["POST"], allow_private_network=True,
        allow_headers=["Authorization", "Content-Type", "MCP-Protocol-Version"],
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", required=True, help="Exact Aether page origin without a trailing slash")
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("accounts.json"))
    parser.add_argument("--feed", help="One reviewed mapping for one subject or public series")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", type=Path, help="Reviewed JSON plan of graph readers")
    mode.add_argument("--input", type=Path, help="JSON export for one account")
    mode.add_argument("--upstream", action="store_true", help="Call the approved read tool at MCP_URL")
    args = parser.parse_args()
    url = urlsplit(args.origin)
    if (not url.hostname or url.username or url.password or args.origin != f"{url.scheme}://{url.netloc}"
            or not (url.scheme == "https" or (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1"}))):
        parser.error("Use the exact HTTPS origin or a localhost development origin")
    if bool(args.feed) != bool(args.input or args.upstream):
        parser.error("Provide --feed together with --input or --upstream")
    case = json.loads(args.config.read_text())[args.feed] if args.feed else None
    if args.upstream and not os.getenv("MCP_URL", "").startswith("https://"):
        parser.error("Set MCP_URL to an approved HTTPS endpoint")
    token = "bridge-" + secrets.token_urlsafe(32)
    app = create_app(args.origin, token, case, args.input, args.plan)
    print(f"Enter this temporary bridge token only in {args.origin} → Pull from MCP\n{token}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
