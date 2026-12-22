"""Signed Stripe subscription events become account contract records."""

from __future__ import annotations

import pytest

from value.commerce import subscription_contracts as contracts

TENANT = "tenant-subscriptions"
ACCOUNT = "org-subscriptions-1"


def _subscription(**overrides):
    value = {
        "id": "sub_123",
        "object": "subscription",
        "status": "active",
        "currency": "usd",
        "start_date": 1761984000,  # 2025-11-01
        "current_period_end": 1764576000,  # 2025-12-01
        "cancel_at_period_end": False,
        "metadata": {"aether_account_id": ACCOUNT},
        "items": {"data": [{"price": {
            "id": "price_team_monthly", "product": "prod_team", "currency": "usd",
            "lookup_key": "team_monthly",
            "recurring": {"interval": "month", "interval_count": 1, "usage_type": "licensed"},
        }}]},
    }
    value.update(overrides)
    return value


def _event(subscription, *, event_id="evt_1", created=1761984100,
           event_type="customer.subscription.created"):
    return {"id": event_id, "type": event_type, "created": created,
            "data": {"object": subscription}}


class _Repo:
    def __init__(self):
        self.rows = {}

    async def find_by_id(self, record_id):
        return self.rows.get(record_id)

    async def insert(self, record_id, row):
        self.rows[record_id] = dict(row)
        return self.rows[record_id]

    async def insert_if_absent(self, record_id, row, tenant_id):
        if record_id in self.rows:
            return False
        self.rows[record_id] = dict(row)
        return True

    async def replace_if_matches(self, record_id, row, tenant_id, expected):
        stored = self.rows.get(record_id)
        if stored is None or stored.get("tenant_id") != tenant_id:
            return False
        if any(stored.get(k) != v for k, v in expected.items()):
            return False
        self.rows[record_id] = dict(row)
        return True


@pytest.fixture
def accounts(monkeypatch):
    known = {ACCOUNT: "organization", "person-1": "human"}

    class Entities:
        async def find_many_for_tenant_entity_ids(self, tenant_id, ids):
            rows = [{"tenant_id": tenant_id, "entity_id": i, "entity_type": known[i]}
                    for i in ids if i in known]
            return rows, False

    from repositories import repos

    monkeypatch.setattr(repos, "EntityRepository", Entities)
    return known


def test_contract_terms_are_typed_and_money_free():
    terms = contracts.contract_terms(_subscription())
    assert terms == {
        "subscription_id": "sub_123", "contract_status": "active",
        "billing_model": "flat_subscription", "billing_period": "monthly",
        "package_id": "prod_team", "plan_tier": "team_monthly", "currency": "USD",
        "contract_start_date": "2025-11-01", "contract_end_date": None,
        "renewal_date": "2025-12-01", "account_ref": ACCOUNT,
    }


@pytest.mark.parametrize(("status", "expected"), [
    ("trialing", "active"), ("past_due", "renewal_pending"), ("canceled", "cancelled"),
    ("incomplete_expired", "expired"), ("paused", None),
])
def test_stripe_status_maps_to_the_contract_vocabulary(status, expected):
    assert contracts.contract_terms(_subscription(status=status))["contract_status"] == expected


def test_a_cancelled_subscription_has_an_end_and_no_renewal():
    terms = contracts.contract_terms(_subscription(status="canceled", ended_at=1764000000))
    assert terms["contract_end_date"] == "2025-11-24"
    assert terms["renewal_date"] is None


@pytest.mark.asyncio
async def test_a_tagged_subscription_binds_to_the_exact_account(accounts):
    repo = _Repo()
    row = await contracts.record_stripe_subscription_event(
        TENANT, event_type="customer.subscription.created", provider_event_id="evt_1",
        payload=_event(_subscription()), repository=repo)
    assert row["account_id"] == ACCOUNT
    assert row["contract_profile_id"] == "stripe:sub_123"
    assert row["source_event_id"] == "evt_1"
    assert "amount" not in str(row) and "unit_amount" not in str(row)


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", [{}, {"aether_account_id": "missing"},
                                      {"aether_account_id": "person-1"}])
async def test_untagged_unknown_or_non_account_ids_stay_unbound(accounts, metadata):
    repo = _Repo()
    row = await contracts.record_stripe_subscription_event(
        TENANT, event_type="customer.subscription.created", provider_event_id="evt_1",
        payload=_event(_subscription(metadata=metadata)), repository=repo)
    assert row["account_id"] is None


