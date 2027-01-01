"""A subscription change either happened in Stripe or raises."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from governance.admin import webhook_routes
from shared.auth.auth import PlanTier
from shared.billing import stripe_client, stripe_repository
from shared.common.common import ServiceUnavailableError


class FakeStripe:
    def __init__(self, **subscription):
        self.calls: list[tuple] = []
        self.subscription = {"id": "sub_1", "status": "active", "metadata": {"tenant_id": "t"}, **subscription}
        self.Subscription = SimpleNamespace(
            retrieve=lambda sid: self.subscription,
            modify=lambda sid, **changes: self.calls.append(("modify", sid, changes)) or self.subscription,
            cancel=lambda sid: self.calls.append(("cancel", sid)) or self.subscription,
        )


@pytest.fixture
def fake(monkeypatch):
    def install(**subscription) -> FakeStripe:
        client = FakeStripe(**subscription)
        monkeypatch.setattr(stripe_client, "stripe", client)
        monkeypatch.setattr(stripe_client, "_ensure_real_stripe", lambda: None)
        monkeypatch.setattr(stripe_client, "get_stripe_price_id", lambda tier, interval: f"{tier.value}-{interval}")
        return client
    return install


async def test_cancelling_ends_it_once(fake):
    client = fake()
    assert await stripe_client.cancel_subscription("sub_1") is True
    client.subscription["status"] = "canceled"
    assert await stripe_client.cancel_subscription("sub_1") is False
    assert client.calls == [("cancel", "sub_1")]


@pytest.mark.parametrize("interval, price", [("month", "beta-monthly"), ("year", "beta-annual")])
async def test_a_plan_change_replaces_the_price_and_keeps_the_interval(fake, interval, price):
    client = fake(items={"data": [{"id": "si_1", "price": {"recurring": {"interval": interval}}}]})
    await stripe_client.change_subscription_plan("sub_1", PlanTier.BETA)
    assert client.calls == [("modify", "sub_1", {
        "items": [{"id": "si_1", "price": price}], "metadata": {"tenant_id": "t", "plan_tier": "beta"}})]


async def test_a_refusal_is_raised_not_swallowed(fake):
    client = fake()

    def refuse(*_args, **_changes):
        raise RuntimeError("card_declined")

    client.Subscription.modify = refuse
    with pytest.raises(ServiceUnavailableError, match="Nothing was changed"):
        await stripe_client.set_cancel_at_period_end("sub_1", True)


async def test_a_plan_change_still_applies_while_a_cancellation_is_pending(monkeypatch):
    stripe_repository._reset_in_memory_for_tests()
    await stripe_repository.upsert_billing_account(tenant_id="t", plan_tier="alpha")
    monkeypatch.setattr(webhook_routes, "get_plan_for_price_id", lambda _price: PlanTier.BETA)
    await webhook_routes._apply_subscription_state({
        "id": "sub_1", "customer": "cus_1", "status": "active", "cancel_at_period_end": True,
        "metadata": {"tenant_id": "t"}, "items": {"data": [{"price": {"id": "p"}}]},
    }, event_name="customer.subscription.updated")
    account = await stripe_repository.get_billing_account("t")
    assert account["plan_tier"] == "beta" and account["subscription_status"] == "canceling"
