"""WO-18 trading platform references, exact matching and Dune label feeds."""

from __future__ import annotations

import asyncio
import os

import pytest

os.environ.setdefault("AETHER_ENV", "local")

from graph.web3.trading_platforms import (  # noqa: E402
    LabelError,
    TradingPlatformCatalog,
    builtin_references,
    label_from_row,
    registry_stats,
)
from repositories.repos import reset_in_memory_stores  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _fresh():
    from connectors.dune_feeder import platform_labels

    reset_in_memory_stores()
    platform_labels.reset_stores_for_tests()
    yield
    reset_in_memory_stores()
    platform_labels.reset_stores_for_tests()


def _result(rows, *, state="QUERY_STATE_COMPLETED", total=None, finished=True):
    return {
        "execution_id": "exec-1", "state": state, "is_execution_finished": finished,
        "result": {"rows": rows, "metadata": {"total_row_count": len(rows) if total is None else total}},
    }


SOL_POOL = "58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2"


def _pool_row(platform_id="raydium-clmm", **extra):
    return {"project": platform_id, "label": "Raydium CLMM pool", "category": "dex",
            "blockchain": "solana", "project_contract_address": SOL_POOL, **extra}


# ── Built-in registry ──────────────────────────────────────────────────────

def test_builtin_registry_matches_the_reviewed_inventory():
    stats = registry_stats()
    assert stats == {"references": 94, "display_names": 88, "categories": 27,
                     "id_keys": 103, "hostnames": 59, "contracts": 0}
    groups = {}
    for ref in builtin_references():
        groups[ref.group] = groups.get(ref.group, 0) + 1
    assert groups == {"app": 24, "protocol": 40, "market_venue": 10, "trading_extension": 20}


def test_exact_id_alias_and_hostname_matching():
    cat = TradingPlatformCatalog.for_sources()
    assert cat.classify({"platform_id": "jupiter"}).platform["platform_id"] == "jupiter-app"
    assert cat.classify({"hostname": "JUP.AG."}).platform["platform_id"] == "jupiter-app"
    # Exact host only: a subdomain or a near miss stays unknown.
    assert cat.classify({"hostname": "evil.jup.ag"}).status == "unknown"
    assert cat.classify({"platform_id": "jupiter-swap"}).status == "unknown"
    # Coinbase Exchange and Coinbase Wallet keep different IDs.
    assert cat.classify({"platform_id": "coinbase"}).platform["platform_id"] == "coinbase-exchange"
    assert cat.classify({"platform_id": "coinbase_wallet"}).platform["platform_id"] == "coinbase-wallet-app"
    # The built-in registry carries no chain-and-contract pairs.
    assert cat.classify({"chain_id": "solana", "contract_address": SOL_POOL}).status == "unknown"


def test_step_needs_exactly_one_key_and_route_is_bounded():
    cat = TradingPlatformCatalog.for_sources()
    with pytest.raises(LabelError):
        cat.classify({"platform_id": "phantom", "hostname": "phantom.app"})
    with pytest.raises(LabelError):
        cat.classify_route([{"platform_id": "phantom"}] * 17)
    route = cat.classify_route([
        {"role": "wallet_app", "platform_id": "phantom"},
        {"role": "aggregator", "hostname": "jup.ag"},
        {"role": "venue", "platform_id": "raydium"},
        {"role": "pool", "chain_id": "solana", "contract_address": SOL_POOL},
    ])
    assert [s["order"] for s in route] == [0, 1, 2, 3]
    assert [s["status"] for s in route] == ["known", "known", "known", "unknown"]


