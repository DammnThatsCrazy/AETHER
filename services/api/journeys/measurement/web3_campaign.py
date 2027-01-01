"""Campaign wallet measurement over a bounded, tenant-scoped evidence window."""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal, localcontext
from itertools import chain as iter_chain, groupby, islice
from operator import itemgetter

from graph.web3.registries import Web3ObservationRepository
from graph.web3.seed import CHAIN_SEED
from journeys.measurement.engine.attribution_engine import _touchpoint_exclusion_reason
from journeys.measurement.repositories import activity_repo, touchpoint_repo
from journeys.measurement.web3_actions import SOLANA, is_solana, tx_key, wallet_key
from journeys.measurement.web3_receipts import evidence_id
from shared.common.all_rows import ALL_ROWS
from shared.common.common import parse_event_time, utc_now
from shared.measurement.context import in_window

EVM_NETWORKS = {
    str(name).lower(): str(r["evm_chain_id"])
    for r in CHAIN_SEED
    if r.get("evm_chain_id")
    for name in (r["chain_id"], r["canonical_name"], *r.get("aliases", []))
}
LIMIT = 10_000
RESTRICTED = {"deleted", "tombstoned", "consent_restricted", "denied"}
CONNECT = {"wallet_connection", "wallet_connected"}
DISCONNECT = {"wallet_disconnection", "wallet_disconnected"}
WALLET_ACTIONS = {
    **dict.fromkeys(CONNECT, "connected"),
    **dict.fromkeys(DISCONNECT, "disconnected"),
    "wallet_chain_switch": "switched",
}
TX = {"transaction", "transaction_submitted", "transaction_initiated"}


def eligible(row, tenant):
    return (
        row.get("tenant_id") == tenant
        and row.get("privacy_class") not in RESTRICTED
        and row.get("activity_status") not in RESTRICTED
        and row.get("attribution_eligible") is not False
    )


def chain_id(value):
    if is_solana(value):
        return SOLANA
    text = str(value or "").lower().removeprefix("eip155:")
    if text in EVM_NETWORKS:
        return EVM_NETWORKS[text]
    if len(text) > 66:
        return None
    if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", text):
        return str(int(text, 16 if text.startswith("0x") else 10))
    return None


def _connection_key(row, address):
    actor = (
        ("profile", row["profile_id"])
        if row.get("profile_id")
        else ("anonymous", row.get("anonymous_id"))
    )
    return (
        address,
        actor,
        row.get("session_id"),
        row.get("dapp_id") or row.get("app_id"),
    )


def _connection_history(tenant, rows):
    """Index observed state changes for hash-only submissions, independent of arrival order."""
    changes = defaultdict(list)
    for row in rows:
        kind = row.get("activity_type")
        if kind not in WALLET_ACTIONS or not eligible(row, tenant) or not row.get("session_id"):
            continue
        address = wallet_key(row.get("wallet_address"))
        at = parse_event_time(row.get("occurred_at"))
        if at and address:
            changes[_connection_key(row, address)].append((at, kind, chain_id(row.get("chain_id"))))

    # The SDK reports the new chain only. Track one active network per wallet
    # and actor in this app session, without counting switches as new connects.
    history = {}
    for key, events in changes.items():
        states = []
        active = None
        events.sort(key=itemgetter(0))
        for at, simultaneous in groupby(events, key=itemgetter(0)):
            batch = list(simultaneous)
            kinds = {kind for _, kind, _ in batch}
            networks = {network for _, _, network in batch}
            if kinds & DISCONNECT or len(networks) != 1:
                # Disconnects win ties. Conflicting networks cannot prove a sender.
                active = None
            elif kinds & CONNECT or active is not None:
                active = networks.pop()
            states.append((at, active))
        history[key] = states
    return history


def _connected_at(changes, row, sender):
    events = changes.get(_connection_key(row, sender))
    at = parse_event_time(row.get("occurred_at"))
    network = chain_id(row.get("chain_id"))
    if not events or not at or not network:
        return False
    index = bisect_right(events, at, key=itemgetter(0))
    return index > 0 and events[index - 1][1] == network


