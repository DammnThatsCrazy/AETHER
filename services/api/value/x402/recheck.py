"""Looks again at x402 payments the chain had not settled when they were reported.

A payment is often reported seconds after it is sent, and Ethereum and Polygon
take minutes to make it final. Without this, the tenant's server would have to
report it again. Each look is the same read-only check the first report got.

The wait doubles: a payment is due again once as much time has passed since the
last look as lay between the report and that look. After ``GIVE_UP`` it stays
pending until it is reported again, and its agent reference is dropped.

A look replaces only the receipt it started from, in one step, so an erasure
that lands during a look is never undone.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional

from shared.logger.logger import get_logger, metrics

from .commerce_models import PaymentReceipt
from .commerce_store import get_commerce_store
from .models import CapturedX402Transaction, PaymentProof, PaymentTerms
from .settlement_observer import PENDING, observe_settlement
from .verification import ReceiptChanged

logger = get_logger("aether.service.x402.recheck")

INTERVAL_S = 60.0
GIVE_UP = timedelta(days=3)
KEPT = ("waiting", "agent_id", "payee_service_id", "reported_at", "checked_at")
MOST = 50  # payments of one tenant in one pass, so that one tenant's backlog does not hold up the rest


def _times(r: PaymentReceipt) -> tuple[datetime, datetime]:
    return datetime.fromisoformat(r.reported_at or ""), datetime.fromisoformat(r.checked_at or "")


def due(receipt: PaymentReceipt, now: datetime) -> bool:
    reported, checked = _times(receipt)
    return now - checked >= max(timedelta(seconds=INTERVAL_S), checked - reported)


def _as_reported(r: PaymentReceipt) -> CapturedX402Transaction:
    return CapturedX402Transaction(
        payer_agent_id=r.agent_id or "", payee_service_id=r.payee_service_id or "",
        terms=PaymentTerms(amount=r.amount_usd, token=r.asset_symbol, chain=r.chain, recipient=r.recipient),
        proof=PaymentProof(tx_hash=r.tx_hash, payer=r.payer, chain=r.chain, amount=r.amount_usd, token=r.asset_symbol))


async def recheck_once(now: Optional[datetime] = None) -> int:
    """Look again at every payment that is due. Returns how many the chain has now decided."""
    now, store, decided = now or datetime.now(timezone.utc), get_commerce_store(), 0
    for tenant_id in await store.receipts.tenants():
        waiting = await store.receipts.list_every(tenant_id, waiting=True)
        for old in (r for r in waiting if now - _times(r)[0] > GIVE_UP):
            await store.replace_receipt(old, old.model_copy(update=dict.fromkeys(KEPT)))
        live = [r for r in waiting if now - _times(r)[0] <= GIVE_UP and due(r, now)]
        for receipt in sorted(live, key=lambda r: (r.checked_at or "", r.receipt_id))[:MOST]:
            try:
                if await store.get_receipt(tenant_id, receipt.receipt_id) != receipt:
                    continue  # erased, or reported again, since the list was read
                result = await observe_settlement(tenant_id, _as_reported(receipt), replacing=receipt, now=now)
            except ReceiptChanged:
                continue
            except Exception as exc:  # noqa: BLE001 - one payment never stops the next
                logger.warning("x402 recheck failed: %s", type(exc).__name__)
                continue
            decided += result["state"] != PENDING
    return decided


async def run_x402_recheck_loop(interval_seconds: float = INTERVAL_S) -> None:
    while True:
        try:
            if decided := await recheck_once():
                logger.info("x402 recheck: %s payment(s) decided", decided)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a loop must never die on one pass
            logger.warning("x402 recheck pass failed: %s", type(exc).__name__)
            metrics.increment("x402_recheck_errors_total")
        await asyncio.sleep(interval_seconds)


__all__ = ["GIVE_UP", "INTERVAL_S", "due", "recheck_once", "run_x402_recheck_loop"]