def test_evm_addresses_normalize_and_solana_keeps_case():
    evm = label_from_row({"project": "uni-pool", "label": "Pool", "category": "dex",
                          "blockchain": "ethereum",
                          "project_contract_address": "0x88E6A0c2dDD26FEEb64F039a2c41296FcB3f5640"}, "tenant_dune")
    sol = label_from_row(_pool_row(), "tenant_dune")
    cat = TradingPlatformCatalog.for_sources(tenant_dune=[evm, sol])
    assert cat.classify({"chain_id": "1", "contract_address": "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"}).status == "known"
    assert cat.classify({"chain_id": "solana", "contract_address": SOL_POOL}).status == "known"
    assert cat.classify({"chain_id": "solana", "contract_address": SOL_POOL.lower()}).status == "unknown"
    with pytest.raises(LabelError):
        label_from_row({**_pool_row(), "blockchain": "ethereum", "project_contract_address": "0xabc"}, "tenant_dune")


def test_conflicting_sources_stay_ambiguous_and_agreeing_sources_are_listed():
    tenant = label_from_row({"platform_id": "raydium", "label": "Raydium", "category": "dex",
                             "domain": "raydium.io"}, "tenant_registry")
    clash = label_from_row({"platform_id": "fake-raydium", "label": "Raydium?", "category": "dex",
                            "domain": "raydium.io"}, "tenant_dune")
    agree = TradingPlatformCatalog.for_sources(tenant_registry=[tenant])
    match = agree.classify({"hostname": "raydium.io"})
    assert match.status == "known" and match.sources == ["registry", "tenant_registry"]
    clashing = TradingPlatformCatalog.for_sources(tenant_dune=[clash])
    match = clashing.classify({"hostname": "raydium.io"})
    assert match.status == "ambiguous"
    assert {c["platform_id"] for c in match.candidates} == {"raydium", "fake-raydium"}


# ── Dune feeds: rights, snapshots, rollback, revocation ────────────────────

def test_tenant_labels_need_an_approved_grant_and_stay_in_that_workspace():
    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["https://dune.com/queries/123/456"],
                                       authorize_private_labels=True, hourly=True)
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row()]))
        # A second tenant with the same query and no grant sees nothing.
        await pl.configure_tenant_feed("t-b", ["123"], authorize_private_labels=False, hourly=False)
        await pl.publish("tenant_dune", "t-b", "123", _result([_pool_row("other-pool")]))
        a, a_states = await pl.visible_label_sources("t-a")
        b, b_states = await pl.visible_label_sources("t-b")
        return a, a_states, b, b_states

    a, a_states, b, b_states = _run(scenario())
    assert [lbl.platform_id for lbl in a["tenant_dune"]] == ["raydium-clmm"]
    assert a_states["tenant_dune"]["state"] == "available"
    assert b["tenant_dune"] == [] and b_states["tenant_dune"]["state"] == "no_grant"
    assert a["olympus_dune"] == [] and a_states["olympus_dune"]["state"] == "no_grant"


def test_query_limit_counts_ordinary_queries():
    from connectors.dune_feeder import platform_labels as pl

    with pytest.raises(LabelError, match="too_many_queries"):
        _run(pl.configure_tenant_feed("t-a", [str(i) for i in range(1, 5)], authorize_private_labels=True,
                                      hourly=True, other_query_count=7))


@pytest.mark.parametrize("bad,reason", [
    (_result([]), "result_empty"),
    (_result([{"project": "x"}]), "row_invalid:category_invalid"),
    (_result([_pool_row()], state="QUERY_STATE_FAILED"), "result_not_completed"),
    (_result([_pool_row()], total=5), "result_partial"),
    (_result([{**_pool_row(), "wallet_address": "abc"}]), "result_contains_personal_or_trade_data"),
    ({"state": "QUERY_STATE_COMPLETED", "result": {"rows": "nope"}}, "result_malformed"),
    # Wrong-typed columns refuse the result instead of escaping as TypeError.
    (_result([_pool_row(aliases=1)]), "row_invalid:aliases_invalid"),
    (_result([_pool_row(hostnames=True)]), "row_invalid:hostnames_invalid"),
    (_result([_pool_row(aliases={"ray": 1})]), "row_invalid:aliases_invalid"),
    (_result([_pool_row(label={"name": "Raydium"})]), "row_invalid:label_required"),
])
def test_only_complete_valid_results_replace_the_snapshot(bad, reason):
    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=False)
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row()]))
        outcome = await pl.publish("tenant_dune", "t-a", "123", bad)
        labels, _ = await pl.visible_label_sources("t-a")
        return outcome, labels

    outcome, labels = _run(scenario())
    assert outcome["status"] == "kept_previous" and outcome["reason"] == reason
    assert [lbl.platform_id for lbl in labels["tenant_dune"]] == ["raydium-clmm"]