def receipt_key(row):
    chain = chain_id(row.get("chain_id"))
    tx = tx_key(row.get("tx_hash"), chain)
    if chain and tx:
        return evidence_id(row["tenant_id"], chain, tx)
    return None


async def activity_rows(tenant, start, end, snapshot):
    if snapshot is None:
        return [
            r
            for r in activity_repo._local_store.values()
            if r.get("tenant_id") == tenant
            and r.get("activity_family") == "web3"
            and in_window(r.get("occurred_at"), start, end)
        ][: LIMIT + 1]
    async with snapshot.acquire() as conn:
        return [
            dict(r)
            for r in await conn.fetch(
                """
            SELECT tenant_id, session_id, profile_id, anonymous_id, wallet_address,
                   activity_type, activity_status, privacy_class, attribution_eligible,
                   occurred_at, chain_id, tx_hash, app_id, dapp_id, source_event_id
              FROM canonical_activity
             WHERE tenant_id=$1 AND activity_family='web3'
               AND ($2::timestamptz IS NULL OR occurred_at >= $2)
               AND ($3::timestamptz IS NULL OR occurred_at < $3)
             LIMIT $4
        """,
                tenant,
                start,
                end,
                LIMIT + 1,
            )
        ]


async def _prior_wallet_events(tenant, rows, start, snapshot):
    """Read earlier state only for sessions with a hash-only submission in this window."""
    if start is None:
        return []
    sessions = {
        row["session_id"]
        for row in rows
        if eligible(row, tenant)
        and row.get("session_id")
        and row.get("activity_type") in TX
        and not row.get("wallet_address")
        and receipt_key(row)
    }
    if not sessions:
        return []
    if snapshot is None:
        events = (
            r
            for r in activity_repo._local_store.values()
            if r.get("tenant_id") == tenant
            and r.get("activity_family") == "web3"
            and r.get("session_id") in sessions
            and r.get("activity_type") in WALLET_ACTIONS
            and in_window(r.get("occurred_at"), None, start)
        )
        return list(islice(events, LIMIT + 1))
    async with snapshot.acquire() as conn:
        return await conn.fetch(
            """
            SELECT tenant_id, session_id, profile_id, anonymous_id, wallet_address,
                   activity_type, activity_status, privacy_class, attribution_eligible,
                   occurred_at, chain_id, app_id, dapp_id
              FROM canonical_activity
             WHERE tenant_id=$1 AND activity_family='web3' AND occurred_at < $2
               AND session_id=ANY($3::text[]) AND activity_type=ANY($4::text[])
             LIMIT $5
            """,
            tenant,
            start,
            list(sessions),
            list(WALLET_ACTIONS),
            LIMIT + 1,
        )


async def _sources(tenant, rows, snapshot):
    sessions = {r["session_id"] for r in rows if r.get("session_id")}
    ids = {key for r in rows if (key := receipt_key(r))}
    if snapshot is None:
        touches = [
            t
            for t in touchpoint_repo._local_store.values()
            if t.get("tenant_id") == tenant
            and t.get("session_id") in sessions
            and t.get("campaign_id")
            and (t.get("is_click_through") or t.get("touchpoint_type") in {"click", "ad_click"})
        ]
        records = await Web3ObservationRepository().for_tenant(tenant).find_by_ids(ids)
    else:
        async with snapshot.acquire() as conn:
            touches = [
                dict(t)
                for t in await conn.fetch(
                    """
                SELECT * FROM silver_campaign_touchpoint_facts
                 WHERE tenant_id=$1 AND session_id=ANY($2::text[]) AND campaign_id IS NOT NULL
                   AND (is_click_through OR touchpoint_type IN ('click','ad_click'))
                 LIMIT $3
            """,
                    tenant,
                    list(sessions),
                    LIMIT + 1,
                )
            ]
            records = []
            if ids and await conn.fetchval("SELECT to_regclass('web3_observations') IS NOT NULL"):
                for result in await conn.fetch(
                    """
                    SELECT data FROM web3_observations
                     WHERE tenant_id=$1 AND id=ANY($2::text[])
                """,
                    tenant,
                    list(ids),
                ):
                    data = result["data"]
                    records.append(json.loads(data) if isinstance(data, str) else data)
    proofs = {
        r["observation_id"]: r["observation"]
        for r in records
        if r.get("tenant_id") == tenant
        and r.get("observation_type") == "campaign_erc20_receipt"
        and r.get("observation_id") in ids
    }
    return touches, proofs


