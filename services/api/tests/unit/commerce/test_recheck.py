"""A payment that was not final when it was reported is checked again until the chain decides."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from config.settings import settings
from shared.events.events import EventProducer, Topic
from value.x402 import recheck, settlement_observer, verification
from value.x402.commerce_store import CommerceStore
from value.x402.models import CapturedX402Transaction
from value.x402.verification import VerificationEngine
from workers.runtime.roles import ROLE_TO_SPEC_NAMES
from workers.runtime.specs import build_worker_specs

T0 = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
WAITING = (False, "not_finalized: 3 < 32 confirmations")
DOWN = (False, "verification_unavailable: EVM RPC timeout")


class _Chain:
    def __init__(self):
        self.says, self.asked, self.events = WAITING, [], []

    async def check(self, authorization, tx_hash):
        self.asked.append((authorization.tenant_id, tx_hash))
        if isinstance(self.says, Exception):
            raise self.says
        return self.says

    async def publish(self, _producer, event):
        self.events.append(event)


@pytest.fixture
def chain(monkeypatch):
    found, store = _Chain(), CommerceStore()
    engine = VerificationEngine()
    monkeypatch.setattr(engine, "_store", store)
    monkeypatch.setattr(engine, "_verify_locally", found.check)
    monkeypatch.setattr(EventProducer, "publish", lambda self, event: found.publish(self, event))
    monkeypatch.setattr(settlement_observer, "get_verification_engine", lambda: engine)
    for module in (settlement_observer, recheck):
        monkeypatch.setattr(module, "get_commerce_store", lambda: store)
    found.store = store
    return found


def payment(n: int = 1, network: str = "polygon") -> CapturedX402Transaction:
    terms = {"amount": 1.25, "token": "USDC", "chain": network}
    return CapturedX402Transaction(
        payer_agent_id="agent-1", payee_service_id="svc-1", terms={**terms, "recipient": "0x" + "22" * 20},
        proof={**terms, "tx_hash": "0x" + f"{n:064x}", "payer": "0x" + "11" * 20})


async def report(tenant: str = "a", n: int = 1, at: datetime = T0) -> dict:
    return await settlement_observer.observe_settlement(tenant, payment(n), now=at)


def settled(chain) -> list:
    return [e for e in chain.events if e.topic in (Topic.COMMERCE_SETTLEMENT_COMPLETED, Topic.COMMERCE_SETTLEMENT_FAILED)]


@pytest.mark.asyncio
async def test_a_pending_payment_settles_without_a_second_report(chain):
    first = await report()
    assert first["state"] == "pending" and first["chain"] == "eip155:137" and settled(chain) == []
    chain.says = (True, None)
    assert await recheck.recheck_once(T0 + timedelta(seconds=30)) == 0  # too soon to ask again
    assert await recheck.recheck_once(T0 + timedelta(minutes=1)) == 1
    [event] = settled(chain)
    assert event.tenant_id == "a" and event.topic == Topic.COMMERCE_SETTLEMENT_COMPLETED
    assert event.payload["observation_id"] == first["observation_id"]
    assert (event.payload["agent_id"], event.payload["payee_service_id"]) == ("agent-1", "svc-1")
    [kept] = await chain.store.list_receipts("a")
    assert kept.verified and kept.agent_id is None and kept.reported_at is None
    assert await recheck.recheck_once(T0 + timedelta(hours=1)) == 0 and len(settled(chain)) == 1


@pytest.mark.asyncio
async def test_a_payment_the_chain_refuses_ends_as_failed(chain):
    await report()
    chain.says = (False, "reverted: transaction reverted on-chain")
    assert await recheck.recheck_once(T0 + timedelta(minutes=1)) == 1
    assert [e.topic for e in settled(chain)] == [Topic.COMMERCE_SETTLEMENT_FAILED]
    assert await recheck.recheck_once(T0 + timedelta(hours=1)) == 0


@pytest.mark.asyncio
async def test_the_wait_grows_and_the_checks_stop(chain):
    await report()
    chain.says, asked = DOWN, []
    for minute in range(1, 5 * 24 * 60):
        before = len(chain.asked)
        await recheck.recheck_once(T0 + timedelta(minutes=minute))
        if len(chain.asked) > before:
            asked.append(minute)
    assert asked[:5] == [1, 2, 4, 8, 16] and asked[-1] <= recheck.GIVE_UP.total_seconds() / 60 and len(asked) < 15
    [kept] = await chain.store.list_receipts("a")
    assert not kept.verified and settled(chain) == []
    await report(at=T0 + timedelta(days=6))  # a new report starts the checks again
    chain.says = (True, None)
    assert await recheck.recheck_once(T0 + timedelta(days=6, minutes=1)) == 1


@pytest.mark.asyncio
async def test_one_broken_payment_and_one_busy_tenant_hold_nobody_up(chain, monkeypatch):
    monkeypatch.setattr(recheck, "MOST", 2)
    for n in range(1, 5):
        await report("a", n)
    await report("b", 9)
    chain.asked.clear()
    chain.says = RuntimeError("no")
    assert await recheck.recheck_once(T0 + timedelta(minutes=1)) == 0
    assert [tenant for tenant, _ in chain.asked] == ["a", "a", "b"]


@pytest.mark.asyncio
async def test_an_erased_payment_is_not_looked_up_or_written_back(chain, monkeypatch):
    await report()
    await report(n=2)
    chain.asked.clear()

    async def erase_then_check(authorization, tx_hash):
        chain.asked.append(tx_hash)
        await chain.store.erase_subject_refs("a", {"agent-1"})
        return WAITING

    engine = settlement_observer.get_verification_engine()
    monkeypatch.setattr(engine, "_verify_locally", erase_then_check)
    await recheck.recheck_once(T0 + timedelta(minutes=1))
    assert len(chain.asked) == 1  # the second one was erased while the first was being checked


@pytest.mark.asyncio
async def test_a_receipt_from_before_this_existed_is_left_alone(chain):
    await report()
    [kept] = await chain.store.list_receipts("a")
    await chain.store.put_receipt(kept.model_copy(update={"reported_at": None, "checked_at": None}))
    chain.asked.clear()
    assert await recheck.recheck_once(T0 + timedelta(minutes=5)) == 0 and chain.asked == []


def test_the_worker_runs_only_where_payments_can_be_reported():
    assert "x402_recheck" in ROLE_TO_SPEC_NAMES["maintenance"]
    [spec] = [s for s in build_worker_specs(registry=None, settings=settings) if s.name == "x402_recheck"]
    assert spec.enabled() is bool(settings.intelligence_graph.enable_x402_layer)
    assert verification.RETRYABLE_VERDICTS == {"not_finalized", "verification_unavailable"}
