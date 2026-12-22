"""WO-18 trading observations: validation, attribution, intake, retries and reads."""

from __future__ import annotations

import asyncio
import copy
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("AETHER_ENV", "local")

from connectors.external_account_observability.trading import (  # noqa: E402
    KIND_EVENT,
    OBSERVATION_KINDS,
    TradingObservation,
    review_consistency,
)
from repositories.repos import _IN_MEMORY_STORES, reset_in_memory_stores  # noqa: E402

T = "tenant-a"
SOL_POOL = "58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2"


def _run(coro):
    return asyncio.run(coro)


REVOKED: set[tuple[str, str]] = set()


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    from config import settings as settings_mod
    from connectors.dune_feeder import platform_labels
    from connectors.external_account_observability import trading_service
    from governance.consent import authority

    reset_in_memory_stores()
    platform_labels.reset_stores_for_tests()
    trading_service.reset_repo_for_tests()
    trading_service._stats = None
    REVOKED.clear()

    async def with_receipt(tenant_id, subject_id, anonymous_id, purpose, **_):
        allowed = (subject_id, purpose) not in REVOKED
        return SimpleNamespace(allowed=allowed, reason_code=None if allowed else "consent_revoked",
                               receipt_id=f"rcpt-{subject_id}-{purpose}" if allowed else None)

    async def plain(tenant_id, subject_id, anonymous_id, purpose, **_):
        r = await with_receipt(tenant_id, subject_id, anonymous_id, purpose)
        return r.allowed, r.reason_code

    monkeypatch.setattr(authority, "evaluate_consent_with_receipt", with_receipt)
    monkeypatch.setattr(authority, "evaluate_consent", plain)
    cfg = settings_mod.settings.trading_observability
    monkeypatch.setattr(settings_mod.settings, "trading_observability",
                        type(cfg)(enabled=True, platform_labels_enabled=True, olympus_query_ids=()))
    yield
    reset_in_memory_stores()


def base(kind="fill", **over):
    obs = {
        "kind": kind, "provider": "phantom", "provider_event_id": f"evt-{kind}-1",
        "observed_at": "2026-12-20T14:00:00Z", "market_family": "web3", "mode": "live",
        "actor": {"kind": "agent", "id": "sniper-1"},
        "principal": {"kind": "human", "id": "user-7"}, "delegation_id": "del-1",
        "portfolio_id": "pf-main",
        "route": [
            {"role": "wallet_app", "platform_id": "phantom"},
            {"role": "aggregator", "platform_id": "jupiter"},
            {"role": "venue", "platform_id": "raydium"},
            {"role": "pool", "chain_id": "solana", "contract_address": SOL_POOL},
        ],
        "instrument": {"asset_class": "token", "symbol": "SNURF", "chain_id": "solana",
                       "address": "So11111111111111111111111111111111111111112"},
        "quote_asset": "SOL",
        "details": {"quantity": "1250.5", "price": "0.00041", "fee": "0.000005",
                    "transaction_hash": "5h3x", "wallet_address": "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU",
                    "chain_id": "solana"},
    }
    obs.update(over)
    return obs


# ── Model ──────────────────────────────────────────────────────────────────

def test_fifteen_kinds_map_onto_canonical_events():
    assert len(OBSERVATION_KINDS) == 15
    assert set(KIND_EVENT) == set(OBSERVATION_KINDS)


def test_canonical_events_exist():
    from actions.agentic_observability import pipeline

    for event in KIND_EVENT.values():
        assert event in pipeline.CANONICAL_EVENT_TYPES


@pytest.mark.parametrize("mutate,needle", [
    (lambda o: o["details"].__setitem__("price", 0.1), "float"),
    (lambda o: o.update(principal=None), "delegation_id needs a principal"),
    (lambda o: o.update(delegation_id=None), "delegation_id"),
    (lambda o: o.update(actor={"kind": "human", "id": "u"}, ), "only an agent acts"),
    (lambda o: o.update(principal={"kind": "agent", "id": "sniper-1"}), "principal must differ"),
    (lambda o: o["details"].pop("transaction_hash"), "order_id or transaction_hash"),
    (lambda o: o.update(execution_by_aether=True), "execution_by_aether"),
    (lambda o: o["details"].__setitem__("private_key", "x"), "execution or secret"),
    (lambda o: o.update(observed_at="2026-12-20 14:00"), "ISO-8601"),
    (lambda o: o.update(route=[{"role": "venue", "platform_id": "raydium", "hostname": "raydium.io"}]), "exactly one"),
    (lambda o: o.update(route=[{"role": "venue", "platform_id": "raydium"}] * 17), "at most 16"),
])
def test_validation_rejects_bad_reports(mutate, needle):
    from pydantic import ValidationError

    obs = base()
    mutate(obs)
    with pytest.raises(ValidationError) as err:
        TradingObservation.model_validate(obs)
    assert needle in str(err.value)


def test_operating_modes_and_owner():
    direct = TradingObservation.model_validate(base(actor={"kind": "human", "id": "user-7"}, principal=None, delegation_id=None))
    auto = TradingObservation.model_validate(base(principal=None, delegation_id=None))
    a2a = TradingObservation.model_validate(base(principal={"kind": "agent", "id": "chief"}))
    delegated = TradingObservation.model_validate(base())
    assert (direct.operating_mode, direct.owner.id) == ("direct_human", "user-7")
    assert (auto.operating_mode, auto.owner.id) == ("autonomous_agent", "sniper-1")
    assert (delegated.operating_mode, delegated.owner.id) == ("delegated_agent", "user-7")
    assert (a2a.operating_mode, a2a.owner.kind) == ("delegated_agent", "agent")


def test_kind_rules():
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="broker-held stop needs stop_order_id"):
        TradingObservation.model_validate(base("order", market_family="brokerage", details={
            "order_id": "o1", "status": "open", "side": "buy", "quantity": "10",
            "stop": {"kind": "broker_held"}}))
    TradingObservation.model_validate(base("order", details={
        "order_id": "o1", "status": "open", "side": "buy", "quantity": "10",
        "stop": {"kind": "intended", "stop_price": "95"}}))
    with pytest.raises(ValidationError, match="wins plus losses"):
        TradingObservation.model_validate(base("session", details={"trades": 70, "wins": 55, "losses": 20}))
    with pytest.raises(ValidationError, match="pool_id"):
        TradingObservation.model_validate(base("liquidity", details={"action": "add_liquidity", "chain_id": "solana"}))
    with pytest.raises(ValidationError, match="outcome contract"):
        TradingObservation.model_validate(base("position", market_family="prediction_market",
                                               instrument={"asset_class": "outcome_contract", "market_id": "m1"},
                                               details={"direction": "long", "quantity": "5"}))