def _owner(event, touches, hours):
    """Last eligible click across campaigns in this actor's session. Ties stay unresolved."""
    when = parse_event_time(event.get("occurred_at"))
    if when is None:
        return None
    cutoff = when - timedelta(hours=hours)
    candidates = defaultdict(set)
    for touch in touches:
        identity = (
            "profile_id" if touch.get("profile_id") and event.get("profile_id") else "anonymous_id"
        )
        if not event.get(identity) or event[identity] != touch.get(identity):
            continue
        if (
            _touchpoint_exclusion_reason(
                touch,
                conversion_ts=when,
                click_cutoff=cutoff,
                view_cutoff=cutoff,
                identity_confidence_min=0,
                fraud_policy="exclude",
                direct_traffic_policy="include",
                engaged_view_threshold_ms=0,
            )
            is None
        ):
            candidates[parse_event_time(touch["occurred_at"])].add(str(touch["campaign_id"]))
    if candidates:
        latest = candidates[max(candidates)]
        if len(latest) == 1:
            return next(iter(latest))
    return None


def action_kind(proof):
    """Evidence stored before actions had kinds was a bridge or a direct transfer."""
    return proof.get("kind") or ("bridge" if proof.get("message") else "transfer")


def money(value):
    return format(value, ".2f") if value is not None else None


def metrics(connections, actions, spend=None):
    connected = {c[0] for c in connections}
    active = {a["sender"] for a in actions}
    converted = {a["sender"] for a in actions if a["goal"]}
    priced = [Decimal(a["usd"]) for a in actions if a.get("usd") is not None]
    unpriced = Counter()
    for a in actions:
        if a.get("usd") is None:
            unpriced[a["asset"]] += Decimal(a["amount"])
    return {
        "sessions": len({c[1] for c in connections}),
        "connected_wallets": len(connected),
        "active_wallets": len(active),
        "converting_wallets": len(converted),
        "activation_rate": len(connected & active) / len(connected) if connected else None,
        "conversion_rate": len(converted) / len(active) if active else None,
        "cost_per_active_usd": money(Decimal(str(spend)) / len(active))
        if active and spend is not None
        else None,
        "cost_per_converting_usd": money(Decimal(str(spend)) / len(converted))
        if converted and spend is not None
        else None,
        "actions": len(actions),
        "cross_chain_actions": sum(bool(a.get("message")) for a in actions),
        "volume_usd": money(sum(priced)) if priced else None,
        "price_coverage": len(priced) / len(actions) if actions else None,
        "unpriced_count": len(actions) - len(priced),
        "unpriced_native": {k: str(v) for k, v in sorted(unpriced.items())},
    }


def summarize(
    tenant,
    campaign,
    rows,
    touches,
    proofs,
    spend,
    hours=720,
    *,
    start=None,
    end=None,
    prior_wallet_events=(),
):
    connected, clean, excluded, ambiguous = attribute(
        tenant, campaign, rows, touches, proofs, hours, start=start, end=end, prior_wallet_events=prior_wallet_events
    )
    with localcontext() as ctx:
        ctx.prec = 120
        result = metrics(connected, clean, spend)
        by_app = defaultdict(list)
        connections = defaultdict(list)
        routes = defaultdict(list)
        kinds = defaultdict(list)
        for connection in connected:
            connections[connection[2:]].append(connection)
        for action in clean:
            by_app[action["chain"], action["app"]].append(action)
            if action.get("message"):
                routes[action["chain"], action["destination_chain"]].append(action)
            kinds[action_kind(action)].append(action)
        result["breakdown"] = [
            {"chain": chain, "app": app, **metrics(connections[chain, app], by_app[chain, app])}
            for chain, app in sorted(connections.keys() | by_app.keys())
        ]
        result["routes"] = [
            {"source": src, "destination": dst, "provider": "debridge", **metrics([], transfers)}
            for (src, dst), transfers in sorted(routes.items())
        ]
        result["kinds"] = [{"kind": kind, **metrics([], group)} for kind, group in sorted(kinds.items())]
    return {
        **result,
        "state": "partial"
        if excluded or ambiguous or result["unpriced_count"]
        else "available"
        if connected or clean
        else "empty",
        "excluded": dict(excluded),
        "unattributed_wallets": len(ambiguous),
        "basis": "session_last_click",
        "lookback_hours": hours,
    }