@pytest.mark.asyncio
async def test_an_older_redelivery_never_regresses_the_contract(accounts):
    repo = _Repo()
    await contracts.record_stripe_subscription_event(
        TENANT, event_type="customer.subscription.deleted", provider_event_id="evt_2",
        payload=_event(_subscription(status="canceled", ended_at=1764000000),
                       event_id="evt_2", created=1764000100,
                       event_type="customer.subscription.deleted"), repository=repo)
    row = await contracts.record_stripe_subscription_event(
        TENANT, event_type="customer.subscription.created", provider_event_id="evt_1",
        payload=_event(_subscription()), repository=repo)
    assert (row["contract_status"], row["source_event_id"]) == ("cancelled", "evt_2")


@pytest.mark.asyncio
async def test_other_events_and_objects_are_ignored(accounts):
    repo = _Repo()
    assert await contracts.record_stripe_subscription_event(
        TENANT, event_type="invoice.paid", provider_event_id="evt_x",
        payload=_event(_subscription()), repository=repo) is None
    assert await contracts.record_stripe_subscription_event(
        TENANT, event_type="customer.subscription.updated", provider_event_id="evt_y",
        payload=_event({"id": "cus_1", "object": "customer"}), repository=repo) is None
    assert repo.rows == {}


def test_a_subscription_event_is_never_a_funding_session():
    from connectors.integrations.providers.payment_rails.stripe_onramp import (
        StripeOnrampAdapter,
    )

    adapter = StripeOnrampAdapter()
    [event] = adapter.parse_webhook(TENANT, _event(_subscription()), "hash")
    assert adapter.normalize_to_funding_session(TENANT, event) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("order", ["create_first", "delete_first"])
async def test_same_second_create_and_delete_converge_on_the_deletion(accounts, order):
    repo = _Repo()
    create = dict(event_type="customer.subscription.created", provider_event_id="evt_a",
                  payload=_event(_subscription(), event_id="evt_a", created=1761984100))
    delete = dict(event_type="customer.subscription.deleted", provider_event_id="evt_b",
                  payload=_event(_subscription(status="canceled", ended_at=1761984100),
                                 event_id="evt_b", created=1761984100,
                                 event_type="customer.subscription.deleted"))
    first, second = (create, delete) if order == "create_first" else (delete, create)
    await contracts.record_stripe_subscription_event(TENANT, repository=repo, **first)
    row = await contracts.record_stripe_subscription_event(TENANT, repository=repo, **second)
    assert (row["contract_status"], row["source_event_id"]) == ("cancelled", "evt_b")
    # A redelivery of the same deletion changes nothing.
    again = await contracts.record_stripe_subscription_event(TENANT, repository=repo, **delete)
    assert again["source_event_id"] == "evt_b"


@pytest.mark.asyncio
async def test_an_older_event_racing_a_newer_cancellation_never_lands_last(accounts):
    """Both webhooks read the same stored row; the older one must lose its write."""
    repo = _Repo()
    create = dict(event_type="customer.subscription.created", provider_event_id="evt_a",
                  payload=_event(_subscription(), event_id="evt_a", created=1761984100))
    update = dict(event_type="customer.subscription.updated", provider_event_id="evt_b",
                  payload=_event(_subscription(), event_id="evt_b", created=1761984200,
                                 event_type="customer.subscription.updated"))
    cancel = dict(event_type="customer.subscription.deleted", provider_event_id="evt_c",
                  payload=_event(_subscription(status="canceled", ended_at=1761984300),
                                 event_id="evt_c", created=1761984300,
                                 event_type="customer.subscription.deleted"))
    await contracts.record_stripe_subscription_event(TENANT, repository=repo, **create)

    original_find = repo.find_by_id
    raced = {"done": False}

    async def find_then_race(record_id):
        snapshot = await original_find(record_id)
        if not raced["done"]:
            # The cancellation commits after the update read the row.
            raced["done"] = True
            await contracts.record_stripe_subscription_event(TENANT, repository=repo, **cancel)
        return snapshot

    repo.find_by_id = find_then_race
    row = await contracts.record_stripe_subscription_event(TENANT, repository=repo, **update)
    stored = next(iter(repo.rows.values()))
    assert (stored["contract_status"], stored["source_event_id"]) == ("cancelled", "evt_c")
    assert row["source_event_id"] == "evt_c"
