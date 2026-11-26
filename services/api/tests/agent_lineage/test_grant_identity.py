"""Verified grants for signed-in users whose user id differs from their entity id (C4)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from actions.agent_lineage import routes as R
from actions.agent_lineage import service as S
from actions.agent_lineage.repository import PrincipalBindingRepository

T = "tenant-grants"


@pytest.fixture(autouse=True)
def _clean():
    PrincipalBindingRepository()._store.clear()  # noqa: SLF001
    yield
    PrincipalBindingRepository()._store.clear()  # noqa: SLF001


def _row(**kw):
    return {"tenant_id": T, "delegation_id": "d1", "grantor_entity_id": "ent-alice",
            "grantee_entity_id": "agent-1", "scope": {}, **kw}


def test_self_asserted_and_identity_bound_grants_verify_and_others_do_not():
    assert S.authority_from_delegation(T, _row(asserted_by_entity_id="ent-alice")).verified is True
    assert S.authority_from_delegation(T, _row(asserted_by_entity_id="user-42")).verified is False
    bound = {"user-42": frozenset({"ent-alice"})}
    assert S.authority_from_delegation(T, _row(asserted_by_entity_id="user-42"), bound).verified is True
    # Bound to someone else: still a declaration.
    other = {"user-42": frozenset({"ent-bob"})}
    assert S.authority_from_delegation(T, _row(asserted_by_entity_id="user-42"), other).verified is False


async def test_only_proof_strength_aether_user_bindings_count():
    repo = PrincipalBindingRepository()
    await repo.insert("b1", {"tenant_id": T, "kind": "claim", "namespace": "aether_user", "claim_ref": "user-42",
                             "principal_entity_id": "ent-alice", "evidence_class": "DETERMINISTIC_BINDING"})
    await repo.insert("b2", {"tenant_id": T, "kind": "claim", "namespace": "aether_user", "claim_ref": "user-7",
                             "principal_entity_id": "ent-carol", "evidence_class": "TENANT_DECLARED"})
    await repo.insert("b3", {"tenant_id": "other", "kind": "claim", "namespace": "aether_user",
                             "claim_ref": "user-42", "principal_entity_id": "ent-x",
                             "evidence_class": "DETERMINISTIC_BINDING"})
    identities = await S._authenticated_user_identities(T)  # noqa: SLF001
    assert identities == {"user-42": frozenset({"ent-alice"})}


class _Users:
    def __init__(self, user):
        self.user = user

    async def find_by_id(self, _uid):
        return self.user


def _request(user_id="user-42"):
    tenant = SimpleNamespace(tenant_id=T, user_id=user_id, require_permission=lambda p: None)
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant, request_id="r"))


async def test_bind_self_resolves_the_verified_email_server_side(monkeypatch):
    monkeypatch.setattr("repositories.repos.UserRepository",
                        lambda: _Users({"tenant_id": T, "email": "a@example.test", "email_verified": True}))
    seen = {}

    async def resolve(request, tenant_id, email):
        seen["email"] = email
        return "ent-alice"
    monkeypatch.setattr(R, "_resolve_email_entity", resolve)
    monkeypatch.setattr(R, "_tenant_id", lambda request: T)
    body = await R.bind_signed_in_user(_request())
    data = body["data"]
    assert seen["email"] == "a@example.test"
    assert data["principal_entity_id"] == "ent-alice" and data["evidence_class"] == "DETERMINISTIC_BINDING"
    assert data["namespace"] == "aether_user" and data["claim_ref"] == "user-42"
    assert (await S._authenticated_user_identities(T)) == {"user-42": frozenset({"ent-alice"})}  # noqa: SLF001


async def test_bind_self_refuses_api_keys_unverified_email_and_unresolved(monkeypatch):
    from shared.common.common import BadRequestError, NotFoundError

    monkeypatch.setattr(R, "_tenant_id", lambda request: T)
    with pytest.raises(BadRequestError):
        await R.bind_signed_in_user(_request(user_id=None))
    monkeypatch.setattr("repositories.repos.UserRepository",
                        lambda: _Users({"tenant_id": T, "email": "a@example.test", "email_verified": False}))
    with pytest.raises(BadRequestError):
        await R.bind_signed_in_user(_request())
    monkeypatch.setattr("repositories.repos.UserRepository",
                        lambda: _Users({"tenant_id": T, "email": "a@example.test", "email_verified": True}))

    async def nothing(*a):
        return None
    monkeypatch.setattr(R, "_resolve_email_entity", nothing)
    with pytest.raises(NotFoundError):
        await R.bind_signed_in_user(_request())