def attribute(tenant, campaign, rows, touches, proofs, hours=720, *, start=None, end=None, prior_wallet_events=()):
    """The campaign's connections and verified actions, each kept once, and why the rest do not count."""
    by_session = defaultdict(list)
    for t in touches:
        if (
            eligible(t, tenant)
            and t.get("campaign_id")
            and t.get("session_id")
            and (t.get("is_click_through") or t.get("touchpoint_type") in {"click", "ad_click"})
        ):
            by_session[t["session_id"]].append(t)
    # Opening state is evidence only. All metrics still iterate in-window rows.
    connections_by_actor = _connection_history(tenant, iter_chain(prior_wallet_events, rows))
    connected = set()
    transactions = defaultdict(list)
    excluded = Counter()
    ambiguous = set()
    for row in rows:
        if not eligible(row, tenant) or not row.get("session_id"):
            continue
        session = row["session_id"]
        clicks = by_session[session]
        if not clicks:
            continue
        owner = _owner(row, clicks, hours)
        address = wallet_key(row.get("wallet_address"))
        app = str(row.get("dapp_id") or row.get("app_id") or "unknown")
        chain = chain_id(row.get("chain_id"))
        if not chain:
            continue
        if not owner and any(campaign in (None, str(t["campaign_id"])) for t in clicks):
            if address:
                ambiguous.add(address)
        if (
            row["activity_type"] in CONNECT
            and owner
            and campaign in (None, owner)
            and address
            and address.startswith("0x") == (chain != SOLANA)
        ):
            connected.add((address, session, chain, app))
        elif row["activity_type"] in TX and owner:
            key = receipt_key(row)
            if key:
                transactions[key].append((owner, address, app, row))
            elif campaign in (None, owner):
                excluded["missing_hash"] += 1

    actions = []
    for key, observations in transactions.items():
        owners = {item[0] for item in observations}
        if campaign is not None and campaign not in owners:
            continue
        if len(owners) > 1 or len({item[2] for item in observations}) > 1:
            excluded["ambiguous_campaign"] += 1
            continue
        proof = proofs.get(key)
        if not proof or evidence_id(tenant, proof["chain"], proof["tx"]) != key:
            excluded["awaiting_receipt"] += 1
            continue
        if proof["status"] != "finalized":
            excluded[proof["status"]] += 1
            continue
        # Replaying an older chain transaction after a campaign click cannot earn credit.
        when = parse_event_time(proof.get("time"))
        if when and not in_window(when, start, end):
            excluded["outside_reporting_window"] += 1
            continue
        if when is None or not any(
            _owner({**row, "occurred_at": when}, by_session[row["session_id"]], hours) in owners
            for _, _, _, row in observations
        ):
            excluded["outside_attribution_window"] += 1
            continue
        sender = proof["sender"]
        claimed = {item[1] for item in observations if item[1]}
        app = observations[0][2]
        # A later click can change the action's campaign without disconnecting
        # the wallet. Only the connection metrics use the campaign-filtered set.
        if (claimed and claimed != {sender}) or (
            not claimed
            and not any(
                _connected_at(connections_by_actor, row, sender) for _, _, _, row in observations
            )
        ):
            excluded["wallet_mismatch"] += 1
            continue
        actions.append({
            **proof, "app": app,
            "actors": {(row.get("profile_id"), None if row.get("profile_id") else row.get("anonymous_id"))
                       for _, _, _, row in observations}})

    # Each provider message and destination transfer can authorize only one principal.
    counts = Counter(a["message"] for a in actions if a.get("message"))
    deliveries = Counter(
        (a["destination_chain"], a["destination_tx"], a["destination_index"])
        for a in actions
        if a.get("message")
    )
    clean = []
    for a in actions:
        if a.get("message") and (
            counts[a["message"]] > 1
            or deliveries[a["destination_chain"], a["destination_tx"], a["destination_index"]] > 1
        ):
            excluded["duplicate_bridge"] += 1
        else:
            clean.append(a)
    return connected, clean, excluded, ambiguous