def test_review_consistency_flags_approvals_over_failing_or_stale_gates():
    gates = [
        {"name": "authority", "outcome": "pass"},
        {"name": "freshness", "outcome": "pass", "age_ms": 12000, "max_age_ms": 10000},
        {"name": "creator_history", "outcome": "timeout"},
    ]
    approved = TradingObservation.model_validate(base("review", policy_id="seven-gate", policy_version="v3",
                                                      details={"decision": "approved", "gates": gates}))
    result = review_consistency(approved)
    assert result["status"] == "inconsistent"
    assert set(result["non_passing_gates"]) == {"freshness", "creator_history"}
    vetoed = TradingObservation.model_validate(base("review", policy_id="desk", details={
        "decision": "vetoed", "reason": "58% wash volume", "gates": [{"name": "wash", "outcome": "fail", "value": "0.58"}]}))
    assert review_consistency(vetoed)["status"] == "consistent"


def _seven(**outcomes):
    gates = []
    for name in ("authority", "sell_simulation", "liquidity", "concentration",
                 "creator_history", "final_quote", "freshness"):
        if outcomes.get(name) == "omit":
            continue
        gates.append({"name": name, "outcome": outcomes.get(name, "pass")})
    return gates


def _review(details):
    return TradingObservation.model_validate(base("review", policy_id="seven-gate", policy_version="v3",
                                                  details=details))


def test_seven_gate_checklist_counts_a_gate_left_out_as_missing():
    result = review_consistency(_review({"decision": "approved", "checklist": "seven_gate",
                                         "gates": _seven(final_quote="omit")}))
    assert result["status"] == "inconsistent"
    assert result["checklist"]["missing_gates"] == ["final_quote"]
    assert result["non_passing_gates"] == ["final_quote"]
    complete = review_consistency(_review({"decision": "approved", "checklist": "seven_gate", "gates": _seven()}))
    assert complete["status"] == "consistent" and complete["checklist"]["missing_gates"] == []


def test_a_missing_creator_history_passes_only_with_explicit_reduced_sizing():
    full = review_consistency(_review({"decision": "approved", "checklist": "seven_gate",
                                       "gates": _seven(creator_history="missing"), "sizing": "full"}))
    assert full["status"] == "inconsistent"
    assert "approval with a missing creator history needs explicit reduced sizing" in full["reasons"]
    reduced = review_consistency(_review({"decision": "approved", "checklist": "seven_gate", "sizing": "reduced",
                                          "size_fraction": "0.25", "gates": _seven(creator_history="missing")}))
    assert reduced["status"] == "consistent"
    assert reduced["checklist"]["reduced_sizing_for"] == ["creator_history"]
    # Reduced sizing waives only a missing history, never a failing or timed-out gate.
    timeout = review_consistency(_review({"decision": "approved", "checklist": "seven_gate", "sizing": "reduced",
                                          "gates": _seven(creator_history="timeout")}))
    assert timeout["status"] == "inconsistent" and timeout["non_passing_gates"] == ["creator_history"]
    with pytest.raises(ValueError, match="size_fraction"):
        _review({"decision": "approved", "sizing": "full", "size_fraction": "0.5", "gates": _seven()})
    with pytest.raises(ValueError, match="checklist"):
        _review({"decision": "approved", "checklist": "eight_gate", "gates": _seven()})


def test_a_gate_reported_as_passing_beyond_its_own_threshold_fails():
    gates = _seven()
    gates[3] = {"name": "concentration", "outcome": "pass", "value": "0.42", "threshold": "0.30",
                "comparison": "at_most"}
    gates[2] = {"name": "liquidity", "outcome": "pass", "value": "50000", "threshold": "25000",
                "comparison": "at_least"}
    result = review_consistency(_review({"decision": "approved", "checklist": "seven_gate", "gates": gates}))
    assert result["non_passing_gates"] == ["concentration"]
    assert "gate concentration reported pass beyond its own threshold" in result["reasons"]


@pytest.mark.parametrize("value, threshold", [("NaN", "0.30"), ("0.42", "sNaN"), ("Infinity", "0.30"),
                                              ("not-a-number", "0.30")])
def test_a_compared_gate_needs_finite_decimal_value_and_threshold(value, threshold):
    from connectors.external_account_observability import trading_service as svc

    gates = _seven()
    gates[3] = {"name": "concentration", "outcome": "pass", "value": value, "threshold": threshold,
                "comparison": "at_most"}
    bad = base("review", provider_event_id="evt-nan", policy_id="seven-gate", policy_version="v3",
               details={"decision": "approved", "checklist": "seven_gate", "gates": gates})
    with pytest.raises(ValueError):
        TradingObservation.model_validate(bad)
    # One unreadable gate rejects only its own report; the rest of the batch is stored.
    out = _run(svc.ingest_batch(T, [bad, base(provider_event_id="evt-ok")]))
    assert out["counts"] == {"invalid": 1, "accepted": 1}


def test_orders_report_their_protection_and_a_required_stop_must_be_broker_held():
    from connectors.external_account_observability.trading import order_protection

    def order(**details):
        d = {"order_id": "o-1", "status": "open", "side": "buy", "quantity": "10", **details}
        return TradingObservation.model_validate(base("order", market_family="brokerage", details=d,
                                                      route=[], instrument={"asset_class": "stock", "symbol": "AAPL"}))

    held = order(stop={"kind": "broker_held", "stop_order_id": "s-1", "stop_price": "180"}, protection_required=True)
    assert review_consistency(held) == {"status": "consistent", "reasons": [], "protection": "broker_held"}
    intended = order(stop={"kind": "intended", "stop_price": "180"}, protection_required=True)
    assert order_protection(intended)["status"] == "inconsistent"
    assert order_protection(order())["protection"] == "none"
    assert order_protection(order())["status"] == "consistent"  # reported, not judged
    with pytest.raises(ValueError, match="protection_required"):
        order(protection_required="yes")


# ── Intake ─────────────────────────────────────────────────────────────────

