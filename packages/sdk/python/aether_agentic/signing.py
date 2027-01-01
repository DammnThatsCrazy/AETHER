"""Short-lived request tokens for providers that sign with a private key. The key never leaves this process."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time

from aether_agentic.settings import settings


def _part(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _private_key(material: str):
    """A PEM key, or the base64 seed and public key that Coinbase issues for Ed25519."""
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    # A PEM pasted into one environment line often keeps its line breaks as \n.
    text = material.replace("\\n", "\n").strip()
    if block := re.search(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)(.+?)(-----END [A-Z ]*PRIVATE KEY-----)", text, re.DOTALL):
        # A single-line field drops the line breaks, so they are made again.
        body = "".join(block[2].split())
        text = "\n".join([block[1], *(body[at:at + 64] for at in range(0, len(body), 64)), block[3]])
        key = load_pem_private_key(text.encode(), password=None)
    else:
        raw = base64.b64decode(text, validate=True)
        if len(raw) != 64:
            raise ValueError("unsupported private key")
        key = ed25519.Ed25519PrivateKey.from_private_bytes(raw[:32])
    if isinstance(key, ec.EllipticCurvePrivateKey) and key.curve.name == "secp256r1":
        return "ES256", key
    if isinstance(key, ed25519.Ed25519PrivateKey):
        return "EdDSA", key
    if isinstance(key, rsa.RSAPrivateKey) and key.key_size >= 2048:
        return "RS256", key
    raise ValueError("unsupported private key")


def signed_token(material: str, claims: dict, header: dict | None = None) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    algorithm, key = _private_key(material)
    head = {"alg": algorithm, "typ": "JWT", **(header or {})}
    message = ".".join(_part(json.dumps(part, separators=(",", ":")).encode()) for part in (head, claims))
    if algorithm == "ES256":
        r, s = decode_dss_signature(key.sign(message.encode(), ec.ECDSA(hashes.SHA256())))
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    elif algorithm == "RS256":
        signature = key.sign(message.encode(), padding.PKCS1v15(), hashes.SHA256())
    else:
        signature = key.sign(message.encode())
    return message + "." + _part(signature)


def coinbase_headers(method: str, path: str) -> dict[str, str]:
    """Sign one request with the account's key, or use a token that the operator already made."""
    name = settings.get("COINBASE_KEY_NAME")
    if not name:
        return {"Authorization": "Bearer " + settings["COINBASE_VIEW_JWT"]}
    now = int(time.time())
    claims = {"sub": name, "iss": "cdp", "nbf": now, "exp": now + 120, "uri": f"{method} api.coinbase.com{path}"}
    token = signed_token(settings["COINBASE_PRIVATE_KEY"], claims, {"kid": name, "nonce": secrets.token_hex(16)})
    return {"Authorization": "Bearer " + token}


def fireblocks_headers(target: str) -> dict[str, str]:
    """A token for one GET without a body. ``target`` is the path with its query."""
    now, key = int(time.time()), settings["FIREBLOCKS_API_KEY"]
    claims = {"uri": target, "nonce": secrets.token_hex(16), "iat": now, "exp": now + 30, "sub": key,
              "bodyHash": hashlib.sha256(b"").hexdigest()}
    return {"X-API-Key": key, "Authorization": "Bearer " + signed_token(settings["FIREBLOCKS_PRIVATE_KEY"], claims)}