def test_oversized_source_is_withheld(monkeypatch):
    from connectors.dune_feeder import platform_labels as pl

    # Ten configured queries of 1,000 rows each reach the real cap exactly, so
    # lower it to see the configured rows themselves withheld.
    monkeypatch.setattr(pl, "MAX_ACTIVE_ROWS_PER_SOURCE", 9_999)

    async def scenario():
        queries = [str(q) for q in range(1, 11)]
        await pl.configure_tenant_feed("t-a", queries, authorize_private_labels=True, hourly=False)
        for q in queries:
            rows = [{"platform_id": f"p{q}-{i}", "label": "P", "category": "dex"} for i in range(1000)]
            await pl.publish("tenant_dune", "t-a", q, _result(rows))
        return await pl.visible_label_sources("t-a")

    labels, states = _run(scenario())
    assert labels["tenant_dune"] == [] and states["tenant_dune"]["state"] == "withheld"


def test_a_query_removed_from_the_feed_stops_labelling():
    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["1"], authorize_private_labels=True, hourly=False)
        await pl.publish("tenant_dune", "t-a", "1", _result([_pool_row()]))
        before, _ = await pl.visible_label_sources("t-a")
        await pl.configure_tenant_feed("t-a", ["2"], authorize_private_labels=True, hourly=False)
        after, after_states = await pl.visible_label_sources("t-a")
        return before, after, after_states

    before, after, after_states = _run(scenario())
    assert [lbl.platform_id for lbl in before["tenant_dune"]] == ["raydium-clmm"]
    assert after["tenant_dune"] == [] and after_states["tenant_dune"]["state"] == "empty"


def test_rollback_needs_the_schedule_stopped_and_restores_the_prior_snapshot():
    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=True)
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row()]))
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row("raydium-v2")]))
        with pytest.raises(LabelError, match="stop_schedule_before_rollback"):
            await pl.rollback("tenant_dune", "t-a", "123")
        await pl.set_schedule("tenant_dune", "t-a", active=False)
        await pl.rollback("tenant_dune", "t-a", "123")
        labels, _ = await pl.visible_label_sources("t-a")
        other, _ = await pl.visible_label_sources("t-b")
        return labels, other

    labels, other = _run(scenario())
    assert [lbl.platform_id for lbl in labels["tenant_dune"]] == ["raydium-clmm"]
    assert other["tenant_dune"] == []


def test_polling_the_same_result_again_keeps_the_snapshot_a_rollback_restores():
    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=False)
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row()]))
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row("raydium-v2")]))
        again = await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row("raydium-v2")]))
        await pl.rollback("tenant_dune", "t-a", "123")
        labels, _ = await pl.visible_label_sources("t-a")
        return again, labels

    again, labels = _run(scenario())
    assert again["status"] == "unchanged"
    assert [lbl.platform_id for lbl in labels["tenant_dune"]] == ["raydium-clmm"]