async def campaign_wallets(tenant, campaign, start, end, snapshot, spend, model, run_id):
    if model != "last_touch" or run_id:
        return {"state": "unsupported_scope"}
    evidence = await campaign_evidence(tenant, start, end, snapshot)
    if isinstance(evidence, str):
        return {"state": evidence}
    rows, touches, proofs, prior, hours = evidence
    return summarize(tenant, campaign, rows, touches, proofs, spend, hours,
                     start=start, end=end, prior_wallet_events=prior)


async def campaign_evidence(tenant, start, end, snapshot):
    """Everything the report reads for this window, or the state that explains why it cannot."""
    rows = await activity_rows(tenant, start, end, snapshot)
    if not rows:
        return "empty"
    if len(rows) > LIMIT:
        return "window_too_large"
    touches, proofs = await _sources(tenant, rows, snapshot)
    # Cap the join as well as the inputs for a pathological, reused session ID.
    sessions = Counter(r.get("session_id") for r in rows)
    if len(touches) > LIMIT or sum(sessions[t.get("session_id")] for t in touches) > 100_000:
        return "window_too_large"
    prior = await _prior_wallet_events(tenant, rows, start, snapshot)
    if len(prior) > LIMIT:
        return "window_too_large"
    return rows, touches, proofs, prior, await lookback(tenant, snapshot)


async def lookback(tenant, snapshot):
    if snapshot is not None:
        async with snapshot.acquire() as conn:
            value = await conn.fetchval(
                """
                SELECT click_lookback_window FROM attribution_model_configs
                WHERE tenant_id=$1 AND model_type='last_touch' AND status='active'
                  AND effective_from <= NOW()
                ORDER BY effective_from DESC, created_at DESC, model_config_id DESC LIMIT 1
            """,
                tenant,
            )
            return int(value) if value is not None else 720
    from journeys.measurement.repositories.attribution_run_repo import AttributionRunRepository

    configs = await AttributionRunRepository().list_model_configs(tenant)
    active = [
        c
        for c in configs
        if c.get("status") == "active"
        and c.get("model_type") == "last_touch"
        and parse_event_time(c.get("effective_from"))
        and parse_event_time(c["effective_from"]) <= utc_now()
    ]
    return (
        int(max(active, key=lambda c: c["effective_from"]).get("click_lookback_window", 720))
        if active
        else 720
    )


