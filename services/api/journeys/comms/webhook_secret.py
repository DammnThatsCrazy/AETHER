"""Tenant communications webhook signing secret (credential authority).

``POST /v1/comms/webhook`` verifies ``X-Aether-Signature`` against this
tenant's secret: provider ``comms_webhook``, slot ``webhook_signing_secret``
(declared in :mod:`journeys.comms.credential_slots`). The secret is minted
server-side and returned once to the tenant admin who rotates it; it is never
stored outside the authority, logged, or echoed again.
"""

from __future__ import annotations

import os

from shared.common.common import NotFoundError
from shared.logger.logger import get_logger

logger = get_logger("aether.comms.webhook_secret")

PROVIDER = "comms_webhook"
SLOT = "webhook_signing_secret"


class WebhookSecretUnavailable(RuntimeError):
    """The credential authority could not be read. Callers fail closed: a
    delivery is never accepted unsigned because the authority was down."""


def credential_environment() -> str:
    env = os.getenv("AETHER_ENV", "local").strip().lower()
    return "live" if env in ("production", "prod") else "sandbox"


async def rotate_secret(tenant_id: str, *, actor: str) -> str:
    """Mint a fresh signing secret, store it (rotating with overlap when one
    exists) and return it. The caller shows it to the admin exactly once."""
    from connectors.providers.credentials.authority import credential_authority
    from governance.security.integration_security import generate_webhook_secret

    env = credential_environment()
    secret = generate_webhook_secret()
    try:
        existing = await credential_authority.get_active_secret(tenant_id, PROVIDER, env, SLOT)
    except NotFoundError:
        existing = None
    if existing is None:
        pending = await credential_authority.create_pending(
            tenant_id, PROVIDER, env, SLOT, secret, created_by=actor
        )
        await credential_authority.activate(
            tenant_id, PROVIDER, env, SLOT,
            credential_version=int(pending["credential_version"]), actor=actor,
        )
    else:
        await credential_authority.rotate(tenant_id, PROVIDER, env, SLOT, secret, actor=actor)
    return secret


async def verification_secrets(tenant_id: str) -> list[str]:
    """Active plus in-overlap previous secrets; empty when none is configured.

    Raises :class:`WebhookSecretUnavailable` when the authority is unreachable.
    """
    from connectors.providers.credentials.authority import credential_authority

    try:
        return await credential_authority.get_verification_secrets(
            tenant_id, PROVIDER, credential_environment(), SLOT
        )
    except NotFoundError:
        return []
    except Exception as exc:  # noqa: BLE001 - classified, never swallowed as "absent"
        logger.warning(
            "comms webhook secret resolution failed tenant=%s: %s", tenant_id, type(exc).__name__
        )
        raise WebhookSecretUnavailable("communications webhook secret is unavailable") from exc
