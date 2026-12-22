"""Communications credential slot declarations (static, server-owned).

The credential authority's slot registry merges these with every other slot
source, so the tenant's inbound communications webhook signing secret lives in
the same durable, KMS-encrypted, versioned authority as every provider
credential: never in an environment variable, a request header or the
authenticated tenant context.

Provider declared here:

* ``comms_webhook`` (domain ``webhooks``): the HMAC secret that verifies
  ``X-Aether-Signature`` on ``POST /v1/comms/webhook``. Overlap rotation, so a
  sender signing with the previous secret keeps verifying during the rotation
  window. A configured secret makes signatures mandatory for every delivery,
  and only a verified delivery may carry a typed participant roster.
"""

from __future__ import annotations

from connectors.providers.credentials.schema import CredentialDomain

COMMS_SLOT_DECLARATIONS: dict[str, tuple[dict, ...]] = {
    "comms_webhook": (
        dict(
            slot_name="webhook_signing_secret",
            domain=CredentialDomain.WEBHOOKS,
            display_name="Communications webhook signing secret",
            purpose=(
                "Verify the HMAC signature (X-Aether-Signature) of inbound "
                "POST /v1/comms/webhook deliveries; required for typed "
                "participant rosters. Rotation keeps a bounded overlap window."
            ),
            secret_type="hmac_secret",
            required=False,
            required_for=("webhook_verification",),
            scope_policy="verify_only",
            needs_endpoint=False,
            validation_strategy="signature_selfcheck",
            rotation_policy="overlap",
            sensitive=True,
        ),
    ),
}


def declared_slots() -> dict[str, tuple[dict, ...]]:
    return COMMS_SLOT_DECLARATIONS