async def wallet_history(tenant, profile, items, include_campaigns):
    """Enrich only this tenant's linked addresses with the profile's own observations."""
    from journeys.measurement.repositories.report_snapshot import campaign_snapshot

    if not items:
        return
    from identity.identity.profile_identity import resolved_sdk_user_ids

    resolved = await resolved_sdk_user_ids(tenant, profile)
    if not resolved.available:
        raise RuntimeError("SDK profile resolution unavailable")
    profiles = {profile, *resolved.user_ids}
    async with campaign_snapshot() as snapshot:
        if snapshot is None:
            rows = [
                r
                for r in activity_repo._local_store.values()
                if eligible(r, tenant)
                and r.get("activity_family") == "web3"
                and r.get("profile_id") in profiles
            ]
            rows.sort(key=lambda r: str(r.get("occurred_at")), reverse=True)
            rows = rows[:500]
        else:
            async with snapshot.acquire() as conn:
                rows = [
                    dict(r)
                    for r in await conn.fetch(
                        """
                    SELECT * FROM canonical_activity WHERE tenant_id=$1 AND profile_id=ANY($2::text[])
                    AND activity_family='web3' AND activity_status NOT IN ('deleted','tombstoned','consent_restricted')
                    ORDER BY occurred_at DESC, activity_id DESC LIMIT 500
                """,
                        tenant,
                        list(profiles),
                    )
                ]
        if not rows:
            return
        touches, proofs = await _sources(tenant, rows, snapshot)
        hours = await lookback(tenant, snapshot)
    clicks = defaultdict(list)
    if include_campaigns and len(touches) <= LIMIT:
        for t in touches:
            if (
                eligible(t, tenant)
                and t.get("campaign_id")
                and (t.get("is_click_through") or t.get("touchpoint_type") in {"click", "ad_click"})
            ):
                clicks[t.get("session_id")].append(t)

    connections_by_actor = _connection_history(tenant, rows)
    for item in items:
        address = wallet_key(item.get("address"))
        if not address or item["metadata"].get("tenant_id") != tenant:
            continue
        history, events, seen = [], [], set()
        for row in rows:
            if not eligible(row, tenant):
                continue
            claimed = wallet_key(row.get("wallet_address"))
            if claimed and claimed != address:
                continue
            key = receipt_key(row)
            proof = proofs.get(key, {})
            # Hash-only submissions need both the receipt sender and a matching connection.
            if not claimed and (
                row["activity_type"] not in TX
                or proof.get("status") != "finalized"
                or proof.get("sender") != address
                or not _connected_at(connections_by_actor, row, address)
            ):
                continue
            chain = chain_id(row.get("chain_id"))
            linked_chain = str(item["chain"] or "").lower()
            if not chain or (
                linked_chain != ("svm" if chain == SOLANA else "evm") and chain_id(linked_chain) != chain
            ):
                continue
            kind = row["activity_type"]
            if kind in WALLET_ACTIONS and len(events) < 10:
                events.append(
                    {
                        "action": WALLET_ACTIONS[kind],
                        "timestamp": row["occurred_at"],
                        "chain": chain,
                    }
                )
            if not key or key in seen or kind not in TX or len(history) >= 10:
                continue
            seen.add(key)
            if proof.get("sender") and proof["sender"] != address:
                proof = {"status": "wallet_mismatch"}
            tx = {
                "tx_hash": row["tx_hash"],
                "chain": chain,
                "timestamp": row["occurred_at"],
                "status": proof.get("status", "observed"),
                "transaction_type": action_kind(proof) if proof.get("status") == "finalized" else "transaction",
            }
            if proof.get("usd") is not None and proof["status"] == "finalized":
                tx["value_usd"] = proof["usd"]
            session = row.get("session_id")
            if include_campaigns and session and proof.get("status") != "wallet_mismatch":
                owner = _owner(row, clicks[session], hours)
                if proof.get("time"):
                    at_block = {**row, "occurred_at": proof["time"]}
                    if _owner(at_block, clicks[session], hours) != owner:
                        owner = None
                tx["campaign_id"] = owner
            history.append(tx)
        item.update(recent_transactions=history, connection_history=events)


async def ownership(tenant, profile, items):
    """Return only proof status. A link alone never proves ownership."""
    from identity.identity.hashing import hash_wallet
    from identity.identity.verification_repository import VerificationEvidenceRepository

    if not items:
        return
    records = await VerificationEvidenceRepository().list_for_tenant(
        tenant,
        limit=ALL_ROWS,
        extra={
            "canonical_entity_id": profile,
            "identifier_type": "wallet",
            "status": "active",
            "evidence_type": "wallet_ownership_verified",
        },
    )
    now = utc_now()
    verified = {}
    for row in records:
        namespace = (row.get("metadata") or {}).get("chain_namespace")
        expires = row.get("expires_at")
        if (
            namespace
            and row.get("tenant_id") == tenant
            and row.get("canonical_entity_id") == profile
            and row.get("verification_method") == "wallet_signature"
            and not row.get("revoked_at")
            and (not expires or (parse_event_time(expires) or now) > now)
        ):
            instant = parse_event_time(row.get("verified_at"))
            if instant and instant <= now:
                key = (namespace, row.get("identifier_hash"))
                verified[key] = max(instant, verified.get(key, instant))
    for item in items:
        chain = str(item.get("chain") or "").lower()
        network = chain_id(chain)
        namespace = "eip155:" + network if network and network != SOLANA else chain
        if (
            not namespace.startswith(("eip155:", "solana:"))
            or item["metadata"].get("tenant_id") != tenant
        ):
            continue
        at = verified.get((namespace, hash_wallet(item.get("address") or "", namespace)))
        if at:
            item["ownership_verified_at"] = at.isoformat()