def test_intake_resolves_route_stores_once_and_projects():
    from connectors.external_account_observability import trading_service as svc

    first = _run(svc.ingest_one(T, base()))
    assert first.status == "accepted"
    assert [s["status"] for s in first.route] == ["known", "known", "known", "unknown"]
    retry = _run(svc.ingest_one(T, base()))
    assert retry.status == "duplicate" and retry.observation_id == first.observation_id
    changed = base()
    changed["details"]["quantity"] = "9"
    assert _run(svc.ingest_one(T, changed)).status == "conflict"
    rows = list(_IN_MEMORY_STORES["trading_observations"].values())
    assert len(rows) == 1
    row = rows[0]
    assert (row["owner_id"], row["actor_id"], row["operating_mode"]) == ("user-7", "sniper-1", "delegated_agent")
    assert row["details"]["quantity"] == "1250.5"
    assert sorted(row["consent_receipts"]) == ["rcpt-user-7-financial_activity", "rcpt-user-7-web3"]
    bronze = list(_IN_MEMORY_STORES.get("bronze_sdk_events", {}).values())
    assert len(bronze) == 1 and len(_IN_MEMORY_STORES.get("event_outbox", {})) == 1



def test_a_retry_finishes_a_projection_that_failed_after_storage(monkeypatch):
    from connectors.external_account_observability import trading_service as svc

    real_graph = svc._project_graph
    calls = {"spine": 0, "graph": 0}

    async def failing_graph(*args, **kwargs):
        calls["graph"] += 1
        return None  # the graph write failed after the observation was stored

    real_spine = svc._project_spine

    async def counting_spine(*args, **kwargs):
        calls["spine"] += 1
        return await real_spine(*args, **kwargs)

    monkeypatch.setattr(svc, "_project_graph", failing_graph)
    monkeypatch.setattr(svc, "_project_spine", counting_spine)
    first = _run(svc.ingest_one(T, base()))
    assert first.status == "accepted" and first.graph_mutations == 0
    row = _IN_MEMORY_STORES["trading_observations"][first.observation_id]
    assert row["projection"] == {"spine": True}

    monkeypatch.setattr(svc, "_project_graph", real_graph)
    retry = _run(svc.ingest_one(T, base()))
    assert retry.status == "duplicate"
    # Only the failed graph projection ran again; the spine was not re-sent.
    assert calls == {"spine": 1, "graph": 1}
    assert _IN_MEMORY_STORES["trading_observations"][first.observation_id]["projection"] == {
        "spine": True, "graph": True}
    _run(svc.ingest_one(T, base()))
    assert calls["spine"] == 1 and len(_IN_MEMORY_STORES.get("event_outbox", {})) == 1

def test_a_graph_write_reported_as_failed_stays_pending(monkeypatch):
    """persist_mutations reports failures in its result rather than raising;
    a failed or partial graph write must not be recorded as done."""
    from actions.agentic_observability import foundation
    from connectors.external_account_observability import trading_service as svc

    real_persist = foundation.persist_mutations

    for status in ("failed", "partial"):
        async def reporting(mutations, *, tenant_id, trace_id=None, _status=status):
            return foundation.GraphProjectionResult(
                graph_mutations_built=len(mutations), graph_mutations_persisted=1,
                graph_projection_status=_status,
            )

        monkeypatch.setattr(foundation, "persist_mutations", reporting)
        first = _run(svc.ingest_one(T, base(provider_event_id=f"evt-{status}")))
        assert first.status == "accepted" and first.graph_mutations == 0
        row = _IN_MEMORY_STORES["trading_observations"][first.observation_id]
        assert row["projection"] == {"spine": True}

        monkeypatch.setattr(foundation, "persist_mutations", real_persist)
        _run(svc.ingest_one(T, base(provider_event_id=f"evt-{status}")))
        assert _IN_MEMORY_STORES["trading_observations"][first.observation_id]["projection"] == {
            "spine": True, "graph": True}


def test_concurrent_intake_counts_every_outcome(monkeypatch):
    """Writers that read the same counter row must not overwrite each other."""
    import asyncio

    from connectors.external_account_observability import trading_service as svc

    repo = svc.TradingIntakeStatsRepository()
    real_find = repo.find_by_id

    async def yielding_find(record_id):
        row = await real_find(record_id)
        await asyncio.sleep(0)  # let the other writers read the same snapshot
        return row

    monkeypatch.setattr(repo, "find_by_id", yielding_find)
    monkeypatch.setattr(svc, "_stats", repo)
    accepted = svc.IntakeResult(status="accepted", route=[])

    async def run():
        await svc._count_outcome(T, "phantom", accepted)
        await asyncio.gather(*(svc._count_outcome(T, "phantom", accepted) for _ in range(10)))

    _run(run())
    rows = [r for r in _IN_MEMORY_STORES["trading_intake_stats"].values()
            if r.get("tenant_id") == T and r.get("provider") == "phantom"]
    assert len(rows) == 1
    assert rows[0]["counts"]["accepted"] == 11 and rows[0]["revision"] == 11


def test_newest_observed_orders_by_observation_time_before_the_limit(monkeypatch):
    """On PostgreSQL find_many cannot sort by observed_at; the dedicated query must."""
    import json as _json

    from connectors.external_account_observability import trading_service as svc

    captured: dict = {}

    class _Conn:
        async def fetch(self, sql, *args):
            captured["sql"], captured["args"] = sql, args
            return [{"data": _json.dumps({"tenant_id": T, "observation_id": "o-new"})},
                    {"data": {"tenant_id": "other", "observation_id": "o-leak"}}]

    class _Acquire:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *exc):
            return False

    class _Pool:
        def acquire(self):
            return _Acquire()

    repository = svc.TradingObservationRepository()

    async def pool():
        return _Pool()

    async def table():
        return None

    monkeypatch.setattr(repository, "_ensure_pool", pool)
    monkeypatch.setattr(repository, "_ensure_table", table)
    rows = _run(repository.newest_observed(T, "actor_id", "agent-1", limit=51))
    sql = " ".join(captured["sql"].split())
    assert "ORDER BY (data->>'observed_at')::timestamptz DESC" in sql and "LIMIT $3" in sql
    assert "data->>'actor_id' = $2" in sql and captured["args"] == (T, "agent-1", 51)
    assert [r["observation_id"] for r in rows] == ["o-new"]  # another tenant's row is dropped
    with pytest.raises(ValueError):
        _run(repository.newest_observed(T, "data'); DROP TABLE x; --", "v", limit=1))