def test_coverage_shows_shared_feed_refresh_diagnostics_only_to_eligible_workspaces(monkeypatch):
    from config import settings as settings_mod
    from connectors.dune_feeder import platform_labels as pl
    from connectors.external_account_observability.trading_coverage import coverage

    cfg = settings_mod.settings.trading_observability
    monkeypatch.setattr(settings_mod.settings, "trading_observability",
                        type(cfg)(enabled=True, platform_labels_enabled=True, olympus_query_ids=("777",)))

    async def failing(query_id, key):
        raise RuntimeError("down")

    async def scenario():
        await pl.configure_olympus_feed(["777"], hourly=False, actor_id="op")
        await pl.refresh("olympus_dune", "t-a", fetch=failing, api_key="operator-key")
        await pl.set_grant("t-a", "olympus_dune", state="active", rights=sorted(pl.OLYMPUS_RIGHTS), actor_id="op")
        return await coverage("t-a"), await coverage("t-b")

    eligible, stranger = _run(scenario())
    feed = eligible["label_feeds"]["olympus_dune"]
    assert feed["last_refresh_at"] is not None
    assert feed["failed_pulls"]["numerator"] == 1 and feed["failed_pulls"]["denominator"] == 1
    assert stranger["label_feeds"]["olympus_dune"]["last_refresh_at"] is None


def test_revocation_suppresses_reads_and_resync_does_not_reapprove():
    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=False)
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row()]))
        await pl.set_grant("t-a", "tenant_dune", state="revoked", rights=["lake", "graph", "insights"], actor_id="u")
        after_revoke, states = await pl.visible_label_sources("t-a")
        again = await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=False)
        still, _ = await pl.visible_label_sources("t-a")
        return after_revoke, states, again, still

    after_revoke, states, again, still = _run(scenario())
    assert after_revoke["tenant_dune"] == [] and states["tenant_dune"]["state"] == "revoked"
    assert again["grant"]["review_required"] is True
    assert still["tenant_dune"] == []


def test_olympus_labels_need_allowlist_and_a_separate_eligibility_grant(monkeypatch):
    from config import settings as settings_mod
    from connectors.dune_feeder import platform_labels as pl

    cfg = settings_mod.settings.trading_observability
    monkeypatch.setattr(settings_mod.settings, "trading_observability",
                        type(cfg)(enabled=True, platform_labels_enabled=True, olympus_query_ids=("777",)))

    async def scenario():
        with pytest.raises(LabelError, match="query_not_allowlisted"):
            await pl.configure_olympus_feed(["888"], hourly=False, actor_id="op")
        await pl.configure_olympus_feed(["777"], hourly=False, actor_id="op")
        await pl.publish("olympus_dune", "t-a", "777", _result([_pool_row("shared-pool")]))
        before, _ = await pl.visible_label_sources("t-a")
        await pl.set_grant("t-a", "olympus_dune", state="active", rights=sorted(pl.OLYMPUS_RIGHTS), actor_id="op")
        after, _ = await pl.visible_label_sources("t-a")
        stranger, _ = await pl.visible_label_sources("t-b")
        # A tenant feed never lands in the Olympus scope.
        await pl.configure_tenant_feed("t-a", ["777"], authorize_private_labels=True, hourly=False)
        await pl.publish("tenant_dune", "t-a", "777", _result([_pool_row("tenant-only")]))
        olympus_rows, _ = await pl._source_labels("olympus_dune", pl.OLYMPUS_SCOPE)
        return before, after, stranger, olympus_rows

    before, after, stranger, olympus_rows = _run(scenario())
    assert before["olympus_dune"] == []
    assert [lbl.platform_id for lbl in after["olympus_dune"]] == ["shared-pool"]
    assert stranger["olympus_dune"] == []
    assert [lbl.platform_id for lbl in olympus_rows] == ["shared-pool"]


