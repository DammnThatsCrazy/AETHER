"""Which source is believed, at which moment, and how independent the agreement is."""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from shared.semantic import fact_from_provider_event, fact_from_sdk_event
from shared.semantic.authority_store import SourceAuthorityStore, assess_object, key_view, standing_for_actors
from shared.semantic.source_authority import (
    AuthorityRule, EquivalenceKey, Statement, assess, effective_rule, parse_window,
)
from shared.semantic.store import SemanticFactStore

T0 = datetime(2027, 1, 1, tzinfo=timezone.utc)
LATER = T0 + timedelta(days=30)


def said(key, value, provider="", *, at=0, seen=None, **extra):
    return Statement(statement_id=key, value=value, provider=provider, object_id="o", action="purchased",
                     occurred_at=T0 + timedelta(minutes=at), observed_at=T0 + timedelta(minutes=at if seen is None else seen),
                     **extra)


def rule(key="r", precedence=("shopify", "first_party"), **extra):
    return AuthorityRule(rule_id=key, domain="order", property_path="value", source_precedence=precedence, **extra)


def ask(statements, **options):
    return assess(statements, **{**dict(domain="order", property_path="value", tenant_id="t", as_of=LATER), **options})


def test_agreement_of_one_upstream_is_only_a_report():
    answer, = ask([said("a", "5 USD", "etherscan"), said("b", "5 USD", "alchemy"), said("c", "5 USD", "dune")])
    assert answer["standing"] == "reported" and answer["independent_upstreams"] == ["blockchain"]
    answer, = ask([said("a", "5 USD", "etherscan"), said("b", "5 USD", "circle")])
    assert answer["standing"] == "corroborated"
    # Any number of independent reports is still not a check of the fact itself.
    many = [said(f"s{i}", "5 USD", f"provider{i}") for i in range(20)]
    assert ask(many)[0]["standing"] == "corroborated"
    assert ask([*many, replace(said("v", "5 USD", "node"), verified=True)])[0]["standing"] == "verified"


def test_a_webhook_and_a_poll_of_one_account_are_one_source_and_the_last_word_counts():
    answer, = ask([said("hook", "5 USD", "shopify", account_id="a", source_type="webhook"),
                   said("poll", "7 USD", "shopify", account_id="a", source_type="provider", seen=3)])
    assert (answer["value"], answer["standing"], answer["contradicted"]) == ("7 USD", "reported", False)
    assert answer["repeated_statements"] == 1
    # Two accounts of one provider stay two sources, and one upstream.
    answer, = ask([said("a", "5 USD", "shopify", account_id="a"), said("b", "5 USD", "shopify", account_id="b")])
    assert len(answer["statements"]) == 2 and answer["standing"] == "reported"


def test_a_contradiction_without_a_deciding_rule_stays_open():
    both = [said("a", "5 USD", "shopify"), said("b", "6 USD")]
    answer, = ask(both)
    assert (answer["value"], answer["standing"], answer["reason"]) == (None, "disputed", "no_rule")
    assert all(not item["stands"] for item in answer["statements"])
    answer, = ask(both, rules=[rule()])
    assert (answer["value"], answer["reason"], answer["rule_id"]) == ("5 USD", "precedence", "r")
    # The other value is still shown, and the winner gains nothing from it.
    assert answer["contradicted"] and answer["standing"] == "reported" and len(answer["statements"]) == 2
    assert ask(both, rules=[rule(precedence=("stripe",))])[0]["reason"] == "no_source_in_rule"
    assert ask(both, rules=[rule(conflict_strategy="hold")])[0]["reason"] == "held_for_review"


def test_disagreement_inside_the_preferred_place():
    pair = [said("a", "5 USD", "shopify", account_id="a"), said("b", "6 USD", "shopify", account_id="b", seen=5),
            said("c", "9 USD", "stripe", seen=9)]
    assert ask(pair, rules=[rule()])[0]["reason"] == "preferred_sources_disagree"
    newest, = ask(pair, rules=[rule(conflict_strategy="latest")])
    assert newest["value"] == "6 USD" and newest["reason"] == "latest"
    assert ask(pair, rules=[rule(precedence=("shopify:a",))])[0]["value"] == "5 USD"
    tie = [said("a", "5 USD", "x"), said("b", "6 USD", "y")]
    assert ask(tie, rules=[rule(precedence=(), conflict_strategy="latest")])[0]["value"] is None