def test_activity_and_coverage_read_by_observation_time(monkeypatch):
    from config.settings import settings
    from connectors.external_account_observability import trading_coverage
    from connectors.external_account_observability import trading_service as svc
    from identity.profile import trading as profile_trading

    calls: list = []
    real = svc.TradingObservationRepository.newest_observed

    async def spy(self, tenant_id, field, value, *, limit, **bounds):
        calls.append((field, limit))
        return await real(self, tenant_id, field, value, limit=limit, **bounds)

    monkeypatch.setattr(svc.TradingObservationRepository, "newest_observed", spy)
    _run(svc.ingest_one(T, base()))
    if settings.trading_observability.enabled:
        _run(profile_trading.recent_activity(T, "sniper-1"))
        assert {f for f, _ in calls} >= {"actor_id", "owner_id", "principal_id"}
    _run(trading_coverage.coverage(T, days=7))
    assert ("provider", 1) in calls


def test_same_event_id_from_another_tenant_is_independent():
    from connectors.external_account_observability import trading_service as svc

    a = _run(svc.ingest_one(T, base()))
    b = _run(svc.ingest_one("tenant-b", base()))
    assert a.status == b.status == "accepted" and a.observation_id != b.observation_id


def test_consent_is_checked_for_human_actor_and_principal():
    from connectors.external_account_observability import trading_service as svc

    REVOKED.add(("user-7", "web3"))
    denied = _run(svc.ingest_one(T, base()))
    assert denied.status == "consent_denied" and denied.reason.startswith("web3:")
    # An autonomous agent needs no receipt of its own.
    auto = _run(svc.ingest_one(T, base(principal=None, delegation_id=None, provider_event_id="auto-1")))
    assert auto.status == "accepted"


def test_rejection_creates_no_fill_and_batch_limits():
    from connectors.external_account_observability import trading_service as svc

    rejection = base("rejection", provider_event_id="rej-1", desk={"team_id": "desk-1", "role": "RISK", "ticket_id": "t-9"},
                     details={"reason": "58% of volume flagged as wash trading"})
    out = _run(svc.ingest_batch(T, [rejection, base()]))
    assert out["counts"] == {"accepted": 2}
    kinds = sorted(r["kind"] for r in _IN_MEMORY_STORES["trading_observations"].values())
    assert kinds == ["fill", "rejection"]
    bronze_events = sorted(r.get("event_type") for r in _IN_MEMORY_STORES["bronze_sdk_events"].values())
    assert bronze_events == ["agent_trade_fill_observed", "agent_trade_rejection_observed"]
    with pytest.raises(ValueError):
        _run(svc.ingest_batch(T, []))
    with pytest.raises(ValueError):
        _run(svc.ingest_batch(T, [base()] * 101))


def test_graph_relationships_carry_no_amounts_and_are_keyed_per_relationship():
    from connectors.external_account_observability.trading_graph import build_trading_mutations
    from graph.web3.trading_platforms import TradingPlatformCatalog

    obs = TradingObservation.model_validate(base())
    route = TradingPlatformCatalog.for_sources().classify_route([s.model_dump(exclude_none=True) for s in obs.route])
    v1, e1 = build_trading_mutations(T, obs, "obs-1", route)
    v2, e2 = build_trading_mutations(T, obs, "obs-2", route)
    types = sorted(e.edge_type for e in e1)
    assert types.count("PORTFOLIO_ROUTED_VIA") == 3  # the unknown pool is not projected
    assert "DELEGATES_TRADING_TO" in types and "PORTFOLIO_USES_WALLET" in types
    assert [e.properties["idempotency_key"] for e in e1] == [e.properties["idempotency_key"] for e in e2]
    for edge in e1:
        flat = str(edge.properties)
        assert "1250.5" not in flat and "0.00041" not in flat and "t-9" not in flat


# ── Reads ──────────────────────────────────────────────────────────────────

def test_reads_recheck_web3_consent_when_a_brokerage_report_names_a_chain():
    """Intake needs web3 consent when the route or instrument names a chain, not
    only for the web3 market family; reads must recheck the same purposes."""
    from connectors.external_account_observability import trading_service as svc
    from connectors.external_account_observability.trading import stored_consent_purposes
    from identity.profile.trading import recent_activity

    obs = base(provider_event_id="tok-1", market_family="brokerage", mode="paper", route=[],
               instrument={"asset_class": "token", "symbol": "USDC", "chain_id": "solana"})
    result = _run(svc.ingest_one(T, obs))
    assert result.status == "accepted", result.reason
    row = _IN_MEMORY_STORES["trading_observations"][result.observation_id]
    assert row["consent_purposes"] == ["financial_activity", "web3"]
    assert _run(recent_activity(T, "user-7"))["state"] == "available"
    REVOKED.add(("user-7", "web3"))
    after = _run(recent_activity(T, "user-7"))
    assert after["state"] == "suppressed" and after["items"] == []
    # A row stored before purposes were recorded rebuilds the same rule.
    legacy = {k: v for k, v in row.items() if k != "consent_purposes"}
    assert stored_consent_purposes(legacy) == ["financial_activity", "web3"]
    assert stored_consent_purposes({"market_family": "brokerage", "route": [{"key_type": "contract"}]}) == [
        "financial_activity", "web3"]
    assert stored_consent_purposes({"market_family": "brokerage", "route": []}) == ["financial_activity"]


def test_profile_reads_roles_suppression_and_states():
    from connectors.external_account_observability import trading_service as svc
    from identity.profile.trading import agent_trading, recent_activity

    assert _run(recent_activity(T, "user-7"))["state"] == "empty"
    _run(svc.ingest_one(T, base()))
    _run(svc.ingest_one(T, base("review", provider_event_id="rev-1", policy_id="desk", strategy_id="pump-scalp",
                                desk={"team_id": "desk-1", "role": "RISK", "ticket_id": "t-9"},
                                details={"decision": "vetoed", "gates": [{"name": "wash", "outcome": "fail"}]})))
    human = _run(recent_activity(T, "user-7"))
    assert human["state"] == "available" and human["shown"] == 2
    assert all(i["roles"] == ["owner", "principal"] for i in human["items"])
    agent = _run(agent_trading(T, "sniper-1"))
    assert agent["desk_roles"] == ["RISK"] and agent["strategies"] == ["pump-scalp"]
    assert [d["kind"] for d in agent["decisions"]] == ["review"]
    assert {p["platform_id"] for p in agent["platforms"]} == {"phantom", "jupiter-app", "raydium"}
    assert agent["principals"] == [{"kind": "human", "id": "user-7"}]
    REVOKED.add(("user-7", "financial_activity"))
    after = _run(recent_activity(T, "user-7"))
    assert after["state"] == "suppressed" and after["suppressed"] == 2 and after["items"] == []
    assert _run(recent_activity("tenant-b", "user-7"))["state"] == "empty"


