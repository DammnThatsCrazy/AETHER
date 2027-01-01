"""Deleting a workspace erases every store, keeps what the law keeps, and finishes by itself."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from repositories.repos import AdminRepository, BaseRepository, StorageLegalHoldRepository, reset_in_memory_stores
from repositories.typed_repo import reset_typed_in_memory_stores
from shared.billing import stripe_client, stripe_repository
from shared.common.common import ConflictError, ForbiddenError, ServiceUnavailableError
from tenancy.account_lifecycle import tenant_rows
from tenancy.account_lifecycle.service import AccountLifecycleService
from tenancy.auth.sessions import session_service

NOW = datetime.now(timezone.utc)
DAY = timedelta(days=1)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    reset_in_memory_stores()
    reset_typed_in_memory_stores()
    stripe_repository._reset_in_memory_for_tests()


@pytest.fixture
def stripe_calls(monkeypatch):
    calls: list[tuple] = []

    async def renewal(subscription_id, cancel):
        calls.append(("cancel_at_period_end", subscription_id, cancel))

    async def cancel(subscription_id):
        calls.append(("cancel", subscription_id))
        return True

    monkeypatch.setattr(stripe_client, "set_cancel_at_period_end", renewal)
    monkeypatch.setattr(stripe_client, "cancel_subscription", cancel)
    return calls


def evidence() -> dict:
    return {"verified": True, "method": "session", "evidence_id": "s1", "verified_at": NOW.isoformat()}


async def workspace(tenant: str, *, paid: bool = False) -> AccountLifecycleService:
    await AdminRepository().insert(tenant, {"status": "active_limited", "name": "Acme"})
    if paid:
        await stripe_repository.upsert_billing_account(tenant_id=tenant, plan_tier="beta")
        await stripe_repository.update_customer_mapping(
            tenant_id=tenant, stripe_customer_id="cus_1", stripe_subscription_id="sub_1")
        await stripe_repository.update_subscription_state(tenant_id=tenant, subscription_status="active")
    return AccountLifecycleService(now_factory=lambda: NOW)


async def ask(service: AccountLifecycleService, tenant: str) -> dict:
    return await service.request_deletion(
        tenant_id=tenant, actor_id="owner", idempotency_key="k", reauth_evidence=evidence())


async def test_the_deletion_finishes_by_itself_once_the_window_ends(stripe_calls):
    service = await workspace("t", paid=True)
    await AdminRepository().insert("other", {"status": "active"})
    for table in ("campaigns", "alerts", "webhooks", "spend_records"):
        for tenant in ("t", "other"):
            await BaseRepository(table).insert(f"{table}-{tenant}", {"tenant_id": tenant})
    workflow = await ask(service, "t")
    assert stripe_calls == [("cancel_at_period_end", "sub_1", True)]

    assert (await service.run_due(NOW + 29 * DAY))["completed"] == 0
    assert await BaseRepository("campaigns").find_by_id("campaigns-t")

    assert (await service.run_due(NOW + 31 * DAY))["completed"] == 1
    done = await service._get_required(workflow["id"], tenant_id="t")
    assert done["erasure_manifest"]["fully_erased"] is True
    assert ("cancel", "sub_1") in stripe_calls
    for table in ("campaigns", "alerts", "webhooks"):
        assert await BaseRepository(table).find_by_id(f"{table}-t") is None
        assert await BaseRepository(table).find_by_id(f"{table}-other")
    assert await BaseRepository("spend_records").find_by_id("spend_records-t")  # kept by law, and said so
    assert "spend_records" in done["storage_results"]["domains"]["workspace_records"]["kept"]
    assert await AdminRepository().find_by_id("t") is None
    assert (await service.run_due(NOW + 32 * DAY)) == {"completed": 0, "failed": 0, "withdrawn": 0, "suspended": 0}


async def test_an_operator_can_undo_it_inside_the_window(stripe_calls):
    service = await workspace("t", paid=True)
    await ask(service, "t")
    await service.cancel_for_tenant("t", actor_id="op", reason="customer changed their mind")
    assert (await AdminRepository().find_by_id("t"))["status"] == "active_limited"
    assert stripe_calls[-1] == ("cancel_at_period_end", "sub_1", False)
    assert sum((await service.run_due(NOW + 40 * DAY)).values()) == 0
    assert await AdminRepository().find_by_id("t")


async def test_nothing_changes_when_stripe_refuses(monkeypatch):
    async def down(*_args):
        raise ServiceUnavailableError("stripe is down")

    monkeypatch.setattr(stripe_client, "set_cancel_at_period_end", down)
    service = await workspace("t", paid=True)
    with pytest.raises(ServiceUnavailableError):
        await ask(service, "t")
    assert (await AdminRepository().find_by_id("t"))["status"] == "active_limited"
    assert await service._workflow_repo.find_open() == []


async def test_a_request_that_never_closed_the_workspace_does_not_erase_it():
    service = await workspace("t")
    workflow = await ask(service, "t")
    await AdminRepository().update("t", {"status": "active", "account_deletion_id": None})
    with pytest.raises(ConflictError, match="active again"):
        await service.process_retry(workflow["id"], tenant_id="t", now=NOW + 31 * DAY)
    assert (await service.run_due(NOW + 31 * DAY))["withdrawn"] == 1
    assert await AdminRepository().find_by_id("t")


async def test_a_request_that_stopped_part_way_is_finished(monkeypatch):
    service = await workspace("t")
    revoke = service._revoke_credentials

    async def fails(*_args):
        raise RuntimeError("store unavailable")

    monkeypatch.setattr(service, "_revoke_credentials", fails)
    with pytest.raises(RuntimeError):
        await ask(service, "t")
    monkeypatch.setattr(service, "_revoke_credentials", revoke)
    assert (await service.run_due(NOW + DAY))["suspended"] == 1
    assert (await service.run_due(NOW + 31 * DAY))["completed"] == 1


@pytest.mark.parametrize("resource_type", ["", "campaigns"])
async def test_a_legal_hold_stops_the_deletion_until_it_is_released(resource_type):
    service = await workspace("t")
    await BaseRepository("campaigns").insert("c", {"tenant_id": "t"})
    await BaseRepository("alerts").insert("a", {"tenant_id": "t"})
    await ask(service, "t")
    hold = {"hold_id": "h", "tenant_id": "t", "resource_type": resource_type, "subject_ref": "", "status": "active"}
    await StorageLegalHoldRepository().insert("h", hold)
    assert (await service.run_due(NOW + 31 * DAY))["failed"] == 1
    assert await BaseRepository("campaigns").find_by_id("c") and await AdminRepository().find_by_id("t")
    assert bool(await BaseRepository("alerts").find_by_id("a")) is (resource_type == "")
    await StorageLegalHoldRepository().update("h", {"status": "released"})
    assert (await service.run_due(NOW + 32 * DAY))["completed"] == 1
    assert await BaseRepository("campaigns").find_by_id("c") is None


async def test_a_table_without_a_rule_is_left_and_the_deletion_is_not_called_complete():
    service = await workspace("t")
    await BaseRepository("somebody_forgot_a_rule").insert("x", {"tenant_id": "t"})
    done = await service.delete_now("t", actor_id="op")
    assert done["status"] == "completed" and done["erasure_manifest"]["fully_erased"] is False
    assert "somebody_forgot_a_rule" in done["storage_results"]["domains"]["workspace_records"]["reason"]


async def test_stored_files_go_with_the_workspace(monkeypatch):
    from ingestion.data_exchange.storage import object_key_for
    from shared.storage import object_store

    store = object_store.InMemoryObjectStore()
    monkeypatch.setattr(object_store, "get_object_store", lambda: store)
    mine, theirs = (object_key_for(t, direction="egress", artifact_id="a") for t in ("t", "t2"))
    packed = "bronze_sdk_events/t/sd_1.jsonl.zstd"
    for key in (mine, theirs, packed):
        store.put(key, b"x")
    await (await workspace("t")).delete_now("t", actor_id="op")
    assert (store.head(mine), store.head(packed)) == (None, None) and store.head(theirs)


async def test_only_a_fresh_sign_in_can_ask_for_deletion():
    from tenancy.account_lifecycle.routes import recent_sign_in

    def request(**headers):
        return SimpleNamespace(headers=headers, cookies={}, state=SimpleNamespace(
            tenant=SimpleNamespace(tenant_id="t", require_permission=lambda _: None)))

    with pytest.raises(ForbiddenError):
        await recent_sign_in(request(Authorization="Bearer ak_live_key"))
    issue = await session_service.create_session("t", principal_id="u")
    proof = await recent_sign_in(request(**{"X-Session-Token": issue.token}))
    assert proof["evidence_id"] == issue.session_id and proof["verified_at"]
    other = await session_service.create_session("t2", principal_id="u")
    with pytest.raises(ForbiddenError):
        await recent_sign_in(request(**{"X-Session-Token": other.token}))


def test_children_come_before_the_tables_they_refer_to():
    links = [{"child": c, "parent": p} for c, p in (("b", "a"), ("c", "b"), ("x", "y"), ("y", "x"), ("a", "a"))]
    order = tenant_rows._children_first(["a", "b", "c", "x", "y"], links)
    assert sorted(order) == ["a", "b", "c", "x", "y"] and order.index("c") < order.index("b") < order.index("a")


@pytest.mark.skipif(not os.getenv("PAGING_TEST_DSN"), reason="needs a migrated Postgres")
async def test_every_table_in_postgres_is_erased_or_kept_by_its_rule(monkeypatch):
    """One row per tenant in every table with a tenant column, with real foreign keys."""
    import asyncpg
    import repositories.repos as repos
    import repositories.typed_repo as typed_repo
    from tests.account_lifecycle._filled_tables import fill_every_table

    pool = await asyncpg.create_pool(os.environ["PAGING_TEST_DSN"], init=repos._init_connection)

    async def get_pool():
        return pool

    for module in (repos, typed_repo, stripe_repository):
        monkeypatch.setattr(module, "get_pool", get_pool, raising=False)
    gone, stays = f"gone-{uuid4().hex[:8]}", f"stays-{uuid4().hex[:8]}"
    try:
        service = await workspace(gone)
        filled = {t: await fill_every_table(pool, t) for t in (gone, stays)}
        assert filled[gone] == filled[stays] and len(filled[gone]) > 400
        workflow = await ask(service, gone)
        done = await service.process_retry(workflow["id"], tenant_id=gone, now=NOW + 31 * DAY)
        assert done["status"] == "completed", {n: d for n, d in done["storage_results"]["domains"].items() if d["error"]}
        kept = tenant_rows.load_storage_policies()
        named_by_kept = {
            t for t, k in done["storage_results"]["domains"]["workspace_records"]["kept"].items()
            if k["reason"].startswith("named by kept rows")
        }
        for table, column in sorted(filled[gone].items()):
            left = {t: await pool.fetchval(f'SELECT count(*) FROM "{table}" WHERE "{column}" = $1', t) for t in (gone, stays)}
            assert left[stays], f"{table}: another tenant's row went too"
            rule = kept.get(table)
            by_law = rule and (rule.retention_class == "legal" or rule.delete_behavior == "preserve")
            if table in {*tenant_rows.ERASED_WITH_OWNER, "dsr_erasure_markers"} or not by_law:
                assert not left[gone] or table in named_by_kept, table
            else:
                assert left[gone], f"{table} is kept by law"
        assert done["erasure_manifest"]["fully_erased"] is True
    finally:
        await pool.close()

