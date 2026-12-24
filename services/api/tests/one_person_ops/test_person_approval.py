"""Only a signed-in person may approve an agent's graph change or release its stop.

A credential with no person behind it could otherwise propose a change and
approve it itself. Uses the real TenantContext, so an admin key is covered too.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest

from actions.agent import mutation_commit
from actions.agent.routes import (
    KillSwitchAction,
    MutationActionRequest,
    ReviewDecision,
    _runtime_repo,
    approve_review_batch,
    quarantine_batch,
    reapprove_batch,
    reject_review_batch,
    resolve_repair,
    rollback_committed_mutation,
    toggle_kill_switch,
)
from shared.auth.auth import JWTHandler, Role, TenantContext, _build_context_from_key_data
from shared.common.common import ForbiddenError

from .conftest import tenant_id

PERMISSIONS = ["agent:manage", "agent:approve", "agent:run_update"]
MUTATION = {
    "mutation_class": 4,
    "target": {"kind": "vertex", "vertex_type": "Company", "vertex_id": "v-person"},
    "diff": {"properties": {"name": "Changed"}},
}


def _token(tenant: str, **claims) -> TenantContext:
    return JWTHandler(secret="x" * 32).extract_context(
        {"tenant_id": tenant, "permissions": PERMISSIONS, **claims}
    )


NOT_A_PERSON = {
    "api_key": lambda t: _build_context_from_key_data({"tenant_id": t, "permissions": PERMISSIONS}),
    "admin_api_key": lambda t: _build_context_from_key_data({"tenant_id": t, "role": "admin"}),
    "service_credential": lambda t: TenantContext(
        tenant_id=t, role=Role.EDITOR, permissions=PERMISSIONS, credential_class="service_credential"),
    "service_credential_naming_a_user": lambda t: TenantContext(
        tenant_id=t, user_id="user-1", permissions=PERMISSIONS, credential_class="service_credential"),
    "connected_agent": lambda t: TenantContext(
        tenant_id=t, user_id="user-1", permissions=PERMISSIONS, credential_class="mcp_oauth"),
    "service_token": lambda t: _token(t, sub="worker-1", role="service"),
    "token_without_a_person": lambda t: _token(t),
}
PERSON = {
    "session": lambda t: TenantContext(
        tenant_id=t, user_id="user-1", permissions=PERMISSIONS, credential_class="human_session"),
    "login_token": lambda t: _token(t, sub="user-1"),
}


def _request(context: TenantContext) -> SimpleNamespace:
    return SimpleNamespace(state=SimpleNamespace(tenant=context, request_id="req-1"), headers={})


class _Graph:
    def __init__(self) -> None:
        self.written: list[str] = []

    async def upsert_vertex(self, vertex):
        self.written.append(vertex.vertex_id)
        return vertex.vertex_id


@pytest.fixture()
def graph(monkeypatch) -> _Graph:
    fake = _Graph()
    monkeypatch.setattr(mutation_commit, "_graph_client", lambda: fake)
    return fake


async def _batch(tenant: str) -> tuple[str, str]:
    batch = await _runtime_repo.create_review_batch(tenant, "", [MUTATION], "worker-1", "req-1")
    return batch["batch_id"], batch["mutation_ids"][0]


@pytest.mark.parametrize("credential", NOT_A_PERSON)
async def test_only_a_person_approves(credential, review_commit_enabled, graph):
    tenant = tenant_id()
    batch_id, mutation_id = await _batch(tenant)
    with pytest.raises(ForbiddenError, match="signed-in person"):
        await approve_review_batch(batch_id, ReviewDecision(), _request(NOT_A_PERSON[credential](tenant)))
    assert (await _runtime_repo.review_batches.get(batch_id))["status"] == "pending"
    assert (await _runtime_repo.staged_mutations.get(mutation_id))["status"] == "staged"
    assert graph.written == []


@pytest.mark.parametrize("credential", NOT_A_PERSON)
async def test_only_a_person_reapproves(credential, review_commit_enabled, graph):
    tenant = tenant_id()
    batch_id, mutation_id = await _batch(tenant)
    await _runtime_repo.quarantine_review_batch(tenant, batch_id, "user-1", "hold", "req-1")
    with pytest.raises(ForbiddenError, match="signed-in person"):
        await reapprove_batch(batch_id, ReviewDecision(), _request(NOT_A_PERSON[credential](tenant)))
    assert (await _runtime_repo.staged_mutations.get(mutation_id))["status"] == "quarantined"
    assert graph.written == []


@pytest.mark.parametrize("credential", NOT_A_PERSON)
async def test_only_a_person_rolls_back_or_closes_a_repair(credential, review_commit_enabled):
    tenant = tenant_id()
    request = _request(NOT_A_PERSON[credential](tenant))
    with pytest.raises(ForbiddenError, match="signed-in person"):
        await rollback_committed_mutation("mut-1", MutationActionRequest(), request)
    with pytest.raises(ForbiddenError, match="signed-in person"):
        await resolve_repair("repair-1", MutationActionRequest(), request)


@pytest.mark.parametrize("credential", PERSON)
async def test_a_person_approves_and_is_named(credential, graph):
    tenant = tenant_id()
    batch_id, mutation_id = await _batch(tenant)
    result = await approve_review_batch(batch_id, ReviewDecision(), _request(PERSON[credential](tenant)))
    assert result["data"]["status"] == "approved"
    assert (await _runtime_repo.staged_mutations.get(mutation_id))["approved_by"] == "user-1"


async def test_a_person_still_needs_the_permission():
    tenant = tenant_id()
    batch_id, _ = await _batch(tenant)
    context = TenantContext(tenant_id=tenant, user_id="user-1", credential_class="human_session")
    with pytest.raises(ForbiddenError, match="agent:approve"):
        await approve_review_batch(batch_id, ReviewDecision(), _request(context))


async def test_a_key_may_still_stop_work(review_commit_enabled):
    """Rejecting and quarantining only ever stop a change."""
    tenant = tenant_id()
    request = _request(NOT_A_PERSON["api_key"](tenant))
    rejected, _ = await _batch(tenant)
    held, _ = await _batch(tenant)
    assert (await reject_review_batch(rejected, ReviewDecision(), request))["data"]["status"] == "rejected"
    assert (await quarantine_batch(held, MutationActionRequest(), request))["data"]["status"] == "quarantined"


def _admin(credential: str, tenant: str) -> TenantContext:
    """The same credential, holding every permission."""
    return dataclasses.replace(
        {**NOT_A_PERSON, **PERSON}[credential](tenant), permissions=[*PERMISSIONS, "admin"])


@pytest.mark.parametrize("credential", NOT_A_PERSON)
async def test_a_key_can_stop_the_agent_but_not_release_it(credential):
    tenant = tenant_id()
    request = _request(_admin(credential, tenant))
    await toggle_kill_switch(KillSwitchAction(action="engage", reason="incident"), request)
    with pytest.raises(ForbiddenError, match="signed-in person"):
        await toggle_kill_switch(KillSwitchAction(action="release"), request)
    state = await _runtime_repo.get_kill_switch(tenant)
    assert state["enabled"] is True and state["reason"] == "incident"


@pytest.mark.parametrize("credential", PERSON)
async def test_a_person_releases_the_stop_and_is_named(credential):
    tenant = tenant_id()
    request = _request(_admin(credential, tenant))
    await toggle_kill_switch(KillSwitchAction(action="engage"), request)
    await toggle_kill_switch(KillSwitchAction(action="release"), request)
    state = await _runtime_repo.get_kill_switch(tenant)
    assert state["enabled"] is False and state["updated_by"] == "user-1"


async def test_a_person_without_admin_cannot_release_the_stop():
    tenant = tenant_id()
    await _runtime_repo.set_kill_switch(tenant, True, "user-1", "incident", "req-1")
    with pytest.raises(ForbiddenError, match="admin"):
        await toggle_kill_switch(KillSwitchAction(action="release"), _request(PERSON["session"](tenant)))
    assert (await _runtime_repo.get_kill_switch(tenant))["enabled"] is True


# ── A graph change the integrity checks hold ─────────────────────────────────


@pytest.fixture()
def released(monkeypatch) -> list:
    """What the integrity service was told, in order."""
    from intelligence.cis import routes as cis

    told: list = []

    class Producer:
        async def publish(self, event):
            told.append((event.payload["mutation_id"], event.payload.get("approved_by")))

    monkeypatch.setattr(cis, "get_producer", Producer)
    return told


async def _release_held(context: TenantContext):
    from intelligence.cis.routes import ApproveRequest, approve_mutation

    return await approve_mutation(_request(context), "mut-1", ApproveRequest(reason="checked"))


@pytest.mark.parametrize("credential", NOT_A_PERSON)
async def test_only_a_person_releases_a_held_change(credential, released):
    with pytest.raises(ForbiddenError, match="signed-in person"):
        await _release_held(_admin(credential, tenant_id()))
    assert released == []


@pytest.mark.parametrize("credential", PERSON)
async def test_a_person_who_may_approve_releases_a_held_change_and_is_named(credential, released):
    assert (await _release_held(PERSON[credential](tenant_id())))["status"] == "approved"
    assert released == [("mut-1", "user-1")]


async def test_a_person_who_may_not_approve_cannot_release_a_held_change(released):
    reader = dataclasses.replace(PERSON["session"](tenant_id()), permissions=["read", "write"])
    with pytest.raises(ForbiddenError, match="agent:approve"):
        await _release_held(reader)
    assert released == []


async def test_holding_a_change_needs_write_but_not_a_person(released):
    from intelligence.cis.routes import QuarantineRequest, quarantine_mutation

    key = NOT_A_PERSON["api_key"](tenant_id())
    with pytest.raises(ForbiddenError, match="write"):
        await quarantine_mutation(
            _request(dataclasses.replace(key, permissions=["read"])), "mut-1", QuarantineRequest())
    await quarantine_mutation(
        _request(dataclasses.replace(key, permissions=["write"])), "mut-1", QuarantineRequest())
    assert released == [("mut-1", None)]