def test_history_is_bounded_and_says_so():
    from connectors.external_account_observability import trading_service as svc
    from identity.profile.trading import recent_activity

    for i in range(55):
        _run(svc.ingest_one(T, base(principal=None, delegation_id=None, provider_event_id=f"e{i:02d}",
                                    observed_at=f"2026-12-20T14:{i:02d}:00Z")))
    out = _run(recent_activity(T, "sniper-1"))
    assert out["shown"] == 50 and out["truncated"] is True
    assert out["items"][0]["observed_at"] == "2026-12-20T14:54:00Z"


def test_reads_are_unavailable_when_the_feature_is_off(monkeypatch):
    from config import settings as settings_mod
    from identity.profile.trading import recent_activity

    cfg = settings_mod.settings.trading_observability
    monkeypatch.setattr(settings_mod.settings, "trading_observability", type(cfg)())
    assert _run(recent_activity(T, "user-7"))["state"] == "unavailable"


def test_coverage_reports_denominators():
    from connectors.external_account_observability import trading_service as svc
    from connectors.external_account_observability.trading_coverage import coverage

    _run(svc.ingest_one(T, base()))
    _run(svc.ingest_one(T, base()))
    bad = base(provider_event_id="bad-1")
    bad["delegation_id"] = None
    _run(svc.ingest_one(T, bad))
    out = _run(coverage(T))
    src = {s["provider"]: s for s in out["sources"]}["phantom"]
    assert src["attempts"] == 3 and src["accepted"] == 1
    assert src["duplicates"] == {"numerator": 1, "denominator": 3, "rate": 0.3333}
    assert src["unknown_route_steps"]["numerator"] == 1 and src["unknown_route_steps"]["denominator"] == 4
    assert out["label_feeds"]["tenant_dune"]["state"] == "no_grant"


def test_coverage_counts_only_the_requested_window():
    from connectors.external_account_observability import trading_service as svc
    from connectors.external_account_observability.trading_coverage import coverage

    _run(svc.stats_repo().insert("old-day", {
        "stats_id": "old-day", "tenant_id": T, "provider": "phantom", "day": "2020-01-01",
        "counts": {"accepted": 40, "route_steps": 80},
    }))
    _run(svc.ingest_one(T, base()))
    src = {s["provider"]: s for s in _run(coverage(T, days=7))["sources"]}["phantom"]
    assert src["attempts"] == 1 and src["accepted"] == 1


def _client():
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from connectors.external_account_observability.trading_routes import router

    class _Tenant:
        tenant_id = T
        user_id = "admin-1"

        def require_permission(self, perm):
            return None

    app = FastAPI()

    @app.middleware("http")
    async def _mw(request: Request, call_next):
        request.state.tenant = _Tenant()
        return await call_next(request)

    app.include_router(router)
    return TestClient(app)


def test_routes_round_trip():
    client = _client()
    r = client.post("/v1/observability/external-accounts/trading-observations", json=base())
    assert r.status_code == 201, r.text
    assert client.post("/v1/observability/external-accounts/trading-observations", json=base()).status_code == 200
    bad = copy.deepcopy(base())
    bad["details"]["price"] = 1.5
    assert client.post("/v1/observability/external-accounts/trading-observations", json=bad).status_code == 422
    batch = client.post("/v1/observability/external-accounts/trading-observations/batch",
                        json={"observations": [base(provider_event_id="b1")]})
    assert batch.status_code == 200 and batch.json()["counts"] == {"accepted": 1}
    found = client.get("/v1/web3/trading-platforms", params={"q": "raydium"}).json()
    assert {i["platform_id"] for i in found["items"]} >= {"raydium", "raydium-solana"}
    assert found["registry"]["references"] == 94
    cls = client.post("/v1/web3/classify/trading-platform", json={"step": {"hostname": "app.uniswap.org"}}).json()
    assert cls["match"]["platform"]["platform_id"] == "uniswap-app"
    feed = client.put("/v1/integrations/connectors/dune/platform-feed",
                      json={"query_ids": ["https://dune.com/queries/42"], "authorize_private_labels": True})
    assert feed.status_code == 200 and feed.json()["grant"]["state"] == "active"
    assert client.post("/v1/integrations/connectors/dune/platform-feed/revoke").json()["grant"]["state"] == "revoked"
    assert client.get("/v1/profile/user-7/trading-activity").json()["data"]["state"] == "available"
    assert client.get("/v1/profile/sniper-1/agent/trading").json()["data"]["state"] == "available"
    assert client.get("/v1/observability/external-accounts/trading-observations/coverage").status_code == 200


def test_two_tenants_reporting_the_same_platform_both_finish_graph_projection():
    """Platform, instrument and wallet vertices must not be owned by whichever
    tenant reported them first, or the second tenant's graph write never lands."""
    from connectors.external_account_observability import trading_service as svc

    a = _run(svc.ingest_one(T, base()))
    b = _run(svc.ingest_one("tenant-b", base()))
    rows = _IN_MEMORY_STORES["trading_observations"]
    assert a.status == b.status == "accepted"
    assert rows[a.observation_id]["projection"] == {"spine": True, "graph": True}
    assert rows[b.observation_id]["projection"] == {"spine": True, "graph": True}


def test_a_retry_does_not_publish_a_pending_projection_after_consent_is_revoked(monkeypatch):
    from connectors.external_account_observability import trading_service as svc

    calls = {"graph": 0}
    real_graph = svc._project_graph

    async def failing_graph(*args, **kwargs):
        calls["graph"] += 1
        return None

    monkeypatch.setattr(svc, "_project_graph", failing_graph)
    first = _run(svc.ingest_one(T, base()))
    assert first.status == "accepted" and calls["graph"] == 1
    REVOKED.add(("user-7", "financial_activity"))
    monkeypatch.setattr(svc, "_project_graph", real_graph)
    retry = _run(svc.ingest_one(T, base()))
    assert retry.status == "consent_denied" and retry.observation_id == first.observation_id
    assert _IN_MEMORY_STORES["trading_observations"][first.observation_id]["projection"] == {"spine": True}
    # Once consent is back the same retry finishes the projection.
    REVOKED.clear()
    assert _run(svc.ingest_one(T, base())).status == "duplicate"
    assert _IN_MEMORY_STORES["trading_observations"][first.observation_id]["projection"] == {
        "spine": True, "graph": True}


