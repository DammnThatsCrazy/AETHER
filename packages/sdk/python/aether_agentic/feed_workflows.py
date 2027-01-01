"""Local, explicit source plans. No credential or remote argument comes from a graph node."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from itertools import islice
from pathlib import Path

from aether_agentic.http_reads import read_json
from aether_agentic.mcp_feed import STAGES, MCPFeed, pull_mcp
from aether_agentic.public_feeds import pull_public
from aether_agentic.settings import settings


def template(library: dict, profile: str, provider: str, network: str | None = None) -> dict:
    """A runnable normalized export contract. A local adapter supplies the reviewed fields."""
    spec = library["profiles"][profile]
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", provider):
        raise ValueError("expected a provider slug")
    if network and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/+-]{0,63}", network):
        raise ValueError("expected a network identifier")
    units = spec["metrics"]
    # Scope a generated stream when the provider reuses local IDs across networks.
    suffix = "-" + hashlib.sha256(network.encode()).hexdigest()[:16] if network else ""
    feed = {
        "provider": provider, "integration_id": f"{provider}-{profile}-v1{suffix}",
        "server_name": "local-reader", "tool_name": f"read_{profile}",
        "category": spec["category"], "activity": spec["activity"], "rows": "/rows",
        "id_paths": ["/id", "/at"], "timestamp": "/at", "public_sample": spec["public_sample"],
        "metrics": {key: "/" + key for key in units}, "metric_units": units,
        "dimensions": {"network": network} if network else {},
    }
    sample = {"id": "example-1", "at": "2026-06-01T12:00:00Z", **dict.fromkeys(units, "1")}
    if not spec["public_sample"]:
        feed.update(stage_path="/stage", stages={s: s for s in STAGES})
        sample["stage"] = "confirmed"
        feed["id_paths"].append("/stage")
    return {"feed": feed, "arguments": {}, "result": {"rows": [sample]}}


def instant(value: str) -> datetime:
    at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not at.tzinfo:
        raise ValueError("include timezone")
    return at.astimezone(timezone.utc)


def intervals(start: str, end: str, hours: int):
    """At most 100 consecutive half-open UTC reads."""
    left, stop = instant(start), instant(end)
    if not 1 <= hours <= 744 or not left < stop <= left + timedelta(hours=100 * hours):
        raise ValueError("invalid backfill window or over 100 slices")
    while left < stop:
        right = min(stop, left + timedelta(hours=hours))
        yield left, right
        left = right


@asynccontextmanager
async def session_for(prefix: str, *, handler=None):
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", prefix):
        raise ValueError("expected a local environment prefix")
    url = settings[prefix + "_URL"]
    if not url.startswith("https://"):
        raise ValueError("use HTTPS for MCP")
    from aether_agentic.http_reads import authorize

    async def current() -> dict[str, str]:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as tokens:
            return await authorize(tokens, prefix, {})

    class CurrentToken(httpx.Auth):
        """A followed resource outlives one token, so each request asks for the usable one."""

        async def async_auth_flow(self, request):
            request.headers.update(await current())
            yield request

    await current()  # refuse a wrong configuration before opening a session
    async with httpx.AsyncClient(auth=CurrentToken(), timeout=30, follow_redirects=False) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(*streams[:2], message_handler=handler) as session:
                await session.initialize()
                yield session


async def resource_pages(case, *, session_factory=session_for):
    """Read the initial JSON resource and refresh only on notifications for its URI."""
    from pydantic import AnyUrl

    uri = AnyUrl(case["resource"])
    changed = asyncio.Event()

    async def notify(message):
        event = getattr(message, "root", None)
        if isinstance(message, Exception):
            changed.set()
        elif (getattr(event, "method", None) == "notifications/resources/updated"
              and str(event.params.uri) == str(uri)):
            changed.set()

    async with session_factory(case.get("env", "MCP"), handler=notify) as session:
        await session.subscribe_resource(uri)
        try:
            while True:
                changed.clear()
                result = await session.read_resource(uri)
                if len(result.contents) != 1:
                    raise ValueError("expected one resource")
                resource = result.contents[0]
                body = getattr(resource, "text", None)
                if str(resource.uri) != str(uri) or not body or len(body) > 8_388_608:
                    raise ValueError("expected a bounded JSON resource at the approved URI")
                yield json.loads(body, parse_float=Decimal)
                await asyncio.wait_for(changed.wait(), timeout=3600)
        finally:
            await session.unsubscribe_resource(uri)


def _output_pointers(schema: dict) -> list[str]:
    """Examples for a first row, excluding schema descriptions, defaults and values."""
    paths = []
    remaining = 512

    def visit(spec, path, depth, refs=frozenset()):
        nonlocal remaining
        if not remaining or depth > 6 or len(paths) >= 80 or not isinstance(spec, dict):
            return
        remaining -= 1
        if "$ref" in spec:
            # FastMCP emits local references for typed result rows. Never resolve a URL.
            ref = spec["$ref"]
            if (not isinstance(ref, str) or ref in refs or len(refs) >= 8
                    or not re.fullmatch(r"#/(?:\$defs|definitions)/[A-Za-z0-9_.~-]{1,128}", ref)):
                return
            _, group, key = ref.split("/")
            definitions = schema.get(group)
            if isinstance(definitions, dict):
                visit(definitions.get(key.replace("~1", "/").replace("~0", "~")), path, depth, refs | {ref})
            return
        for keyword in ("anyOf", "oneOf", "allOf"):
            variants = spec.get(keyword)
            if isinstance(variants, list):
                for branch in variants[:16]:
                    visit(branch, path, depth + 1, refs)
                return
        fields = spec.get("properties")
        if isinstance(fields, dict):
            for key, child in islice(fields.items(), 80):
                if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_.~/ -]{1,64}", key):
                    visit(child, path + "/" + key.replace("~", "~0").replace("/", "~1"), depth + 1, refs)
        elif isinstance(spec.get("items"), dict):
            visit(spec["items"], path + "/0", depth + 1, refs)
        elif path and spec.get("type") != "null" and path not in paths:
            paths.append(path)

    visit(schema, "", 0)
    return paths


async def discover(session):
    """Inspect declared field names only. No tool is called during discovery."""
    cursor, seen = None, set()
    for _ in range(20):
        page = await session.list_tools(cursor=cursor)
        for tool in page.tools:
            if (getattr(tool.annotations, "readOnlyHint", False) is True
                    and not getattr(tool.annotations, "destructiveHint", False)):
                info = {"name": tool.name, "fields": sorted(tool.inputSchema.get("properties", {})),
                        "required": tool.inputSchema.get("required", [])}
                if pointers := _output_pointers(getattr(tool, "outputSchema", None)):
                    info["output_examples"] = pointers
                yield info
        cursor = page.nextCursor
        if not cursor:
            return
        if cursor in seen:
            raise ValueError("repeated discovery cursor")
        seen.add(cursor)
    raise ValueError("tool discovery limit reached")


async def _api_page(reader, case):
    """Two fixed, read-only REST endpoints. Never forward credentials on redirects."""
    import httpx

    if reader == "coinmarketcap":
        url = "https://pro-api.coinmarketcap.com/v1/cryptocurrency/quotes/latest"
        headers = {"X-CMC_PRO_API_KEY": settings["CMC_API_KEY"]}
        params = {"id": "1,1027", "convert": "USD"}
    else:
        number = str(case["arguments"]["query_id"])
        if not re.fullmatch(r"[1-9][0-9]{0,11}", number):
            raise ValueError("expected a saved Dune query ID")
        url = f"https://api.dune.com/api/v1/query/{number}/results"
        headers = {"X-Dune-API-Key": settings["DUNE_API_KEY"]}
        params = {"limit": "100"}
    async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
        data = await read_json(client, lambda: client.build_request("GET", url, headers=headers, params=params))
    if reader == "dune" and (data.get("next_uri") or data.get("next_offset") is not None):
        raise ValueError("narrow the saved query to 100 rows")
    return data


def require_submission_identity(row: dict) -> None:
    if not (row["public_sample"] or row.get("subject") or row.get("participants")):
        raise ValueError("missing private identity mapping")


def read_export(path: Path):
    with path.open("rb") as file:
        body = file.read(16_777_217)
    if len(body) > 16_777_216:
        raise ValueError("split export into smaller pages")
    return json.loads(body, parse_float=Decimal)


async def read_source(case, *, tenant_id, base=Path("."), window=None, page=None):
    """Iterate mapped records. Each explicit source handles its own reader and access."""
    reader = case["reader"]
    if reader == "public":
        if window or page is not None:
            raise ValueError("a public snapshot cannot be backfilled or subscribed")
        for row in await asyncio.to_thread(pull_public, case["name"], tenant_id=tenant_id):
            yield row
        return
    feed = MCPFeed(**case["feed"])
    scope = dict(tenant_id=tenant_id, subjects=case.get("subjects"), prior_ids=case.get("prior_ids"))

    def inside(row):
        return not window or window[0] <= instant(row["observed_at"]) < window[1]

    if page is not None:
        if reader == "resource":
            data, channel = page, "mcp"
        elif reader != "subscription" or case["channel"] not in ("webhook", "rpc", "sdk", "rest"):
            raise ValueError("expected a verified subscription")
        else:
            data, channel = page, case["channel"]
    elif reader == "account":
        from aether_agentic.account_reads import account_history
        for row in await account_history(feed, case["arguments"], scope, window):
            yield row
        return
    elif reader == "chain":
        from aether_agentic.chain_reads import chain_history
        for row in await chain_history(case, scope, window):
            if inside(row):
                yield row
        return
    elif reader == "payment":
        from aether_agentic.payment_reads import payment_history
        for row in await payment_history(case, scope, window):
            yield row
        return
    elif reader == "transfer":
        from aether_agentic.transfer_reads import transfer_history
        for row in await transfer_history(case, scope, window):
            yield row
        return
    elif reader in SNAPSHOT_READERS:
        if window:
            raise ValueError("a live snapshot cannot be backfilled")
        if reader == "position":
            from aether_agentic.position_reads import position_snapshot as capture
        else:
            from aether_agentic.stream_reads import capture_stream as capture
        for row in await capture(case, scope):
            yield row
        return
    elif reader == "sql":
        from aether_agentic.sql_reads import read_sql
        async for row in read_sql(case, feed, dict(case.get("arguments", {})), scope, window):
            if inside(row):
                yield row
        return
    elif reader in {"mcp", "rest", "graphql"}:
        args = dict(case.get("arguments", {}))
        if window:
            names = case["window_args"]
            if (not isinstance(names, list) or len(names) != 2 or names[0] == names[1]
                    or any(not isinstance(k, str) or not k.strip() or k in args or k == feed.cursor_arg for k in names)):
                raise ValueError("expected two distinct unbound time arguments")
            from aether_agentic.sql_reads import window_value
            style = case.get("window_format", "iso")
            args.update(zip(names, (window_value(window[0], style), window_value(window[1], style, end=True))))
        if reader != "mcp":
            if reader == "rest":
                from aether_agentic.rest_reads import read_rest as read_remote
            else:
                from aether_agentic.graphql_reads import read_graphql as read_remote
            async for row in read_remote(case, feed, args, scope):
                if inside(row):
                    yield row
            return
        async with session_for(case.get("env", "MCP")) as session:
            async for row in pull_mcp(session, feed, arguments=args, **scope):
                if inside(row):
                    yield row
        return
    elif reader == "export":
        path = base / case["file"]
        data, channel = read_export(path), "import"
    elif reader in ("coinmarketcap", "dune"):
        if window:
            raise ValueError("use a historical tool or export for backfill")
        data, channel = await _api_page(reader, case), "rest"
    elif reader == "fixture":
        data, channel = case["result"], "import"
    else:
        raise ValueError("unsupported reader")
    for row in feed.map_page(data, channel=channel, **scope):
        if inside(row):
            yield row


SNAPSHOT_READERS = frozenset({"position", "stream"})
GRAPH_READERS = frozenset({"mcp", "dune", "coinmarketcap", "export", "account", "rest", "chain", "graphql", "sql",
                           "payment", "transfer", *SNAPSHOT_READERS})


def graph_feed(name: str, case: dict) -> MCPFeed:
    """Validate the graph reader boundary before any provider access."""
    if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", name)
            or case["reader"] not in GRAPH_READERS):
        raise ValueError("select reviewed read tools, fixed API readers or single-account exports")
    feed = MCPFeed(**case["feed"])
    if feed.subject_path is not None or feed.subject_alias is not None or feed.role_paths or feed.prior_path is not None:
        raise ValueError("use workflow.py for preassigned identities")
    return feed


class _PreviewLimit(ValueError):
    pass


class _RepeatedIdentity(ValueError):
    pass


async def graph_preview(name: str, case: dict, *, base: Path) -> list[dict]:
    """Read one bounded graph preview. A repeated identity could hide a conflicting fill."""
    graph_feed(name, case)
    rows, seen = [], set()
    async for row in read_source(case, tenant_id="local", base=base):
        if len(rows) >= 100:
            raise _PreviewLimit("narrow the graph read to 100 records")
        if row["record_id"] in seen:
            raise _RepeatedIdentity("repeated record identity in graph preview")
        seen.add(row["record_id"])
        rows.append(row)
    return rows


async def check_graph_plan(cases: dict, *, base: Path) -> dict:
    """Exercise the same reads as the bridge. Return counts only, never payloads or errors."""
    if not 1 <= len(cases) <= 50:
        raise ValueError("expected 1–50 reviewed readers")
    for name, case in cases.items():
        graph_feed(name, case)
    results = {}
    seen = {}
    for name, case in cases.items():
        try:
            rows = await graph_preview(name, case, base=base)
        except Exception as exc:
            reason = {_PreviewLimit: "record_limit", _RepeatedIdentity: "repeated_identity"}.get(
                type(exc), "read_or_mapping",
            )
            results[name] = {"state": "failed", "reason": reason}
            continue
        missing = sum(len(row["metrics"].keys() - row.get("metric_units", {}).keys()) for row in rows)
        results[name] = {
            "state": "empty" if not rows else "review" if missing else "ok",
            "records": len(rows), "metrics_without_units": missing,
            "with_stage": sum("stage" in row for row in rows),
            "with_correlation": sum("correlation_id" in row for row in rows),
            "public_context": case["feed"].get("public_sample", False),
        }
        for row in rows:
            key = tuple(row[field] for field in (
                "integration_id", "provider", "server_name", "tool_name", "activity", "record_id",
            ))
            if key in seen:
                for source in (name, seen[key]):
                    results[source].update(state="review", overlapping_identity=True)
            else:
                seen[key] = name
    return results
