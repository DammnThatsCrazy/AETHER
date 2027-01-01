"""Read one reviewed GraphQL query. Mutations and subscriptions never leave the process."""
from __future__ import annotations

import re

from aether_agentic.connector_engine import INTROSPECTION
from aether_agentic.http_reads import Pages, authorize, https_target, read_json
from aether_agentic.mcp_feed import _key, _read
from aether_agentic.settings import settings

_TOKEN = re.compile(r'"""(?:\\"""|(?!""").)*"""|"(?:\\.|[^"\\\n])*"|#[^\n]*|[_A-Za-z][_0-9A-Za-z]*|\S', re.S)


def require_query(text: str) -> str:
    """Exactly one query, plus optional fragments. Strings and comments cannot hide an operation."""
    if not isinstance(text, str) or not 1 <= len(text) <= 50_000:
        raise ValueError("expected one bounded query")
    depth, operations, expects = 0, 0, True
    for token in _TOKEN.findall(text):
        if token.startswith("#"):
            continue
        if token.startswith('"'):
            if token == '"':
                raise ValueError("invalid GraphQL string")
            continue
        if depth == 0 and expects:
            if token not in {"query", "{", "fragment"}:
                raise ValueError("only GraphQL queries are allowed")
            operations += token != "fragment"
            expects = False
        if token in "{([":
            depth += 1
        elif token in "})]":
            depth -= 1
            if depth < 0:
                raise ValueError("unbalanced query")
            # Variable definitions close with a parenthesis. Only a brace ends a definition.
            expects = depth == 0 and token == "}"
    if depth or not expects or operations != 1:
        raise ValueError("expected exactly one GraphQL query")
    return text


def _client():
    import httpx
    return httpx.AsyncClient(follow_redirects=False, timeout=30, trust_env=settings.get("AETHER_REST_TRUST_ENV") == "1")


async def _post(client, target, headers, query, variables):
    data = await read_json(client, lambda: client.build_request(
        "POST", target, headers=headers, json={"query": query, "variables": variables}))
    # A partial GraphQL answer can carry both data and errors. Treat it as incomplete.
    if not isinstance(data, dict) or data.get("errors") or not isinstance(data.get("data"), dict):
        raise ValueError("incomplete GraphQL response")
    return data


async def introspect(prefix: str) -> dict:
    """Fetch a schema from the operator's endpoint. Some providers turn this off."""
    async with _client() as client:
        return await _post(client, https_target(prefix), await authorize(client, prefix, {}), INTROSPECTION, {})


async def read_graphql(case, feed, args, scope):
    target, query = https_target(case["env"]), require_query(case["query"])
    pages = Pages(case, args, feed)
    seen = {_key(args[feed.cursor_arg])} if feed.cursor_arg in args else set()
    records = set()
    async with _client() as client:
        headers = {"Accept": "application/json", **await authorize(client, case["env"], case)}
        for _ in range(10):
            data = await _post(client, target, headers, query, args)
            rows = feed.map_page(data, channel="rest", **scope)
            for row in rows:
                if pages.active and row["record_id"] in records:
                    raise ValueError("repeated record across pages")
                records.add(row["record_id"])
                yield row
            if pages.active:
                if not pages.advance(args, len(rows)):
                    return
                continue
            if not feed.next_cursor:
                return
            if case.get("has_next"):
                more = _read(data, case["has_next"])
                if type(more) is not bool:
                    raise ValueError("expected a page flag")
                if not more:
                    return
            token = _read(data, feed.next_cursor)
            if token is None or token == "":
                if case.get("has_next"):
                    raise ValueError("missing continuation")
                return
            if _key(token) in seen:
                raise ValueError("repeated GraphQL cursor")
            seen.add(_key(token))
            args[feed.cursor_arg] = token
    raise ValueError("incomplete GraphQL read")
