"""Per-run pass for agent workers.

One worker takes jobs from queues every tenant shares, so it holds no tenant
credential of its own. The API puts a signed pass in each job; the worker shows
it to ask about a stop and to report on that run. A pass names one tenant and
one run, and the middleware admits it to that run's two worker routes only.

It is deliberately not a JWT and has its own signing key, so a pass can never
be read as a login token, nor a login token as a pass.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from config.settings import settings
from shared.common.common import UnauthorizedError

PREFIX = "arp_"
CREDENTIAL_CLASS = "agent_run_pass"

# Long enough to wait in a backed-up queue and then retry. A run that has ended
# is refused by its own state long before this.
TTL_SECONDS = 6 * 60 * 60

_KEY_PURPOSE = b"aether.agent-run-pass.v1"


def _sign(secret: str, body: str) -> str:
    key = hmac.new(secret.encode(), _KEY_PURPOSE, hashlib.sha256).digest()
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def issue(tenant_id: str, run_id: str) -> str:
    claims = {"tenant_id": tenant_id, "run_id": run_id, "exp": int(time.time()) + TTL_SECONDS}
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"{PREFIX}{body}.{_sign(settings.auth.jwt_secret, body)}"


def verify(token: str) -> tuple[str, str]:
    """The ``(tenant_id, run_id)`` a pass speaks for, or ``UnauthorizedError``."""
    body, _, signature = token.removeprefix(PREFIX).partition(".")
    secrets = [s for s in (settings.auth.jwt_secret, settings.auth.jwt_secret_previous) if s]
    # Compared as bytes: compare_digest refuses non-ASCII text.
    if not any(hmac.compare_digest(_sign(s, body).encode(), signature.encode()) for s in secrets):
        raise UnauthorizedError("Agent run pass is invalid")
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    if claims["exp"] <= time.time():
        raise UnauthorizedError("Agent run pass has expired")
    return claims["tenant_id"], claims["run_id"]
