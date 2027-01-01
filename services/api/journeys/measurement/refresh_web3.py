"""Recheck an explicit tenant/window of SDK observations with a trusted policy."""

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
from journeys.measurement.web3_actions import tx_key
from journeys.measurement.web3_receipts import ReceiptWorker
from shared.common.common import parse_event_time


async def refresh_window(worker: ReceiptWorker, start, end, *, scheduled: bool = False) -> dict:
    if not start or not end or start >= end:
        raise ValueError("an explicit increasing UTC interval is required")
    async with campaign_snapshot() as snapshot:
        rows = await activity_rows(worker.tenant, start, end, snapshot)
    if len(rows) > LIMIT:
        raise ValueError("narrow the interval before processing")
    reported = {
        (chain, tx_key(r["tx_hash"], chain)): parse_event_time(r["occurred_at"])
        for r in rows
        if eligible(r, worker.tenant)
        and r.get("activity_type") in TX
        and receipt_key(r)
        and (chain := chain_id(r.get("chain_id")))
    }
    found = {key: at for key, at in reported.items() if key[0] in worker.policy.chains}
    counts, read = Counter(), {}
    if scheduled:
        # The stored policy is all a tenant approves, so a network it left no longer counts.
        counts["unsupported"] = await worker.retire(reported.keys() - found.keys())
        settled, read = await worker.settled(found)
        counts["settled"] = len(settled)
        found = found.keys() - settled
    # The longest unread comes first, so a pass that runs out of time never starves the rest.
    for chain, tx in sorted(found, key=lambda key: (read.get(key, ""), key)):
        proof = await worker.refresh(tx, chain)
        counts[proof["status"]] += 1
        if proof["status"] == "finalized" and "usd" not in proof:
            counts["unpriced"] += 1
    return dict(+counts)
