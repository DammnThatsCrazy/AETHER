"""What Kyber's approve, review and key buttons rely on.

A button is drawn from a capability name, so the name has to be one the server
grants. Behind it, an operator acts only in the tenant they opened, is told when
a fresh sign-in is what is missing, and a revoked key stops working at once.
"""
from __future__ import annotations

import contextlib
import copy
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from test_kyber_tenant_cases import BASE, OTHER, TENANT, World, world  # noqa: F401

WEB = Path(__file__).resolve().parents[2] / "apps" / "kyber-web" / "src"
HELD = f"{BASE}/held-changes"


class Pool:
    """The two CIS tables, for the statements the routes run."""

    def __init__(self) -> None:
        self.rows = [
            {"mutation_id": "mut-1", "tenant_id": TENANT, "status": "quarantined", "risk_band": "high"},
            {"mutation_id": "mut-2", "tenant_id": TENANT, "status": "released", "risk_band": "low"},
            {"mutation_id": "mut-3", "tenant_id": OTHER, "status": "quarantined", "risk_band": "high"},
        ]
        self.approvals: list[tuple[Any, ...]] = []
        self.failing = ""

    @contextlib.asynccontextmanager
    async def acquire(self):
        yield self

    @contextlib.asynccontextmanager
    async def transaction(self):
        before = copy.deepcopy((self.rows, self.approvals))
        try:
            yield
        except BaseException:
            self.rows, self.approvals = before
            raise

    async def fetch(self, _sql: str, tenant: str, *_: Any) -> list[dict[str, Any]]:
        return [r for r in self.rows if r["tenant_id"] == tenant]

    async def fetchrow(self, sql: str, *args: Any) -> Any:
        if sql.startswith("UPDATE"):
            found = next((r for r in self.rows if (r["mutation_id"], r["tenant_id"]) == args[-2:]), None)
            if found is None or ("status='quarantined' RETURNING" in sql and found["status"] != "quarantined"):
                return None
            if "held_by_kyber" in sql:
                kyber, held = args[-3], found.get("held_by_kyber", False)
                if "status='released'" in sql:
                    if held and not kyber:
                        return None
                    found["held_by_kyber"] = False
                else:
                    found["held_by_kyber"] = held or kyber
            found["status"] = re.search(r"status='(\w+)'", sql).group(1)
            return found
        if "COUNT" in sql:
            return {"cnt": len(await self.fetch(sql, *args))}
        return next((r for r in self.rows if (r["mutation_id"], r["tenant_id"]) == args), None)

    async def execute(self, sql: str, *args: Any) -> None:
        if self.failing == "history":
            raise OSError("database down")
        if sql.startswith("INSERT INTO cis_mutation_approvals"):
            self.approvals.append(args)
            return
        raise AssertionError(sql)


def tenant_as(permission: str) -> Any:
    """A request from the tenant's own side, by a signed-in person."""
    from shared.auth.auth import Role, TenantContext

    tenant = TenantContext(tenant_id=TENANT, user_id="user-1", role=Role.VIEWER, permissions=[permission])
    return SimpleNamespace(state=SimpleNamespace(tenant=tenant), headers={})


@pytest.fixture
def pool(monkeypatch: pytest.MonkeyPatch) -> Pool:
    from repositories import repos

    fake, real = Pool(), repos.get_pool

    async def get_pool() -> Any:
        # Only the CIS routes; sessions and scopes stay in the in-memory stores.
        cis = sys._getframe(1).f_globals["__name__"] == "intelligence.cis.routes"
        return fake if cis else await real()

    monkeypatch.setattr(repos, "get_pool", get_pool)
    return fake


def test_every_capability_the_web_app_names_is_one_the_server_grants():
    from governance.kyber.access.capabilities import ALL_CAPABILITY_IDS

    named: dict[str, str] = {}
    for path in WEB.rglob("*.ts*"):
        if "test" in path.relative_to(WEB).parts or ".test." in path.name:
            continue
        source = path.read_text(encoding="utf-8")
        for gate in re.findall(r"(?:[cC]apability|Capabilities)=(\"[^\"]+\"|\{[^}]*\})|\bhas(?:Any|All)?\(([^)]*)\)", source):
            for capability in re.findall(r"kyber\.[a-z_]+(?:\.[a-z_]+)+", " ".join(gate)):
                named[capability] = str(path.relative_to(WEB))
    assert len(named) >= 3, named
    assert {c: p for c, p in named.items() if c not in ALL_CAPABILITY_IDS} == {}