def test_refresh_uses_only_the_tenant_key_and_keeps_good_labels_on_failure(monkeypatch):
    from connectors.dune_feeder import platform_labels as pl

    monkeypatch.setenv("DUNE_API_KEY", "operator-key")
    seen = []

    async def fetch(query_id, key):
        seen.append(key)
        if query_id == "2":
            raise RuntimeError("boom")
        return _result([_pool_row()])

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["1", "2"], authorize_private_labels=True, hourly=True)
        missing = await pl.refresh("tenant_dune", "t-a", fetch=fetch)
        monkeypatch.setattr(pl, "_tenant_key", lambda tenant_id: _coro("tenant-key"))
        run = await pl.refresh("tenant_dune", "t-a", fetch=fetch)
        return missing, run

    missing, run = _run(scenario())
    assert missing["status"] == "credential_missing"
    assert seen == ["tenant-key", "tenant-key"]
    assert [q["status"] for q in run["queries"]] == ["published", "pull_failed"]


async def _coro(value):
    return value


def test_due_feeds_reaches_every_active_feed_past_recently_refreshed_ones(monkeypatch):
    from datetime import datetime, timezone

    from connectors.dune_feeder import platform_labels as pl

    monkeypatch.setattr(pl, "FEED_PAGE_SIZE", 2)
    monkeypatch.setattr(pl, "MAX_DUE_FEEDS_PER_TICK", 2)
    now = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)

    async def scenario():
        for tenant in ("t-1", "t-2", "t-3"):
            await pl.configure_tenant_feed(tenant, ["123"], authorize_private_labels=True, hourly=True)
        for tenant in ("t-1", "t-2"):  # refreshed a minute ago: not due
            feed = await pl.get_feed("tenant_dune", tenant)
            await pl.stores().feeds.update(feed["feed_id"], {
                **feed, "last_run": {"refreshed_at": "2026-12-22T11:59:00+00:00"}})
        return await pl.due_feeds(now=now)

    assert [f["tenant_id"] for f in _run(scenario())] == ["t-3"]


def test_grant_expiry_is_compared_as_an_instant():
    from datetime import datetime, timedelta, timezone

    from connectors.dune_feeder import platform_labels as pl

    now = datetime.now(timezone.utc)
    # An hour ago, written in +02:00: its text sorts after "now" in UTC.
    past = (now - timedelta(hours=1)).astimezone(timezone(timedelta(hours=2))).isoformat()
    future = (now + timedelta(hours=1)).astimezone(timezone(timedelta(hours=-5))).isoformat()

    def grant(expires_at):
        return {"tenant_id": "t-a", "state": "active", "owner": pl.OLYMPUS_SCOPE,
                "rights": sorted(pl.OLYMPUS_RIGHTS), "expires_at": expires_at}

    assert pl.grant_allows(grant(past), "olympus_dune", "t-a") == (False, "expired")
    assert pl.grant_allows(grant(future), "olympus_dune", "t-a") == (True, "active")
    assert pl.grant_allows(grant("someday"), "olympus_dune", "t-a") == (False, "expired")
    with pytest.raises(LabelError, match="grant_expiry_invalid"):
        _run(pl.set_grant("t-a", "olympus_dune", state="active", rights=sorted(pl.OLYMPUS_RIGHTS),
                          actor_id="op", expires_at="someday"))


def test_a_refresh_does_not_undo_a_schedule_stop_made_while_it_ran(monkeypatch):
    import copy

    from connectors.dune_feeder import platform_labels as pl

    # PostgreSQL returns a detached copy of the row; the in-memory store hands
    # back the live dict, which would hide a stale write.
    real_get_feed = pl.get_feed

    async def detached_get_feed(source, tenant_id):
        return copy.deepcopy(await real_get_feed(source, tenant_id))

    monkeypatch.setattr(pl, "get_feed", detached_get_feed)

    async def fetch(query_id, key):
        # The user stops the schedule while the pull is in flight.
        await pl.set_schedule("tenant_dune", "t-a", active=False)
        return _result([_pool_row()])

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=True)
        await pl.refresh("tenant_dune", "t-a", fetch=fetch, api_key="tenant-key")
        return await pl.get_feed("tenant_dune", "t-a")

    feed = _run(scenario())
    assert feed["schedule_active"] is False and feed["last_run"]["status"] == "done"


