"""Read a reviewed HTTPS GET resource with operator-local authorization."""
from __future__ import annotations

import json
import os
import re
from decimal import Decimal
from urllib.parse import urlsplit

from aether_agentic.mcp_feed import _key, _read


async def read_rest(case, feed, args, scope):
    import httpx

    prefix = case["env"]
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", prefix):
        raise ValueError("invalid REST prefix")
    target = os.environ[prefix+"_URL"]
    parts = urlsplit(target)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.fragment or parts.query:
        raise ValueError("configure an HTTPS resource without query or credentials")
    headers = {"Accept": "application/json"}
    if token := os.getenv(prefix+"_TOKEN"):
        headers["Authorization"] = "Bearer " + token
    if key := os.getenv(prefix+"_API_KEY"):
        headers["X-API-Key"] = key
    seen = {_key(args[feed.cursor_arg])} if feed.cursor_arg in args else set()
    async with httpx.AsyncClient(follow_redirects=False, timeout=30, trust_env=os.getenv("AETHER_REST_TRUST_ENV") == "1") as client:
        for _ in range(10):
            async with client.stream("GET", target, params=args, headers=headers) as response:
                response.raise_for_status()
                payload = bytearray()
                async for chunk in response.aiter_bytes():
                    payload.extend(chunk)
                    if len(payload) > 8_388_608:
                        raise ValueError("narrow REST read")
            data = json.loads(payload, parse_float=Decimal)
            for row in feed.map_page(data, channel="rest", **scope):
                yield row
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