async def confirm(world: World, who: str = "ops") -> None:
    """What the Google re-check does: a short elevation and a new session token."""
    from governance.kyber.sessions.service import session_service
    from governance.kyber.sessions.step_up import step_up_service

    session, _ = await session_service.validate(world.tokens[who])
    _, world.tokens[who] = await step_up_service.grant_reauthenticated(
        session_id=session.session_id, operator_id=world.operators[who], google_subject=f"sub-{who}")


@pytest.mark.asyncio
async def test_a_held_change_is_released_only_in_an_opened_tenant_and_names_who(world: World, pool: Pool):
    approve = f"{HELD}/mut-1/approve"
    assert (await world.call("ops", "GET", HELD)).status_code == 403
    assert (await world.call("ops", "POST", approve, json={"reason": "checked"})).status_code == 403
    await world.enter("ops")
    listed = await world.call("ops", "GET", HELD)
    assert listed.status_code == 200, listed.text
    assert [m["mutation_id"] for m in listed.json()["data"]["mutations"]] == ["mut-1", "mut-2"]
    early = await world.call("ops", "POST", approve, json={"reason": "checked with the customer"})
    assert early.status_code == 403 and "step-up" in early.json()["detail"]
    await confirm(world)
    done = await world.call("ops", "POST", approve, json={"reason": "checked with the customer"})
    assert done.status_code == 200, done.text
    assert (await world.call("ops", "POST", approve, json={})).status_code == 422
    assert pool.rows[0]["status"] == "released"
    assert pool.approvals == [
        ("mut-1", TENANT, f"kyber:{world.operators['ops']}", "checked with the customer")]


@pytest.mark.asyncio
async def test_only_a_change_that_is_held_can_be_released(world: World, pool: Pool):
    await world.enter("ops")
    await confirm(world)
    for mutation, code in (("missing", 404), ("mut-3", 404), ("mut-2", 409)):
        got = await world.call("ops", "POST", f"{HELD}/{mutation}/approve", json={"reason": "checked"})
        assert got.status_code == code, (mutation, got.text)
    assert pool.approvals == []


@pytest.mark.asyncio
async def test_the_tenants_own_side_acts_only_on_a_change_it_has(world: World, pool: Pool):
    """A refused change is not released by approving it, and holding nothing is not a hold."""
    from intelligence.cis import routes as cis
    from shared.common.common import ConflictError
    from fastapi import HTTPException

    pool.rows.append({"mutation_id": "mut-4", "tenant_id": TENANT, "status": "rejected", "risk_band": "high"})
    person, body = tenant_as("agent:approve"), cis.ApproveRequest(reason="checked")
    for mutation in ("mut-2", "mut-4"):
        with pytest.raises(ConflictError):
            await cis.approve_mutation(person, mutation, body)
    for mutation in ("missing", "mut-3"):
        with pytest.raises(HTTPException) as refused:
            await cis.approve_mutation(person, mutation, body)
        assert refused.value.status_code == 404
        with pytest.raises(HTTPException) as refused:
            await cis.quarantine_mutation(tenant_as("write"), mutation, cis.QuarantineRequest())
        assert refused.value.status_code == 404
    assert pool.approvals == [] and [r["status"] for r in pool.rows] == [
        "quarantined", "released", "quarantined", "rejected"]
    assert (await cis.approve_mutation(person, "mut-1", body))["status"] == "approved"
    assert pool.approvals == [("mut-1", TENANT, "user-1", "checked")]


@pytest.mark.asyncio
@pytest.mark.parametrize("failing", ["history", "event"])
async def test_an_approval_that_fails_part_way_can_be_made_again(world: World, pool: Pool, failing, monkeypatch):
    from fastapi import HTTPException
    from intelligence.cis import routes as cis

    told: list[str] = []

    class Producer:
        async def publish(self, event: Any) -> None:
            if pool.failing == "event":
                raise OSError("queue down")
            told.append(event.payload["mutation_id"])

    monkeypatch.setattr(cis, "get_producer", Producer)
    person, body = tenant_as("agent:approve"), cis.ApproveRequest(reason="checked")
    pool.failing = failing
    with pytest.raises(HTTPException) as failed:
        await cis.approve_mutation(person, "mut-1", body)
    assert failed.value.status_code == 500
    assert pool.rows[0]["status"] == "quarantined" and pool.approvals == [] and told == []
    pool.failing = ""
    assert (await cis.approve_mutation(person, "mut-1", body))["status"] == "approved"
    assert pool.rows[0]["status"] == "released" and len(pool.approvals) == 1 and told == ["mut-1"]


