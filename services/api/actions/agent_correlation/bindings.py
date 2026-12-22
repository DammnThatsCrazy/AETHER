"""Account bindings derived from verified provider connections.

A binding scopes provider object IDs to an account. Where the tenant has a
verified connection for a provider family, the binding comes from it and
carries the provider account record as its ``verification_ref``; a match on an
object scoped that way is a deterministic binding. Where it does not, a
binding can only come from the tenant's declaration and carries no
verification, so a match on it is graded ``TENANT_DECLARED``.

The verification rule is the provider runtime's own (``object_refs``): the
account and its connection belong to the tenant, share the provider identity,
the connection was verified and is not revoked or failed, the account is one
the connection selected, and its external ID and realm are recorded.

Venue wallets (Hyperliquid, Polymarket) have no provider connection to verify.
For them the verification is a wallet-signature proof: an active
``wallet_proof`` venue account link whose ``wallet_ownership_verified``
evidence is still active, belongs to this tenant, hashes to the link's address
and namespace, and is bound to the link's subject. The evidence is re-checked
on every read, so a revoked proof or link falls back to the tenant's
declaration. An unreadable link or evidence store verifies nothing.

When a family has verified accounts, a request or declaration naming another
account of that family is rejected: a caller cannot scope records to an
account the tenant never verified by naming it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from actions.agent_correlation.mappers._common import VENUE_FAMILIES, AccountBinding, MappingError
from shared.integration_contracts.identity import parse_identity
from shared.integration_contracts.lifecycle import ConnectionState

_REALMS = ("live", "test")
_UNUSABLE_STATES = frozenset({
    ConnectionState.REVOKED,
    ConnectionState.DISABLED,
    ConnectionState.FAILED,
    ConnectionState.REAUTHORIZATION_REQUIRED,
    ConnectionState.DEPRECATED,
    ConnectionState.UNSUPPORTED,
})


async def verified_wallet_proof(evidence_repo: Any, tenant_id: str, link: Any) -> bool:
    """Whether a venue link is backed by a live wallet-signature proof.

    The one rule every reader of wallet control applies: an active
    ``wallet_proof`` link of this tenant whose ``wallet_ownership_verified``
    evidence is still active and unexpired, hashes to the link's address and namespace, and
    is bound to the link's subject. Any unreadable part verifies nothing.
    """
    from identity.identity.hashing import decrypt_wallet_subject_binding, hash_wallet
    from identity.identity.models import VerificationEvidenceStatus, VerificationEvidenceType
    from shared.common.common import parse_iso, utc_now

    try:
        method = str(getattr(link.method, "value", link.method))
        if (
            link.tenant_id != tenant_id
            or method != "wallet_proof"
            or str(getattr(link.status, "value", link.status)) != "active"
            or not link.proof_evidence_id
        ):
            return False
        namespace = (link.chain_namespace or "eip155").lower()
        row = await evidence_repo.get_for_tenant(tenant_id, link.proof_evidence_id)
        if (
            not isinstance(row, Mapping)
            or row.get("tenant_id", tenant_id) != tenant_id
            or row.get("evidence_type") != VerificationEvidenceType.WALLET_OWNERSHIP_VERIFIED.value
            or row.get("status") != VerificationEvidenceStatus.ACTIVE.value
            or row.get("identifier_hash") != hash_wallet(link.account_ref, namespace)
        ):
            return False
        expires_at = row.get("expires_at")
        # A stored ``active`` status can outlive its expiry; a malformed
        # expiry raises and fails closed below.
        if expires_at and utc_now() >= parse_iso(str(expires_at)):
            return False
        ciphertext = str(row.get("subject_hint_ciphertext") or "")
        bound = decrypt_wallet_subject_binding(ciphertext, tenant_id) if ciphertext else ""
    except Exception:  # noqa: BLE001 - unreadable evidence or binding verifies nothing
        return False
    return bool(bound) and bound == link.subject_id


@dataclass
class ResolvedBindings:
    defaults: dict[str, AccountBinding] = field(default_factory=dict)
    verified: dict[tuple[str, str], AccountBinding] = field(default_factory=dict)

    def describe(self) -> list[dict[str, Any]]:
        rows = []
        for family, binding in sorted(self.defaults.items()):
            rows.append({
                "provider_family": family,
                "source_account_realm": binding.source_account_realm,
                "verified": binding.verified,
                "binding_source": (
                    "wallet_proof"
                    if str(binding.verification_ref or "").startswith(WALLET_PROOF_REF_PREFIX)
                    else "verified_connection" if binding.verified else "tenant_declared"
                ),
            })
        return rows


def _parse_requested(raw: Optional[Mapping[str, Any]]) -> dict[str, AccountBinding]:
    out: dict[str, AccountBinding] = {}
    for family, value in (raw or {}).items():
        if not isinstance(value, Mapping) or not str(value.get("source_account_key") or "").strip():
            raise MappingError(f"account binding for {family!r} needs source_account_key")
        realm = str(value.get("source_account_realm") or "live")
        if realm not in _REALMS:
            raise MappingError("source_account_realm must be live or test")
        out[str(family)] = AccountBinding(str(value["source_account_key"]).strip(), realm)
    return out


def verified_in_other_realm(verified: Mapping[tuple[str, str, str], AccountBinding], family: str,
                            account_key: str, realm: str) -> bool:
    """True when ``account_key`` is verified for ``family`` only in another realm."""
    return any(f == family and k == account_key and r != realm for f, r, k in verified)


# Wallet-proof venue accounts verify the mainnet (live) realm only.
WALLET_PROOF_REALM = "live"
WALLET_PROOF_REF_PREFIX = "venue_account_link:"


class BindingResolver:
    def __init__(
        self,
        *,
        accounts: Any = None,
        connections: Any = None,
        declared: Any = None,
        venue_links: Any = None,
        evidence: Any = None,
    ) -> None:
        self._accounts = accounts
        self._connections = connections
        self._declared = declared
        self._venue_links = venue_links
        self._evidence = evidence

    def _venue_link_service(self) -> Any:
        if self._venue_links is None:
            from value.derivatives.account_links import VenueAccountLinkService

            self._venue_links = VenueAccountLinkService()
        return self._venue_links

    def _evidence_repo(self) -> Any:
        if self._evidence is None:
            from identity.identity.verification_repository import VerificationEvidenceRepository

            self._evidence = VerificationEvidenceRepository()
        return self._evidence

    async def wallet_proven_accounts(self, tenant_id: str) -> dict[tuple[str, str, str], AccountBinding]:
        """Venue wallets verified by an active wallet-signature proof, keyed like ``verified_accounts``."""
        out: dict[tuple[str, str, str], AccountBinding] = {}
        for family in VENUE_FAMILIES:
            try:
                links = await self._venue_link_service().list_links(tenant_id, venue=family, active_only=True)
            except Exception:  # noqa: BLE001 - an unreadable link store verifies nothing
                continue
            for link in links:
                if link.venue != family or not await verified_wallet_proof(
                    self._evidence_repo(), tenant_id, link,
                ):
                    continue
                key = link.account_ref.strip().lower()
                out.setdefault((family, WALLET_PROOF_REALM, key), AccountBinding(
                    source_account_key=key,
                    source_account_realm=WALLET_PROOF_REALM,
                    verification_ref=f"{WALLET_PROOF_REF_PREFIX}{link.link_id}",
                ))
        return out

    def _account_repo(self) -> Any:
        if self._accounts is None:
            from connectors.provider_runtime.acquisition import ProviderAccountRepository

            self._accounts = ProviderAccountRepository()
        return self._accounts

    def _connection_repo(self) -> Any:
        if self._connections is None:
            from connectors.provider_runtime.connection import ProviderConnectionRepository

            self._connections = ProviderConnectionRepository()
        return self._connections

    async def verified_accounts(self, tenant_id: str) -> dict[tuple[str, str, str], AccountBinding]:
        """Verified bindings keyed ``(family, realm, account_key)``: one provider
        account ID can be verified in both the live and the test realm."""
        out: dict[tuple[str, str, str], AccountBinding] = {}
        for connection in await self._connection_repo().list_for_tenant(tenant_id, limit=200):
            if (
                connection.tenant_id != tenant_id
                or not connection.last_verified_at
                or connection.state in _UNUSABLE_STATES
            ):
                continue
            try:
                family = str(parse_identity(connection.provider_identity).family)
            except Exception:  # noqa: BLE001 - an unparseable identity is simply not a verified scope
                continue
            for selected in connection.selected_accounts:
                account = await self._account_repo().find(f"{connection.connection_id}:{selected}")
                if account is None:
                    continue
                realm = account.metadata.get("source_account_realm")
                if not all((
                    account.tenant_id == tenant_id,
                    account.connection_id == connection.connection_id,
                    account.provider_identity == connection.provider_identity,
                    bool(account.external_id),
                    realm in _REALMS,
                )):
                    continue
                out[(family, str(realm), str(account.external_id))] = AccountBinding(
                    source_account_key=str(account.external_id),
                    source_account_realm=str(realm),
                    verification_ref=account.account_id,
                )
        for key, binding in (await self.wallet_proven_accounts(tenant_id)).items():
            out.setdefault(key, binding)
        return out

    async def resolve(self, tenant_id: str, requested: Optional[Mapping[str, Any]] = None) -> ResolvedBindings:
        verified = await self.verified_accounts(tenant_id)
        families_verified: dict[str, list[AccountBinding]] = {}
        for (family, _realm, _key), binding in verified.items():
            families_verified.setdefault(family, []).append(binding)

        declared: dict[str, AccountBinding] = {}
        if self._declared is not None:
            declared = await self._declared.all_for(tenant_id)

        def scoped(family: str, candidate: AccountBinding, *, strict: bool) -> Optional[AccountBinding]:
            match = verified.get((family, candidate.source_account_realm, candidate.source_account_key))
            if match is not None:
                return match
            if verified_in_other_realm(verified, family, candidate.source_account_key,
                                       candidate.source_account_realm):
                raise MappingError(f"{family} account is verified for a different realm")
            if family in families_verified:
                if strict:
                    raise MappingError(f"{family} account is not a verified connection for this tenant")
                return None  # a stale declaration never overrides verified scope
            return candidate

        defaults: dict[str, AccountBinding] = {
            family: accounts[0] for family, accounts in families_verified.items() if len(accounts) == 1
        }
        for family, binding in declared.items():
            chosen = scoped(family, binding, strict=False)
            if chosen is not None:
                defaults[family] = chosen
        for family, binding in _parse_requested(requested).items():
            chosen = scoped(family, binding, strict=True)
            if chosen is not None:
                defaults[family] = chosen
        return ResolvedBindings(defaults=defaults, verified=verified)