def test_a_rollback_made_while_a_refresh_pulls_is_not_undone():
    import asyncio

    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=True)
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row()]))             # good
        await pl.publish("tenant_dune", "t-a", "123", _result([_pool_row("raydium-v2")]))  # bad

        pulled, release = asyncio.Event(), asyncio.Event()

        async def slow_fetch(query_id, key):
            pulled.set()
            await release.wait()
            return _result([_pool_row("orca-whirlpool")])  # a new result, not the one rolled back

        refresh = asyncio.ensure_future(pl.refresh("tenant_dune", "t-a", fetch=slow_fetch, api_key="tenant-key"))
        await pulled.wait()
        await pl.set_schedule("tenant_dune", "t-a", active=False)
        await pl.rollback("tenant_dune", "t-a", "123")
        release.set()
        run = await refresh
        labels, _ = await pl.visible_label_sources("t-a")
        return run, labels

    run, labels = _run(scenario())
    assert [r["status"] for r in run["queries"]] == ["superseded"]
    assert [lbl.platform_id for lbl in labels["tenant_dune"]] == ["raydium-clmm"]


def test_a_configured_query_stays_visible_behind_many_removed_ones():
    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        for n in range(1, 102):
            await pl.publish("tenant_dune", "t-a", str(n), _result([_pool_row(f"pool-{n}")]))
        await pl.configure_tenant_feed("t-a", ["1"], authorize_private_labels=True, hourly=False)
        labels, state = await pl.visible_label_sources("t-a")
        return labels, state

    labels, state = _run(scenario())
    assert [lbl.platform_id for lbl in labels["tenant_dune"]] == ["pool-1"]


def test_refresh_stops_pulling_private_queries_once_the_grant_is_revoked():
    from connectors.dune_feeder import platform_labels as pl

    pulls: list[str] = []

    async def fetch(query_id, key):
        pulls.append(query_id)
        return _result([_pool_row()])

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=True)
        await pl.set_grant("t-a", "tenant_dune", state="revoked", rights=sorted(pl.TENANT_RIGHTS), actor_id="u")
        return await pl.refresh("tenant_dune", "t-a", fetch=fetch, api_key="tenant-key")

    run = _run(scenario())
    assert run["status"] == "grant_inactive" and pulls == []


def test_toggling_the_schedule_keeps_a_query_change_saved_meanwhile(monkeypatch):
    import copy

    from connectors.dune_feeder import platform_labels as pl

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=True)
        stale = copy.deepcopy(await pl.get_feed("tenant_dune", "t-a"))
        await pl.configure_tenant_feed("t-a", ["456"], authorize_private_labels=True, hourly=True)

        async def stale_get_feed(source, tenant_id):
            return copy.deepcopy(stale)

        monkeypatch.setattr(pl, "get_feed", stale_get_feed)
        await pl.set_schedule("tenant_dune", "t-a", active=False)
        monkeypatch.undo()
        return await pl.get_feed("tenant_dune", "t-a")

    feed = _run(scenario())
    assert feed["query_ids"] == ["456"] and feed["schedule_active"] is False


def test_a_full_tenant_registry_still_accepts_corrections(monkeypatch):
    from connectors.dune_feeder import platform_labels as pl

    monkeypatch.setattr(pl, "MAX_TENANT_REGISTRY_ROWS", 2)
    row = {"platform_id": "desk-a", "display_name": "Desk A", "category": "broker", "hostnames": ["a.example"]}

    async def scenario():
        await pl.upsert_registry_rows("t-a", [row, {**row, "platform_id": "desk-b", "display_name": "Desk B",
                                                    "hostnames": ["b.example"]}], "u")
        fixed = await pl.upsert_registry_rows("t-a", [{**row, "display_name": "Desk A (fixed)"}], "u")
        with pytest.raises(LabelError, match="tenant_registry_full"):
            await pl.upsert_registry_rows("t-a", [{**row, "platform_id": "desk-c", "hostnames": ["c.example"]}], "u")
        return fixed

    assert _run(scenario()) == {"saved": 1}