@pytest.mark.asyncio
async def test_a_change_can_be_held_again_and_a_reader_can_do_neither(world: World, pool: Pool):
    await world.enter("auditor")
    assert (await world.call("auditor", "GET", HELD)).status_code == 200
    for act in ("approve", "quarantine"):
        got = await world.call("auditor", "POST", f"{HELD}/mut-2/{act}", json={"reason": "checked"})
        assert got.status_code == 403, got.text
    await world.enter("ops")
    held = await world.call("ops", "POST", f"{HELD}/mut-2/quarantine", json={"reason": "looks wrong"})
    assert held.status_code == 200, held.text
    assert pool.rows[1]["status"] == "quarantined"
    assert (await world.call("ops", "POST", f"{HELD}/nope/quarantine", json={"reason": "x"})).status_code == 404


@pytest.mark.asyncio
async def test_a_change_kyber_holds_is_released_only_by_kyber(world: World, pool: Pool):
    from intelligence.cis import routes as cis
    from shared.common.common import ForbiddenError

    person, writer = tenant_as("agent:approve"), tenant_as("write")
    body = cis.ApproveRequest(reason="checked")
    await world.enter("ops")
    await confirm(world)
    for mutation in ("mut-1", "mut-2"):  # one already held, one released before
        held = await world.call("ops", "POST", f"{HELD}/{mutation}/quarantine", json={"reason": "looks wrong"})
        assert held.status_code == 200, held.text
        # Holding it again does not make the hold the tenant's own.
        await cis.quarantine_mutation(writer, mutation, cis.QuarantineRequest())
        with pytest.raises(ForbiddenError, match="Kyber"):
            await cis.approve_mutation(person, mutation, body)
    assert pool.approvals == [] and [r["status"] for r in pool.rows[:2]] == ["quarantined"] * 2
    done = await world.call("ops", "POST", f"{HELD}/mut-1/approve", json={"reason": "checked"})
    assert done.status_code == 200, done.text
    # Once Kyber has released it, a hold the tenant places is the tenant's to lift.
    await cis.quarantine_mutation(writer, "mut-1", cis.QuarantineRequest())
    assert (await cis.approve_mutation(person, "mut-1", body))["status"] == "approved"


async def stage(tenant: str = TENANT, vertex: str = "u1") -> dict[str, Any]:
    from actions.agent.routes import _runtime_repo

    return await _runtime_repo.create_review_batch(
        tenant, "obj-1", [{"mutation_class": 2, "target": {"kind": "vertex", "vertex_type": "USER", "vertex_id": vertex},
                           "diff": {"properties": {"name": "Ann"}}}], "agent-1", "req-1")


@pytest.mark.asyncio
async def test_an_agents_proposed_changes_are_shown_and_decided_by_a_person(world: World):
    batch, theirs = await stage(), await stage(OTHER)
    reviews = f"{BASE}/agent-reviews"
    assert (await world.call("ops", "GET", reviews)).status_code == 403
    await world.enter("ops")
    listed = await world.call("ops", "GET", reviews)
    assert listed.status_code == 200, listed.text
    (shown,) = listed.json()["data"]["batches"]
    assert (shown["batch_id"], shown["status"]) == (batch["batch_id"], "pending")
    assert [(m["mutation_class"], m["target"]["vertex_id"], m["diff"]) for m in shown["mutations"]] == [
        (2, "u1", {"properties": {"name": "Ann"}})]
    approve = f"{reviews}/{batch['batch_id']}/approve"
    early = await world.call("ops", "POST", approve, json={"reason": "matches the ticket"})
    assert early.status_code == 403 and "step-up" in early.json()["detail"]
    await confirm(world)
    done = await world.call("ops", "POST", approve, json={"reason": "matches the ticket"})
    assert done.status_code == 200, done.text
    data = done.json()["data"]
    assert (data["batch"]["status"], data["batch"]["reviewed_by"], data["batch"]["review_notes"]) == (
        "approved", f"kyber:{world.operators['ops']}", "matches the ticket")
    # Writing to the graph is switched off here, and the answer has to say so.
    assert data["commit"] is None and data["commit_blocked"] == "not_enabled"
    for other in ("missing", theirs["batch_id"]):
        got = await world.call("ops", "POST", f"{reviews}/{other}/approve", json={"reason": "x"})
        assert got.status_code == 404, got.text


