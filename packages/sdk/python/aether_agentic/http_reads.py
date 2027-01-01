"""Bounded HTTPS reads with provider quota handling. Only for requests that change nothing upstream."""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime

from aether_agentic.settings import scoped, settings

MAX_BYTES = 8_388_608
MAX_WAIT = 30
ATTEMPTS = 3
LOCK_WAIT = 180  # longer than one token exchange with its retries
_RESERVED = {"host", "content-length", "content-type", "cookie", "connection", "transfer-encoding", "accept",
             "authorization", "proxy-authorization", "expect", "te", "trailer", "upgrade"}


class RateLimited(ValueError):
    """The provider asked for a longer pause than one bounded read may take."""

    def __init__(self, retry_after: float | None = None):
        super().__init__("provider rate limit")
        self.retry_after = retry_after


def _pause(response, attempt: int) -> float:
    raw = response.headers.get("retry-after", "").strip()
    if re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,6})?", raw):
        return float(raw)
    if raw:
        try:
            at = parsedate_to_datetime(raw)
            return max(0.0, (at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError):
            pass
    return float(2 ** attempt)


async def read_bytes(client, build, *, limit: int = MAX_BYTES) -> bytes:
    """Send a fresh request per attempt, so a signature or nonce is never replayed."""
    for attempt in range(ATTEMPTS):
        response = await client.send(build(), stream=True)
        try:
            # 418 is a ban at some venues. Retrying would extend it.
            if response.status_code == 418:
                raise RateLimited()
            if response.status_code in {429, 503}:
                wait = _pause(response, attempt)
                if wait > MAX_WAIT or attempt + 1 == ATTEMPTS:
                    raise RateLimited(wait)
            else:
                response.raise_for_status()  # also raises for an unfollowed redirect
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > limit:
                        raise ValueError("response too large")
                return bytes(body)
        finally:
            await response.aclose()
        await asyncio.sleep(wait)
    raise RateLimited()


async def read_json(client, build, *, limit: int = MAX_BYTES):
    return json.loads(await read_bytes(client, build, limit=limit), parse_float=Decimal)


def https_target(prefix: str, *, scheme: str = "https") -> str:
    """Resolve an operator-local endpoint. A plan can name the prefix but never the address."""
    from urllib.parse import urlsplit

    if not isinstance(prefix, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,47}", prefix):
        raise ValueError("invalid environment prefix")
    target = settings[prefix + "_URL"]
    parts = urlsplit(target)
    if parts.scheme != scheme or not parts.hostname or parts.username is not None or parts.fragment or parts.query:
        raise ValueError(f"configure a {scheme} endpoint without query or credentials")
    return target


def auth_headers(prefix: str, case: dict) -> dict[str, str]:
    """Credentials come from the environment. A plan may name a header, never its value."""
    headers = {}
    token, key, basic = (settings.get(prefix + suffix) for suffix in ("_TOKEN", "_API_KEY", "_BASIC"))
    if token and basic:
        raise ValueError("configure one authorization method")
    if token:
        headers["Authorization"] = "Bearer " + token
    if basic:
        import base64
        if ":" not in basic:
            raise ValueError("expected username:password")
        headers["Authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    if key:
        name = case.get("api_key_header", "X-API-Key")
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,63}", name)
                or name.lower() in _RESERVED):
            raise ValueError("choose a provider API key header")
        headers[name] = key
    return headers


# Access tokens stay in this process: prefix and client -> (token, usable until).
_ACCESS: dict[tuple[str, str], tuple[str, float]] = {}


def _https(value: str) -> str:
    from urllib.parse import urlsplit

    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.fragment or parts.query:
        raise ValueError("configure an https token endpoint without query or credentials")
    return value


def _usable(prefix: str, client_id: str) -> str | None:
    known = None if scoped() else _ACCESS.get((prefix, client_id))
    return known[0] if known and known[1] > time.monotonic() else None


@asynccontextmanager
async def _sole_use(path: str):
    """Read a refresh token and keep every other collector from it until its successor is saved."""
    try:
        import fcntl
    except ImportError:  # Windows has no such lock. The guide asks for one token per collector there.
        with open(path, encoding="utf-8") as file:
            token = file.read(8192).strip()
        yield token
        return
    deadline = time.monotonic() + LOCK_WAIT
    while True:
        file = open(path, encoding="utf-8")
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Saving replaces the file, so a lock on the old one protects nothing.
            if os.path.samestat(os.fstat(file.fileno()), os.stat(path)):
                break
        except BlockingIOError:
            if time.monotonic() > deadline:
                file.close()
                raise ValueError("another collector is using the refresh token") from None
        except BaseException:
            file.close()
            raise
        file.close()
        await asyncio.sleep(0.1)
    with file:
        yield file.read(8192).strip()


