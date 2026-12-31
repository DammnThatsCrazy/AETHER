"""Read a reviewed HTTPS GET resource with operator-local authorization."""
from __future__ import annotations


from aether_agentic.http_reads import Pages, authorize, https_target, read_json
from aether_agentic.mcp_feed import _key, _read
from aether_agentic.settings import settings


async def read_rest(case, feed, args, scope):
    import httpx

    target = https_target(case["env"])
    pages = Pages(case, args, feed)
    seen = {_key(args[feed.cursor_arg])} if feed.cursor_arg in args else set()
    records = set()
    async with httpx.AsyncClient(follow_redirects=False, timeout=30, trust_env=settings.get("AETHER_REST_TRUST_ENV") == "1") as client:
        headers = {"Accept": "application/json", **await authorize(client, case["env"], case)}
        for _ in range(10):
            data = await read_json(client, lambda: client.build_request("GET", target, params=args, headers=headers))
            rows = feed.map_page(data, channel="rest", **scope)
            for row in rows:
                # An ignored page argument returns the first page again. Never call that complete.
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
            token = _read(data, feed.next_cursor)
            if token is None or token == "":
                return
            if _key(token) in seen:
                raise ValueError("repeated REST cursor")
            seen.add(_key(token))
            args[feed.cursor_arg] = token
    raise ValueError("incomplete REST read")