@pytest.mark.asyncio
async def test_what_a_stop_held_back_part_way_can_still_be_written(world: World, monkeypatch: pytest.MonkeyPatch):
    from actions.agent.routes import _runtime_repo as repo
    from config.settings import settings

    batch = await stage()
    await repo.review_decision(TENANT, batch["batch_id"], "approve", "kyber:first", "ok", "req-1")
    # What the commit leaves behind when the emergency stop lands between two writes.
    stopped = await repo.review_batches.get(batch["batch_id"])
    await repo.review_batches.set(batch["batch_id"], {**stopped, "status": "quarantined"})
    await world.enter("ops")
    await confirm(world)
    approve = f"{BASE}/agent-reviews/{batch['batch_id']}/approve"
    saved = settings.one_person_ops.staged_mutation_review_enabled
    object.__setattr__(settings.one_person_ops, "staged_mutation_review_enabled", True)
    try:
        halted = True

        async def kill_switch(_tenant: str) -> dict[str, Any]:
            return {"enabled": halted}

        monkeypatch.setattr(repo, "get_kill_switch", kill_switch)
        still = await world.call("ops", "POST", approve, json={"reason": "the stop is lifted"})
        assert still.status_code == 200, still.text
        assert (still.json()["data"]["commit"], still.json()["data"]["commit_blocked"]) == (None, "kill_switch_engaged")
        halted = False
        done = await world.call("ops", "POST", approve, json={"reason": "the stop is lifted"})
        assert done.status_code == 200, done.text
        assert [r["status"] for r in done.json()["data"]["commit"]["results"]] == ["committed"], done.text
        assert done.json()["data"]["batch"]["status"] == "committed"
    finally:
        object.__setattr__(settings.one_person_ops, "staged_mutation_review_enabled", saved)


@pytest.mark.asyncio
async def test_approving_again_renews_an_expired_approval_but_not_a_held_change(
    world: World, monkeypatch: pytest.MonkeyPatch,
):
    from actions.agent.routes import _runtime_repo as repo
    from config.settings import settings

    batch, stopped = await stage(vertex="expired-1"), await stage(vertex="expired-2")
    await world.enter("ops")
    await confirm(world)
    for one, status in ((batch, "approved"), (stopped, "quarantined")):
        await repo.review_decision(TENANT, one["batch_id"], "approve", "kyber:first", "ok", "req-1")
        row = await repo.staged_mutations.get(one["mutation_ids"][0])
        old = {**row, "approved_at": "2026-01-01T00:00:00+00:00"}
        await repo.staged_mutations.set(row["mutation_id"], old)
        # A change the integrity checks held is not what this approval is about.
        await repo.staged_mutations.set(f"held-{status}", {**old, "mutation_id": f"held-{status}", "status": "quarantined"})
        await repo.review_batches.set(one["batch_id"], {
            **await repo.review_batches.get(one["batch_id"]), "status": status,
            "mutation_ids": [row["mutation_id"], f"held-{status}"]})
    saved = settings.one_person_ops.staged_mutation_review_enabled
    object.__setattr__(settings.one_person_ops, "staged_mutation_review_enabled", True)
    try:
        for one, status in ((batch, "approved"), (stopped, "quarantined")):
            done = await world.call("ops", "POST", f"{BASE}/agent-reviews/{one['batch_id']}/approve",
                                    json={"reason": "looked again"})
            assert done.status_code == 200, done.text
            assert [r["status"] for r in done.json()["data"]["commit"]["results"]] == [
                "committed", "skipped_not_approved"], (status, done.text)
            row = await repo.staged_mutations.get(one["mutation_ids"][0])
            assert row["approved_by"] == f"kyber:{world.operators['ops']}"
            assert (await repo.staged_mutations.get(f"held-{status}"))["status"] == "quarantined"
            # Something in it is still held, so the batch is not called written.
            assert done.json()["data"]["batch"]["status"] == "quarantined", done.text
    finally:
        object.__setattr__(settings.one_person_ops, "staged_mutation_review_enabled", saved)


@pytest.mark.asyncio
async def test_a_waiting_batch_is_never_hidden_by_finished_ones(world: World):
    from actions.agent.routes import _runtime_repo as repo

    before = {b["batch_id"] for b in await repo.list_review_batches(TENANT)}
    waiting = await stage()
    finished = [await stage() for _ in range(3)]
    for one in finished:
        await repo.review_decision(TENANT, one["batch_id"], "reject", "kyber:first", "no", "req-1")
    theirs = await stage(OTHER)
    await world.enter("ops")

    async def read(**params: Any) -> dict[str, Any]:
        got = await world.call("ops", "GET", f"{BASE}/agent-reviews", params=params)
        assert got.status_code == 200, got.text
        return got.json()["data"]

    first = await read(limit=2)
    assert first["batches"][0]["batch_id"] == waiting["batch_id"]
    rest = await read(offset=2)
    assert first["total"] == rest["total"] == 4 + len(before)
    assert {b["batch_id"] for b in first["batches"] + rest["batches"]} == {
        b["batch_id"] for b in [waiting, *finished]} | before
    assert [b["batch_id"] for b in (await read(batch_id=finished[0]["batch_id"]))["batches"]] == [finished[0]["batch_id"]]
    assert (await read(batch_id=theirs["batch_id"]))["batches"] == []