def test_the_rule_and_the_evidence_of_that_time_are_used():
    old = rule("old", ("first_party",), valid_from=T0 - timedelta(days=9), valid_to=T0 + timedelta(days=1))
    new = rule("new", ("shopify",), valid_from=T0 + timedelta(days=1))
    both = [said("a", "5 USD", "shopify"), said("b", "6 USD"), said("late", "8 USD", "shopify", seen=60 * 24 * 9)]
    assert ask(both, rules=[old, new], as_of=T0 + timedelta(hours=1))[0]["value"] == "6 USD"
    assert ask(both, rules=[old, new], as_of=T0 + timedelta(days=1))[0]["value"] == "5 USD"
    assert ask(both, rules=[old, new])[0]["value"] == "8 USD"
    assert ask(both, rules=[old, new], as_of=T0 - timedelta(days=1)) == []
    with pytest.raises(ValueError):
        ask(both, as_of=datetime(2027, 1, 1))


def test_the_closest_rule_wins_and_equal_ones_do_not_guess():
    def chosen(*rules, environment="staging"):
        found, why = effective_rule(rules, domain="order", property_path="value", tenant_id="t",
                                    environment_id=environment, as_of=LATER)
        return found.rule_id if found else why

    everywhere, environment = rule("global"), rule("global-env", environment_id="staging")
    tenant, other = rule("tenant", tenant_id="t"), rule("other", tenant_id="u")
    assert chosen(everywhere, environment, tenant, other) == "tenant"
    assert chosen(everywhere, environment, other) == "global-env"
    assert chosen(everywhere, environment, environment="production") == "global"
    assert chosen(other) == "no_rule"
    assert chosen(everywhere, rule("twin")) == "ambiguous_rules"


def test_a_window_keeps_separate_occurrences_apart():
    pays = [said("a", "5 USD", "stripe"), said("b", "5 USD", at=2), said("c", "9 USD", "stripe", at=60)]
    assert ask(pays)[0]["contradicted"]
    key = EquivalenceKey("k", "order", window=parse_window("PT10M"))
    first, second = ask(pays, keys=[key])
    assert first["standing"] == "corroborated" and second["value"] == "9 USD"
    assert not first["contradicted"] and first["equivalence_key_id"] == "k"
    # Steps shorter than the window do not chain without end.
    chain = [said(str(i), "5 USD", "stripe", at=i * 6) for i in range(4)]
    assert len(ask(chain, keys=[key])) == 2
    assert ask(pays, keys=[replace(key, candidate_types=("refunded",))])[0]["equivalence_key_id"] is None


def test_a_key_counts_only_while_it_is_in_force():
    pays = [said("a", "5 USD", "stripe"), said("c", "9 USD", "stripe", at=60)]
    key = EquivalenceKey("k", "order", window=parse_window("PT10M"), valid_from=T0 + timedelta(days=1),
                         valid_to=T0 + timedelta(days=5))
    assert [len(ask(pays, keys=[key], as_of=T0 + timedelta(days=day))) for day in (0.5, 2, 5)] == [1, 2, 1]


@pytest.mark.parametrize("broken", [
    lambda: rule(conflict_strategy="vote"), lambda: rule(precedence=()), lambda: rule(precedence=("a", "a")),
    lambda: rule(valid_from=T0, valid_to=T0), lambda: rule(valid_from=datetime(2027, 1, 1)),
    lambda: EquivalenceKey("k", "order", key_components=("email",)), lambda: parse_window("10 minutes"),
    lambda: EquivalenceKey("k", "order", valid_from=T0, valid_to=T0),
    lambda: EquivalenceKey("k", "order", window=timedelta(0)), lambda: parse_window("P"),
])
def test_a_rule_that_cannot_work_is_refused(broken):
    with pytest.raises(ValueError):
        broken()