def test_impossible_timestamps_are_refused_and_offsets_order_by_instant():
    from connectors.external_account_observability import trading_service as svc
    from connectors.external_account_observability.trading import observed_instant
    from identity.profile.trading import recent_activity

    bad = _run(svc.ingest_one(T, base(provider_event_id="bad-ts", observed_at="2026-99-99T99:99:99Z")))
    assert bad.status == "invalid"
    assert observed_instant("2026-12-20T14:00:00.123456789Z") is not None
    # 23:00+14:00 is 09:00Z, five hours before 14:00Z, although its text sorts later.
    _run(svc.ingest_one(T, base(provider_event_id="early", observed_at="2026-12-20T23:00:00+14:00")))
    _run(svc.ingest_one(T, base(provider_event_id="late", observed_at="2026-12-20T14:00:00Z")))
    items = _run(recent_activity(T, "user-7"))["items"]
    assert [i["observed_at"] for i in items] == ["2026-12-20T14:00:00Z", "2026-12-20T23:00:00+14:00"]


@pytest.mark.parametrize("offset", ["+14:01", "+16:00", "-14:30", "-23:59"])
def test_offsets_beyond_real_time_zones_are_refused(offset):
    # PostgreSQL's timestamptz cast refuses displacements of 16 hours or more,
    # and reads order and window by that cast, so one such report would fail
    # every read naming its parties. Real zones lie within -12:00..+14:00.
    from connectors.external_account_observability import trading_service as svc

    bad = _run(svc.ingest_one(T, base(provider_event_id=f"tz{offset}", observed_at=f"2026-12-20T14:00:00{offset}")))
    assert bad.status == "invalid" and "offset" in (bad.reason or "")


@pytest.mark.parametrize("offset", ["+14:00", "-12:00", "+05:45", "-00:00"])
def test_real_time_zone_offsets_are_accepted(offset):
    from connectors.external_account_observability import trading_service as svc

    ok = _run(svc.ingest_one(T, base(provider_event_id=f"tz{offset}", observed_at=f"2026-12-20T14:00:00{offset}")))
    assert ok.status == "accepted"


def test_coverage_finds_the_newest_report_for_a_mixed_case_provider():
    from connectors.external_account_observability import trading_service as svc
    from connectors.external_account_observability.trading_coverage import coverage

    _run(svc.ingest_one(T, base(provider="Phantom")))
    source = next(s for s in _run(coverage(T))["sources"] if s["provider"] == "phantom")
    assert source["accepted"] == 1 and source["newest_observed_at"] is not None


def test_reports_about_the_same_portfolio_do_not_duplicate_relationship_edges():
    from collections import Counter

    from connectors.external_account_observability import trading_service as svc
    from dependencies.providers import get_graph

    _run(svc.ingest_one(T, base()))
    _run(svc.ingest_one(T, base(provider_event_id="evt-fill-2")))
    edges, _ = _run(get_graph().get_edges_for_tenant(T))
    keys = [e.properties.get("idempotency_key") for e in edges]
    assert keys and max(Counter(keys).values()) == 1


def test_opposing_outcomes_of_one_market_are_different_instruments():
    from connectors.external_account_observability.trading import TradingObservation
    from connectors.external_account_observability.trading_graph import build_trading_mutations

    def instrument_vertex(outcome):
        obs = TradingObservation.model_validate(base(
            market_family="prediction_market", route=[],
            instrument={"asset_class": "outcome_contract", "market_id": "market-1", "outcome": outcome}))
        vertices, _ = build_trading_mutations(T, obs, "oid", [])
        return next(v.vertex_id for v in vertices if ":instrument:" in v.vertex_id)

    assert instrument_vertex("yes") != instrument_vertex("no")


def test_a_revoked_label_grant_withholds_stored_route_labels_on_read():
    from connectors.dune_feeder import platform_labels as pl
    from connectors.external_account_observability import trading_service as svc
    from identity.profile.trading import agent_trading, recent_activity

    result = {"execution_id": "exec-1", "state": "QUERY_STATE_COMPLETED", "is_execution_finished": True,
              "result": {"rows": [{"project": "private-pool", "label": "Private pool", "category": "dex",
                                   "blockchain": "solana", "project_contract_address": SOL_POOL}],
                         "metadata": {"total_row_count": 1}}}

    def pool_steps():
        items = _run(recent_activity(T, "user-7"))["items"]
        return [s for s in items[0]["route"] if s.get("role") == "pool"]

    _run(pl.configure_tenant_feed(T, ["123"], authorize_private_labels=True, hourly=False))
    _run(pl.publish("tenant_dune", T, "123", result))
    assert _run(svc.ingest_one(T, base())).status == "accepted"
    assert pool_steps()[0]["platform"]["platform_id"] == "private-pool"

    _run(pl.set_grant(T, "tenant_dune", state="revoked", rights=["lake", "graph", "insights"], actor_id="u"))
    step = pool_steps()[0]
    assert step["status"] == "unknown" and step["withheld"] == "label_grant_inactive"
    assert "platform" not in step and "tenant_dune" not in step["sources"]
    platforms = {p["platform_id"] for p in _run(agent_trading(T, "sniper-1"))["platforms"]}
    assert "private-pool" not in platforms


def test_agent_reports_carry_the_agent_into_the_silver_projection_properties():
    from connectors.external_account_observability import trading_service as svc

    assert _run(svc.ingest_one(T, base())).status == "accepted"
    bronze = list(_IN_MEMORY_STORES["bronze_sdk_events"].values())
    assert len(bronze) == 1
    # The Silver projector reads properties.agentId; context.agentId alone is not enough.
    assert bronze[0]["payload"]["properties"]["agentId"] == "sniper-1"


def test_a_report_an_erasure_covers_is_not_stored_again():
    from connectors.external_account_observability import trading_service as svc
    from governance.consent.erasure_fence import record_erasure_markers

    # user-7 was erased after this activity; a provider replays the old report.
    _run(record_erasure_markers(T, user_id="user-7", anonymous_id=None, submitted_at="2026-12-21T00:00:00Z"))
    replay = _run(svc.ingest_one(T, base()))
    assert (replay.status, replay.reason) == ("consent_denied", "subject_erased")
    assert not _IN_MEMORY_STORES.get("trading_observations")
    # Activity observed after the erasure is new data.
    later = _run(svc.ingest_one(T, base(provider_event_id="evt-later", observed_at="2026-12-22T09:00:00Z")))
    assert later.status == "accepted"


# ── Reconciliation ─────────────────────────────────────────────────────────

def _broker(kind, eid, at, details, **over):
    return base(kind, provider="alpaca", provider_event_id=eid, observed_at=at, market_family="brokerage",
                route=[], instrument={"asset_class": "stock", "symbol": "AAPL"}, quote_asset="USD",
                details=details, **over)