@pytest.mark.parametrize("trading_on,expected_calls", [(False, 0), (True, 1)])
def test_the_label_scheduler_needs_the_trading_flag_as_well(monkeypatch, trading_on, expected_calls):
    from config import settings as settings_mod
    from connectors.dune_feeder import platform_labels as pl
    from connectors.dune_feeder import scheduler

    cfg = settings_mod.settings.trading_observability
    monkeypatch.setattr(settings_mod.settings, "trading_observability",
                        type(cfg)(enabled=trading_on, platform_labels_enabled=True, olympus_query_ids=()))
    monkeypatch.setattr(scheduler, "_is_live", lambda: True)
    calls: list[int] = []

    async def due_feeds(**_):
        calls.append(1)
        return []

    monkeypatch.setattr(pl, "due_feeds", due_feeds)
    _run(scheduler.DunePollingWorker()._refresh_platform_labels())
    assert len(calls) == expected_calls


def test_revoking_labels_through_the_api_also_stops_the_hourly_refresh(monkeypatch):
    from types import SimpleNamespace

    from connectors.dune_feeder import platform_labels as pl
    from connectors.external_account_observability import trading_routes as routes

    monkeypatch.setattr(routes, "require_permission", lambda request, perm: None)
    monkeypatch.setattr(routes, "active_tenant_id", lambda request: "t-a")
    monkeypatch.setattr(routes, "_labels_enabled", lambda: None)
    request = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(user_id="u", tenant_id="t-a")))

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["123"], authorize_private_labels=True, hourly=True)
        out = await routes.revoke_platform_feed(request)
        return out, await pl.get_feed("tenant_dune", "t-a")

    out, feed = _run(scenario())
    assert out["grant"]["state"] == "revoked" and feed["schedule_active"] is False


def test_a_wrong_typed_registry_row_is_a_label_error_not_a_crash():
    from connectors.dune_feeder import platform_labels as pl
    from graph.web3.trading_platforms import LabelError

    for row in ({"platform_id": "acme", "display_name": "Acme", "category": "dex", "aliases": 7},
                {"platform_id": "acme", "display_name": "Acme", "category": "dex", "hostnames": 1.5}):
        with pytest.raises(LabelError):
            _run(pl.upsert_registry_rows("t-a", [row], "user-1"))


def test_a_malformed_dune_row_does_not_abort_the_refresh_run(monkeypatch):
    # One query's bad column must not stop the other queries or the recorded
    # run; otherwise the feed stays due and is pulled again on every tick.
    from connectors.dune_feeder import platform_labels as pl

    async def fetch(query_id, key):
        return _result([_pool_row(aliases=1)]) if query_id == "1" else _result([_pool_row("orca")])

    async def scenario():
        await pl.configure_tenant_feed("t-a", ["1", "2"], authorize_private_labels=True, hourly=True)
        run = await pl.refresh("tenant_dune", "t-a", fetch=fetch, api_key="tenant-key")
        return run, await pl.get_feed("tenant_dune", "t-a")

    run, feed = _run(scenario())
    assert [q["status"] for q in run["queries"]] == ["refused", "published"]
    assert feed["last_run"]["run_id"] == run["run_id"]


@pytest.mark.parametrize("chain", [{"id": 1}, ["ethereum"], True, "x" * 65])
def test_a_chain_must_be_a_short_name_or_number(chain):
    from graph.web3.trading_platforms import LabelError, label_from_row, normalize_chain

    with pytest.raises(LabelError):
        normalize_chain(chain)
    with pytest.raises(LabelError):
        label_from_row(_pool_row(blockchain=chain), "tenant_registry")
    assert normalize_chain(1) == normalize_chain("ethereum")