@pytest.fixture(params=["memory", "postgres"])
async def stores(request, monkeypatch):
    pool = None
    if request.param == "postgres":
        if not (dsn := os.environ.get("SOURCE_AUTHORITY_TEST_DSN")):
            pytest.skip("SOURCE_AUTHORITY_TEST_DSN is not set")
        import asyncpg
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=2)
    else:
        async def no_pool():
            return None
        monkeypatch.setattr("repositories.repos.get_pool", no_pool)
        monkeypatch.setattr(SourceAuthorityStore, "_rules", {})
        monkeypatch.setattr(SourceAuthorityStore, "_keys", {})
        monkeypatch.setattr(SemanticFactStore, "_memory", {})
    yield SemanticFactStore(pool), SourceAuthorityStore(pool)
    if pool is not None:
        await pool.close()


async def test_stored_facts_are_judged_by_stored_rules(stores):
    facts, rules = stores
    tenant, ref = f"t-{uuid4().hex}", f"shopify:shop:{uuid4().hex}"
    web = fact_from_sdk_event({
        "id": "m1", "type": "order_completed", "timestamp": T0.isoformat(), "receivedAt": T0.isoformat(),
        "anonymousId": "a", "context": {}, "properties": {
            "orderId": ref, "commerceOrderRef": ref, "revenue": "5.00", "currency": "USD"}}, tenant_id=tenant)
    shop = fact_from_provider_event({
        "event_id": "e1", "event_type": "commerce.order.created", "tenant_id": tenant, "provider": "shopify",
        "source_record_id": "raw", "account_id": "a", "occurred_at": T0.isoformat(), "observed_at": T0.isoformat(),
        "data": {"commerce_order_ref": ref, "total": "6", "currency": "USD", "order_id": "1"}, "context": {}})
    # Same object and action, so the two values contradict each other.
    shop = shop.model_copy(update={"object": web.object, "action": web.action,
                                   "value": web.value.model_copy(update={"amount": "6"})})
    await facts.upsert_many([web, shop])

    async def answer(**options):
        result = await assess_object(tenant, object_kind=web.object.kind, object_id=web.object.id,
                                     facts=facts, store=rules, **options)
        assert result["complete"] and result["facts_read"] == 2
        return result["observations"][0]

    assert (await answer())["standing"] == "disputed"
    added = await rules.add_rule(
        domain=web.object.kind, property_path="value", source_precedence=["shopify"], conflict_strategy="precedence",
        valid_from=None, valid_to=None, tenant_id=tenant, environment_id=None, policy_ref=None)
    decided = await answer()
    assert (decided["value"], decided["rule_id"]) == ("6 USD", added.rule_id)
    # The rule does not reach back to before it was made.
    assert (await answer(as_of=added.valid_from - timedelta(seconds=1)))["standing"] == "disputed"
    assert not await rules.close_rule(added.rule_id, tenant_id="somebody-else")
    assert not await rules.close_rule(added.rule_id, tenant_id=None)
    assert await rules.close_rule(added.rule_id, tenant_id=tenant)
    assert not await rules.close_rule(added.rule_id, tenant_id=tenant)
    assert (await answer())["standing"] == "disputed"
    assert added.rule_id not in {item.rule_id for item in await rules.rules("somebody-else")}
    assert (await assess_object("somebody-else", object_kind=web.object.kind, object_id=web.object.id,
                                facts=facts, store=rules))["observations"] == []