def test_reconciliation_matches_fills_to_orders_and_names_each_issue():
    from connectors.external_account_observability import trading_service as svc
    from identity.profile.trading import reconcile_orders

    held = {"kind": "broker_held", "stop_order_id": "s-1", "stop_price": "180"}
    reports = [
        _broker("order", "o1-new", "2026-12-20T14:00:00Z", {"order_id": "o-1", "status": "open", "side": "buy",
                                                             "quantity": "10"}),
        # The newer report of the same order wins.
        _broker("order", "o1-filled", "2026-12-20T14:05:00Z", {"order_id": "o-1", "status": "filled", "side": "buy",
                                                               "quantity": "10", "stop": held,
                                                               "protection_required": True}),
        _broker("fill", "f1", "2026-12-20T14:01:00Z", {"order_id": "o-1", "quantity": "4", "price": "190", "fee": "0.5"}),
        _broker("fill", "f2", "2026-12-20T14:02:00Z", {"order_id": "o-1", "quantity": "6", "price": "190", "fee": "0.25"}),
        _broker("order", "o2", "2026-12-20T15:00:00Z", {"order_id": "o-2", "status": "filled", "side": "buy",
                                                        "quantity": "5", "protection_required": True}),
        _broker("fill", "f3", "2026-12-20T15:01:00Z", {"order_id": "o-2", "quantity": "3", "price": "191"}),
        _broker("order", "o3", "2026-12-20T16:00:00Z", {"order_id": "o-3", "status": "open", "side": "sell",
                                                        "quantity": "2"}),
        _broker("fill", "f4", "2026-12-20T16:01:00Z", {"order_id": "o-3", "quantity": "3", "price": "192"}),
        _broker("fill", "f5", "2026-12-20T16:02:00Z", {"order_id": "o-9", "quantity": "1", "price": "192"}),
        _broker("fill", "f6", "2026-12-20T16:03:00Z", {"order_id": "o-2", "quantity": "1", "price": "191"},
                mode="paper"),
    ]
    out = _run(svc.ingest_batch(T, reports))
    assert out["counts"] == {"accepted": len(reports)}
    view = _run(reconcile_orders(T, "user-7"))
    assert view["state"] == "available"
    by_id = {o["order_id"]: o for o in view["orders"]}
    o1 = by_id["o-1"]
    assert (o1["status"], o1["quantity"], o1["filled_quantity"], o1["fills"]) == ("filled", "10", "10", 2)
    assert o1["fees"] == {"USD": "0.75"} and o1["issues"] == []
    assert o1["protection"] == {"kind": "broker_held", "stop_order_id": "s-1", "required": True}
    assert set(by_id["o-2"]["issues"]) == {"status_says_filled_but_fills_short", "protection_missing",
                                           "fills_in_another_mode"}
    assert set(by_id["o-3"]["issues"]) == {"overfilled", "fills_complete_but_status_open"}
    assert view["orphan_fills"] == 1 and view["issues"]["orphan_fills"] == 1
    # Fees are per mode, never summed across modes.
    assert view["fees_by_mode"] == {"live": {"USD": "0.75"}}


def test_reconciliation_keeps_quantities_and_fees_within_one_mode():
    from connectors.external_account_observability import trading_service as svc
    from identity.profile.trading import reconcile_orders

    reports = [
        # A live order whose only fill was reported in paper mode.
        _broker("order", "o4", "2026-12-20T14:00:00Z", {"order_id": "o-4", "status": "open", "side": "buy",
                                                        "quantity": "10"}),
        _broker("fill", "f7", "2026-12-20T14:01:00Z", {"order_id": "o-4", "quantity": "10", "price": "190",
                                                       "fee": "1"}, mode="paper"),
        # A live and a paper order that share an order ID stay two orders.
        _broker("order", "o5-live", "2026-12-20T15:00:00Z", {"order_id": "o-5", "status": "filled", "side": "buy",
                                                             "quantity": "2"}),
        _broker("order", "o5-paper", "2026-12-20T15:00:30Z", {"order_id": "o-5", "status": "filled", "side": "buy",
                                                              "quantity": "3"}, mode="paper"),
        _broker("fill", "f8", "2026-12-20T15:01:00Z", {"order_id": "o-5", "quantity": "2", "price": "190",
                                                       "fee": "0.5"}),
        _broker("fill", "f9", "2026-12-20T15:02:00Z", {"order_id": "o-5", "quantity": "3", "price": "190",
                                                       "fee": "0.25"}, mode="paper"),
    ]
    out = _run(svc.ingest_batch(T, reports))
    assert out["counts"] == {"accepted": len(reports)}
    view = _run(reconcile_orders(T, "user-7"))
    by = {(o["order_id"], o["mode"]): o for o in view["orders"]}
    o4 = by[("o-4", "live")]
    assert (o4["filled_quantity"], o4["fills"], o4["fees"]) == ("0", 0, {})
    assert o4["issues"] == ["fills_in_another_mode"]
    live5, paper5 = by[("o-5", "live")], by[("o-5", "paper")]
    assert (live5["filled_quantity"], live5["fees"], live5["issues"]) == ("2", {"USD": "0.5"}, [])
    assert (paper5["filled_quantity"], paper5["fees"], paper5["issues"]) == ("3", {"USD": "0.25"}, [])
    # A fill naming an order in another mode is a cross-mode reference, not an orphan.
    assert view.get("orphan_fills", 0) == 0
    assert view["fees_by_mode"] == {"live": {"USD": "0.5"}, "paper": {"USD": "1.25"}}


def test_reconciliation_window_portfolio_consent_and_unavailable(monkeypatch):
    from datetime import datetime, timezone

    from connectors.external_account_observability import trading_service as svc
    from identity.profile.trading import reconcile_orders

    order = {"order_id": "o-1", "status": "open", "side": "buy", "quantity": "1"}
    _run(svc.ingest_batch(T, [
        _broker("order", "early", "2026-12-01T10:00:00Z", {**order, "order_id": "o-early"}),
        _broker("order", "late", "2026-12-20T10:00:00Z", order),
        _broker("order", "other-pf", "2026-12-20T11:00:00Z", {**order, "order_id": "o-pf"}, portfolio_id="pf-2"),
    ]))
    window = _run(reconcile_orders(T, "user-7", after=datetime(2026, 12, 10, tzinfo=timezone.utc)))
    assert sorted(o["order_id"] for o in window["orders"]) == ["o-1", "o-pf"]
    assert window["window"]["from_exclusive"].startswith("2026-12-10")
    one = _run(reconcile_orders(T, "user-7", portfolio_id="pf-2"))
    assert [o["order_id"] for o in one["orders"]] == ["o-pf"]
    # Consent revoked after intake: every row is suppressed, never shown.
    REVOKED.add(("user-7", "financial_activity"))
    hidden = _run(reconcile_orders(T, "user-7"))
    assert hidden["state"] == "suppressed" and hidden["orders"] == [] and hidden["suppressed"] == 3
    REVOKED.clear()
    assert _run(reconcile_orders(T, "nobody"))["state"] == "empty"

    async def broken(*_a, **_k):
        raise RuntimeError("db down")

    monkeypatch.setattr(svc.repo(), "newest_observed", broken)
    assert _run(reconcile_orders(T, "user-7"))["state"] == "unavailable"


