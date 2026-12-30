"""Recheck an explicit tenant/window of SDK observations with a trusted route policy."""

from collections import Counter

from journeys.measurement.repositories.report_snapshot import campaign_snapshot
from journeys.measurement.web3_campaign import (
    LIMIT,
    TX,
    activity_rows,
    chain_id,
    eligible,
    receipt_key,
)
from journeys.measurement.web3_receipts import ReceiptWorker


async def refresh_window(worker: ReceiptWorker, start, end) -> dict:
    if not start or not end or start >= end:
        raise ValueError("an explicit increasing UTC interval is required")
    async with campaign_snapshot() as snapshot:
        rows = await activity_rows(worker.tenant, start, end, snapshot)
    if len(rows) > LIMIT:
        raise ValueError("narrow the interval before processing")
    hashes = {
        r["tx_hash"].lower()
        for r in rows
        if eligible(r, worker.tenant)
        and r.get("activity_type") in TX
        and receipt_key(r)
        and chain_id(r.get("chain_id")) == str(worker.route.source.chain)
    }
    counts = Counter()
    for tx in sorted(hashes):
        proof = await worker.refresh(tx)
        counts[proof["status"]] += 1
        if proof["status"] == "finalized" and "usd" not in proof:
            counts["unpriced"] += 1
    return dict(counts)