async def test_a_persons_objects_show_their_standing_and_a_stored_key_ends(stores):
    facts, rules = stores
    tenant, person = f"t-{uuid4().hex}", f"p-{uuid4().hex}"

    def order(key, ref, amount, at=T0):
        return fact_from_sdk_event({
            "id": key, "type": "order_completed", "timestamp": at.isoformat(), "receivedAt": at.isoformat(),
            "userId": person, "context": {}, "properties": {
                "orderId": ref, "commerceOrderRef": ref, "revenue": amount, "currency": "USD"}}, tenant_id=tenant)

    def by_shop(fact, amount, at=T0):
        provenance = fact.provenance.model_copy(update={"provider": "shopify", "source_type": "provider"})
        return fact.model_copy(update={
            "fact_id": uuid4().hex, "provenance": provenance,
            "value": fact.value.model_copy(update={"amount": amount}),
            "time": fact.time.model_copy(update={"occurred_at": at, "observed_at": at})})

    agreed, open_ = order(uuid4().hex, "o1", "5"), order(uuid4().hex, "o2", "5", T0 + timedelta(hours=1))
    await facts.upsert_many([agreed, by_shop(agreed, "5"), open_, by_shop(open_, "9", T0 + timedelta(hours=1))])

    async def standing(**options):
        return await standing_for_actors(tenant, [person], facts=facts, store=rules, **options)

    found = await standing()
    assert (found["objects"], found["complete"], found["byStanding"]) == (2, True, {"corroborated": 1, "disputed": 1})
    assert [item["object_id"] for item in found["disputed"]] == ["o2"] and found["disputed"][0]["reason"] == "no_rule"
    first = await standing(limit=1)
    assert (first["objects"], first["complete"], first["byStanding"]) == (1, False, {"disputed": 1})
    assert (await standing(as_of=T0 + timedelta(minutes=1)))["byStanding"] == {"corroborated": 1}
    assert (await standing_for_actors("other", [person], facts=facts, store=rules))["objects"] == 0
    assert (await standing_for_actors(tenant, [], facts=facts, store=rules))["objects"] == 0

    added = await rules.add_key(
        domain=open_.object.kind, key_components=["object_id", "action"], candidate_types=[],
        equivalence_window="PT10M", normalization_rules=[], semantic_dedupe_policy="collapse", valid_from=None,
        valid_to=None, tenant_id=tenant, environment_id=None)
    stored, = [key for key in await rules.keys(tenant) if key.key_id == added.key_id]
    assert key_view(stored) == key_view(added) and key_view(added)["equivalence_window"] == "PT600S"
    assert not await rules.close_key(added.key_id, tenant_id="other")
    assert not await rules.close_key(added.key_id, tenant_id=None)
    assert await rules.close_key(added.key_id, tenant_id=tenant)
    assert not await rules.close_key(added.key_id, tenant_id=tenant)
    assert [key.valid_to is not None for key in await rules.keys(tenant) if key.key_id == added.key_id] == [True]


async def test_the_route_returns_no_values_once_a_source_lost_its_grant(monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from connectors.integrations.connectors import catalog_endpoints
    from connectors.integrations.data_rights.models import DataRightsGrantCreate, DataRightsGrantRevoke
    from connectors.integrations.data_rights.service import data_rights_service
    from tenancy.rights_authority import projection_shadow

    monkeypatch.setenv(projection_shadow.PROJECTION_READ.env_var, "enforce")
    request = SimpleNamespace(state=SimpleNamespace(tenant=SimpleNamespace(tenant_id="t-gate", user_id="u", require_permission=lambda *_: None)), headers={})
    grant = await data_rights_service.create_grant(DataRightsGrantCreate(
        tenant_id="t-gate", source_id="crm", connector_id="csv", connector_class="tenant_import",
        data_category="customer", raw_data_owner="tenant", source_relationship="organization_system",
        tenant_lake_allowed=True, tenant_graph_allowed=True, tenant_insights_allowed=True, legal_basis="contract",
    ), granted_by_user_id="u")
    read = lambda: catalog_endpoints.tenant_source_authority(request, "order", "o1")  # noqa: E731
    assert (await read())["data"]["facts_read"] == 0
    await data_rights_service.revoke_grant(
        grant.data_rights_grant_id, DataRightsGrantRevoke(revocation_reason="r", revoked_by_user_id="u"),
        tenant_id="t-gate")
    with pytest.raises(HTTPException) as refused:
        await read()
    assert refused.value.status_code == 403 and refused.value.detail["restricted_sources"] == ["crm"]