def test_reconciliation_route_validates_its_window(monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from connectors.external_account_observability import trading_routes as routes

    monkeypatch.setattr(routes, "require_permission", lambda request, perm: None)
    monkeypatch.setattr(routes, "active_tenant_id", lambda request: T)
    request = SimpleNamespace()
    for bad in ({"from_": "2026-12-01"}, {"to": "yesterday"},
                {"from_": "2026-12-02T00:00:00Z", "to": "2026-12-01T00:00:00Z"}):
        with pytest.raises(HTTPException) as err:
            _run(routes.profile_trading_reconciliation("user-7", request, **{"portfolio_id": None, "from_": None,
                                                                             "to": None, **bad}))
        assert err.value.status_code == 422
    ok = _run(routes.profile_trading_reconciliation("user-7", request, portfolio_id=None,
                                                    from_="2026-12-01T00:00:00Z", to=None))
    assert ok["data"]["state"] == "empty"


def test_a_pending_projection_is_not_finished_after_an_erasure(monkeypatch):
    from connectors.external_account_observability import trading_service as svc
    from governance.consent.erasure_fence import record_erasure_markers

    real_graph = svc._project_graph

    async def failing_graph(*_a, **_k):
        return None

    monkeypatch.setattr(svc, "_project_graph", failing_graph)
    first = _run(svc.ingest_one(T, base()))
    assert first.status == "accepted"
    monkeypatch.setattr(svc, "_project_graph", real_graph)
    # The subject is erased while the stored report's projection is pending.
    _run(record_erasure_markers(T, user_id="user-7", anonymous_id=None, submitted_at="2026-12-21T00:00:00Z"))
    retry = _run(svc.ingest_one(T, base()))
    assert (retry.status, retry.reason) == ("consent_denied", "subject_erased")
    assert _IN_MEMORY_STORES["trading_observations"][first.observation_id]["projection"] == {"spine": True}


def test_reconciliation_orders_by_instant_and_keeps_exact_amounts():
    from connectors.external_account_observability import trading_service as svc
    from identity.profile.trading import reconcile_orders

    big = "1000000000000.000000000000000001"
    held = {"kind": "broker_held", "stop_order_id": 123, "stop_price": "180"}
    reports = [
        # Three hours earlier than o-b despite sorting later as text.
        _broker("order", "oa", "2026-12-20T20:00:00+14:00", {"order_id": "o-a", "status": "open", "side": "buy",
                                                              "quantity": "1"}),
        _broker("order", "ob", "2026-12-20T09:00:00Z", {"order_id": "o-b", "status": "filled", "side": "buy",
                                                         "quantity": big, "stop": held}),
        _broker("fill", "fb", "2026-12-20T09:01:00Z", {"order_id": "o-b", "quantity": big, "price": "1",
                                                        "fee": big}),
    ]
    out = _run(svc.ingest_batch(T, reports))
    assert out["counts"] == {"accepted": len(reports)}
    view = _run(reconcile_orders(T, "user-7"))
    assert [o["order_id"] for o in view["orders"]] == ["o-b", "o-a"]
    ob = view["orders"][0]
    assert (ob["filled_quantity"], ob["fees"], ob["issues"]) == (big, {"USD": big}, [])
    # A numeric broker stop ID is returned as a string, as the web client expects.
    assert ob["protection"]["stop_order_id"] == "123"


def test_a_decimal_beyond_the_supported_precision_is_invalid():
    from connectors.external_account_observability import trading_service as svc

    too_many_digits = "1" * 41
    tiny = "1E-41"
    huge = "1E+41"
    reports = [_broker("order", f"o-{i}", "2026-12-20T09:00:00Z", {"order_id": f"o-{i}", "status": "open",
                                                                   "side": "buy", "quantity": q})
               for i, q in enumerate([too_many_digits, tiny, huge, "1" * 40])]
    out = _run(svc.ingest_batch(T, reports))
    assert out["counts"] == {"invalid": 3, "accepted": 1}


def test_a_null_size_fraction_is_treated_as_omitted():
    from connectors.external_account_observability import trading_service as svc

    gate = {"name": "g1", "outcome": "pass"}
    review = base("review", provider_event_id="rv-null", policy_id="seven-gate", policy_version="v3",
                  details={"decision": "approved",
                                                                  "gates": [gate], "sizing": "full",
                                                                  "size_fraction": None})
    out = _run(svc.ingest_batch(T, [review, base(provider_event_id="after-null")]))
    assert out["counts"] == {"accepted": 2}


def test_reconciliation_marks_amounts_stored_beyond_the_bound_indeterminate():
    from connectors.external_account_observability import trading_service as svc
    from identity.profile.trading import reconcile_orders

    _run(svc.ingest_batch(T, [
        _broker("order", "oi", "2026-12-20T09:00:00Z", {"order_id": "o-i", "status": "filled", "side": "buy",
                                                         "quantity": "1"}),
        _broker("fill", "fi", "2026-12-20T09:01:00Z", {"order_id": "o-i", "quantity": "1", "price": "1",
                                                        "fee": "1"}),
    ]))
    # A row stored before intake bounded amounts.
    long_amount = "1.00000000000000000000000000000000000000001"
    for row in _IN_MEMORY_STORES["trading_observations"].values():
        if row["kind"] == "fill":
            row["details"] = {**row["details"], "quantity": long_amount, "fee": long_amount}
    view = _run(reconcile_orders(T, "user-7"))
    order = view["orders"][0]
    assert order["filled_quantity"] is None and order["fees"] == {}
    assert order["issues"] == ["amounts_indeterminate"]
    assert view["fees_incomplete_modes"] == ["live"] and view["fees_by_mode"] == {}