@pytest.mark.asyncio
async def test_a_batch_is_declined_once(world: World):
    batch = await stage()
    await world.enter("auditor")
    reject = f"{BASE}/agent-reviews/{batch['batch_id']}/reject"
    assert (await world.call("auditor", "POST", reject, json={"reason": "wrong person"})).status_code == 403
    await world.enter("ops")
    done = await world.call("ops", "POST", reject, json={"reason": "wrong person"})
    assert done.status_code == 200, done.text
    assert done.json()["data"]["batch"]["status"] == "rejected"
    assert (await world.call("ops", "POST", reject, json={"reason": "again"})).status_code == 409
    await confirm(world)
    late = await world.call("ops", "POST", reject.replace("/reject", "/approve"), json={"reason": "changed my mind"})
    assert late.status_code == 409


def test_the_platform_agent_can_never_release_or_approve_a_graph_change():
    from governance.kyber.agent.gate import never_allowed

    assert never_allowed(f"{HELD}/mut-1/approve")
    assert never_allowed(f"{BASE}/agent-reviews/b1/approve")
    assert not never_allowed(f"{HELD}/mut-1/quarantine")


@pytest.mark.asyncio
async def test_patterns_answer_only_for_the_tenant_that_was_opened(world: World):
    await world.enter("ops", OTHER)
    mine = await world.call("ops", "GET", "/v1/kyber/patterns/queue", params={"tenant_id": OTHER})
    assert mine.status_code == 200, mine.text
    for method, path, body in (
        ("GET", "queue", None), ("GET", "stats", None), ("GET", "whats-new", None), ("GET", "p1", None),
        ("GET", "p1/graph", None), ("POST", "runs", {}), ("POST", "whats-new/seen", {}),
    ):
        got = await world.call("ops", method, f"/v1/kyber/patterns/{path}", params={"tenant_id": TENANT},
                               **({} if body is None else {"json": body}))
        assert got.status_code == 403, (method, path, got.text)


@pytest.mark.asyncio
async def test_a_refusal_says_when_a_fresh_sign_in_is_what_is_missing(world: World):
    await world.enter("ops")
    got = await world.call("ops", "POST", "/v1/kyber/patterns/p1/review", params={"tenant_id": TENANT},
                           json={"verdict": "valid", "reason": "checked the evidence"})
    assert got.status_code == 403
    assert "step-up" in got.json()["detail"]
    await world.enter("auditor")
    other = await world.call("auditor", "POST", "/v1/kyber/patterns/p1/review", params={"tenant_id": TENANT},
                             json={"verdict": "valid", "reason": "checked the evidence"})
    assert other.status_code == 403
    assert "step-up" not in other.json()["detail"]


@pytest.mark.asyncio
async def test_a_key_the_owner_revokes_stops_working_at_once(world: World, monkeypatch: pytest.MonkeyPatch):
    from config.settings import settings

    keys = f"/v1/admin/tenants/{TENANT}/api-keys"
    refused = await world.call("owner", "POST", keys, json={"name": "ingest"})
    assert refused.status_code == 403 and "step-up" in refused.json()["detail"]
    before = settings.kyber_workforce.step_up_required
    object.__setattr__(settings.kyber_workforce, "step_up_required", False)
    try:
        assert (await world.call("ops", "POST", keys, json={"name": "ingest"})).status_code == 403
        made = await world.call("owner", "POST", keys, json={"name": "ingest"})
        assert made.status_code == 200, made.text
        raw = made.json()["data"]["api_key"]
        listed = (await world.call("owner", "GET", keys)).json()["data"]
        key_id = next(k["id"] for k in listed if k["name"] == "ingest")

        import httpx

        async def use() -> int:
            transport = httpx.ASGITransport(app=world.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost:3000") as client:
                return (await client.get("/v1/me", headers={"X-API-Key": raw})).status_code

        assert await use() == 200
        assert (await world.call("owner", "DELETE", f"/v1/admin/api-keys/{key_id}")).status_code == 200
        assert await use() == 401
        assert (await world.call("owner", "DELETE", f"/v1/admin/api-keys/{key_id}")).status_code == 404
    finally:
        object.__setattr__(settings.kyber_workforce, "step_up_required", before)