async def authorize(client, prefix: str, case: dict) -> dict[str, str]:
    """Authorization headers, exchanging OAuth client credentials or a refresh token when they are configured."""
    headers = auth_headers(prefix, case)
    endpoint = settings.get(prefix + "_OAUTH_URL")
    if not endpoint:
        return headers
    if "Authorization" in headers:
        raise ValueError("configure one authorization method")
    client_id, secret = settings[prefix + "_CLIENT_ID"], settings.get(prefix + "_CLIENT_SECRET")
    token = _usable(prefix, client_id)
    if token is None and (stored := settings.get(prefix + "_REFRESH_TOKEN_FILE")):
        async with _sole_use(stored) as refresh:
            if not refresh:
                raise ValueError("the refresh token file is empty")
            token = _usable(prefix, client_id) or await _exchange(
                client, prefix, endpoint, client_id, secret, {"grant_type": "refresh_token", "refresh_token": refresh}, stored)
    elif token is None:
        if not secret:
            raise ValueError("client credentials need a client secret")
        token = await _exchange(client, prefix, endpoint, client_id, secret, {"grant_type": "client_credentials"})
    return {**headers, "Authorization": "Bearer " + token}


async def _exchange(client, prefix: str, endpoint: str, client_id: str, secret: str | None, form: dict,
                    stored: str | None = None) -> str:
    if scope := settings.get(prefix + "_OAUTH_SCOPE"):
        form["scope"] = scope
    auth = None
    if secret and settings.get(prefix + "_OAUTH_CLIENT_AUTH", "basic") == "basic":
        import httpx
        from urllib.parse import quote
        auth = httpx.BasicAuth(quote(client_id, safe=""), quote(secret, safe=""))
    else:
        form |= {"client_id": client_id, **({"client_secret": secret} if secret else {})}
    target = _https(endpoint)

    def request():
        built = client.build_request("POST", target, data=form, headers={"Accept": "application/json"})
        return next(auth.auth_flow(built)) if auth else built

    data = await read_json(client, request, limit=65_536)
    token = data.get("access_token") if isinstance(data, dict) else None
    if stored and isinstance(data, dict) and isinstance(rotated := data.get("refresh_token"), str) and rotated:
        # The provider may have ended the old token. Keep the new one before anything else can fail.
        _replace_secret(stored, rotated)
    if not isinstance(token, str) or not re.fullmatch(r"[\x21-\x7e]{1,8192}", token) or str(
            data.get("token_type", "bearer")).lower() != "bearer":
        raise ValueError("expected a bearer access token")
    lifetime = data.get("expires_in")
    if type(lifetime) is int and lifetime > 60 and not scoped():
        _ACCESS[prefix, client_id] = token, time.monotonic() + lifetime - 60
    return token


def _replace_secret(path: str, value: str) -> None:
    import tempfile

    descriptor, name = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)))  # readable by its owner only
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(value)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    except BaseException:
        os.unlink(name)
        raise


class Pages:
    """Page or offset arguments for sources without cursors. A short page ends the read."""

    def __init__(self, case: dict, args: dict, feed):
        spec = case.get("page")
        self.active = spec is not None
        if not self.active:
            return
        if (not isinstance(spec, dict) or set(spec) != {"arg", "start", "step", "size"}
                or not isinstance(spec["arg"], str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", spec["arg"])
                or any(type(spec[k]) is not int for k in ("start", "step", "size"))
                or spec["start"] not in (0, 1) or not 1 <= spec["step"] <= 1000 or not 1 <= spec["size"] <= 1000
                or spec["step"] not in (1, spec["size"]) or feed.next_cursor or spec["arg"] in args):
            raise ValueError("review the page argument, start, step and size")
        self.arg, self.step, self.size = spec["arg"], spec["step"], spec["size"]
        args[self.arg] = spec["start"]

    def advance(self, args: dict, count: int) -> bool:
        if count > self.size:
            raise ValueError("page is larger than its reviewed size")
        args[self.arg] += self.step
        return count == self.size
