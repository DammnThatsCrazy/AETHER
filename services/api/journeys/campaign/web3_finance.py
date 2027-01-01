"""What a campaign's wallets did next, in the financial reports Aether received.

A campaign action joins a wallet only through chain evidence, and a wallet joins
a report only through a wallet or person already recorded for that address. The
join is a sequence in time. It never says that the campaign caused the activity.

Linking somebody's campaign visit to their finances needs their consent to
``financial_activity``. A wallet without it is counted and nothing else is shown.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext

from pydantic import ValidationError

from actions.agentic_observability.financial_analytics import booked_transfers, superseded
from actions.agentic_observability.mcp_feed import FeedSubject, MCPFeedObservation, payload_intact
from governance.consent.authority import evaluate_consent
from journeys.measurement.repositories.report_snapshot import campaign_snapshot
from journeys.measurement.web3_actions import SOLANA, wallet_key
from journeys.measurement.web3_campaign import action_kind, attribute, campaign_evidence
from repositories.lake import BronzeRepository
from repositories.repos import WalletRepository
from shared.graph.graph import EdgeType, VertexType, get_graph_client, tenant_of, tenant_vertex_id, user_vertex_id

WALLETS, REPORTS, ROWS = 200, 1000, 50
_NETWORKS = {"1": "ethereum", "8453": "base", "42161": "arbitrum", "10": "optimism", "137": "polygon", SOLANA: "solana"}


def event_reference(action: dict) -> str | None:
    """The reference the blockchain reader gives the same transfer."""
    network = _NETWORKS.get(action["chain"])
    if not network or (network != "solana" and action.get("index") is None):
        return None
    event = action["tx"] if network == "solana" else f"{action['tx']}:{action['index']}"
    return hashlib.sha256(json.dumps([network + "-event-v1", event], separators=(",", ":")).encode()).hexdigest()


async def _consented(tenant: str, actors: set) -> bool:
    """Everyone seen using the wallet has to agree. Nobody known means no consent."""
    for profile, anonymous in actors:
        allowed, _ = await evaluate_consent(tenant, profile, anonymous, "financial_activity")
        if not allowed:
            return False
    return bool(actors)


async def _identities(tenant: str, wallets: dict[str, dict]) -> dict[str, tuple[str, FeedSubject]]:
    """Recorded wallet and person IDs for these addresses, as ``id -> (address, subject)``."""
    wanted: dict[str, set[str]] = defaultdict(set)
    for address, seen in wallets.items():
        ids = {address, f"wallet:{address}", tenant_vertex_id(tenant, f"wallet:{address}")}
        ids |= {tenant_vertex_id(tenant, f"wallet:{chain}:{address}") for chain in seen["chains"]}
        ids |= {i for profile, _ in seen["actors"] if profile for i in (profile, user_vertex_id(tenant, profile))}
        for each in ids:
            wanted[each].add(address)
    for row in await WalletRepository().find_many_in(tenant, "address", wallets, each=5, ignore_case=True):
        # A Solana address in another spelling is another wallet.
        if (address := wallet_key(row["address"])) in wallets:
            wanted[row["wallet_id"]].add(address)
    graph, found = get_graph_client(), {}
    kinds = {VertexType.WALLET: "wallet", VertexType.USER: "human"}
    vertices = await graph.get_vertices_by_ids(tenant, list(wanted))
    for person in [v for v in vertices if v.vertex_type == VertexType.USER]:
        # Wallets the person already linked, in whatever spelling the address was given.
        for owned in await graph.get_neighbors(person.vertex_id, edge_type=EdgeType.OWNS):
            address = wallet_key((owned.properties or {}).get("address"))
            if owned.vertex_type == VertexType.WALLET and tenant_of(owned.properties) == tenant and address in wallets:
                wanted[owned.vertex_id].add(address)
                vertices.append(owned)
    for vertex in vertices:
        addresses = wanted[vertex.vertex_id]
        # A person can use several campaign wallets, so any one of them stands for the person.
        if vertex.vertex_type in kinds and (len(addresses) == 1 or vertex.vertex_type == VertexType.USER):
            first = min(addresses, key=lambda a: wallets[a]["first_at"])
            found[vertex.vertex_id] = (first, FeedSubject(kind=kinds[vertex.vertex_type], id=vertex.vertex_id))
    return found


async def _reports(tenant: str, parties: list[str]) -> tuple[list, bool]:
    """Intact reports that name these parties and whose every other party may be read too."""
    repository = BronzeRepository("sdk_events")
    # One page holds at most this many, so ask separately whether there is more.
    rows = await repository.find_feed_page(tenant, parties=parties, limit=REPORTS)
    more = len(rows) == REPORTS and bool(await repository.find_feed_page(
        tenant, parties=parties, limit=1, before=(rows[-1]["created_at"], rows[-1]["id"])))
    allowed: dict[tuple, bool] = {}
    kept = []
    for row in rows:
        raw = ((row.get("payload") or {}).get("properties") or {}).get("mcpFeed")
        if row.get("tenant_id") != tenant or not raw or not payload_intact(row):
            continue
        try:
            feed = MCPFeedObservation.model_validate(raw)
        except ValidationError:
            continue
        for party in feed.subjects().values():
            key = (party.kind, party.id)
            if key not in allowed:
                allowed[key] = await party.exists_in(tenant) and await party.permits_link(tenant)
        if feed.tenant_id == tenant and all(allowed[p.kind, p.id] for p in feed.subjects().values()):
            kept.append((row["event_id"], feed, row["received_at"]))
    return kept, more


def _totals(entries) -> list[dict]:
    sums: dict = defaultdict(lambda: [Decimal(0), 0])
    with localcontext() as ctx:
        ctx.prec = 2200
        for unit, amount in entries:
            sums[unit][0] += amount
            sums[unit][1] += 1
    return [{"unit": unit, "amount": format(total, "f"), "transfers": count}
            for unit, (total, count) in sorted(sums.items())]


async def campaign_finance(tenant: str, campaign: str, start, end, *, followup_days: int = 30) -> dict:
    async with campaign_snapshot() as snapshot:
        evidence = await campaign_evidence(tenant, start, end, snapshot)
    if isinstance(evidence, str):
        return {"state": evidence}
    rows, touches, proofs, prior, hours = evidence
    _, actions, _, _ = attribute(tenant, campaign, rows, touches, proofs, hours,
                                 start=start, end=end, prior_wallet_events=prior)
    wallets: dict[str, dict] = {}
    for action in sorted(actions, key=lambda a: a["time"]):
        seen = wallets.setdefault(action["sender"], {
            "first_at": datetime.fromisoformat(action["time"]), "chains": set(), "actors": set(), "actions": []})
        seen["chains"].add(action["chain"])
        seen["actors"] |= action["actors"]
        seen["actions"].append(action)
    if not wallets:
        return {"state": "empty"}
    gaps = set()
    considered = dict(list(wallets.items())[:WALLETS])
    if len(wallets) > WALLETS:
        gaps.add("wallet_limit")
    consented = {address: seen for address, seen in considered.items() if await _consented(tenant, seen["actors"])}
    identities = await _identities(tenant, consented) if consented else {}
    reports, cut = await _reports(tenant, sorted(identities)) if identities else ([], False)
    if cut:
        gaps.add("report_limit")
    replaced = superseded(reports)
    known = {(s.kind, s.id): address for address, s in identities.values()}

    def linked(party: FeedSubject | None) -> str | None:
        return known.get((party.kind, party.id)) if party else None

    def addresses(feed: MCPFeedObservation) -> set[str]:
        return {a for party in feed.subjects().values() if (a := linked(party))}

    references = {ref: action for seen in consented.values() for action in seen["actions"]
                  if (ref := event_reference(action))}
    until = (end or datetime.now(timezone.utc)) + timedelta(days=followup_days)
    matched, conflicts, later = {}, set(), []
    for item in reports:
        receipt, feed, _ = item
        if receipt in replaced or feed.basis != "source_reported":
            continue
        action = references.get(feed.correlation_id)
        if action:
            matched.setdefault(feed.correlation_id, []).append(receipt)
            moved = feed.metrics.get("net_flow", feed.metrics.get("amount"))
            # Other actions are net of refunds, and this report is about one of their transfers.
            whole = action_kind(action) in {"bridge", "transfer"}
            if whole and moved is not None and feed.provider == "evm_rpc" and abs(Decimal(moved)) != Decimal(action["amount"]):
                conflicts.add(feed.correlation_id)
        elif any(consented[a]["first_at"] <= feed.observed_at < until for a in addresses(feed)):
            later.append(item)

    paid, received, agents = [], [], defaultdict(lambda: {"reports": set(), "funded": []})
    transfers, _ = booked_transfers(later)
    for _, _, payer, payee, unit, amount in transfers:
        if linked(payer) and not linked(payee):
            paid.append((unit, amount))
            if payee.kind == "agent":
                agents[payee.id]["funded"].append((unit, amount))
        elif linked(payee) and not linked(payer):
            received.append((unit, amount))
    for receipt, feed, _ in later:
        for party in feed.subjects().values():
            if party.kind == "agent":
                agents[party.id]["reports"].add(receipt)
    later.sort(key=lambda item: (item[1].observed_at, item[0]), reverse=True)
    if len(later) > ROWS:
        gaps.add("result_limit")
    if len(consented) < len(considered):
        gaps.add("consent_missing")
    if consented.keys() - {address for address, _ in identities.values()}:
        gaps.add("wallet_not_linked")
    return {
        "state": "partial" if gaps else "available",
        "gaps": sorted(gaps),
        "basis": "after_first_verified_action",
        "followup_days": followup_days,
        "execution_by_aether": False,
        "wallets": {
            "verified": len(wallets),
            "consented": len(consented),
            "linked": len({address for address, _ in identities.values()}),
            "with_later_activity": len(set().union(*(addresses(feed) for _, feed, _ in later))) if later else 0,
        },
        "verified_actions": {
            "total": len(actions),
            "by_kind": dict(sorted(Counter(map(action_kind, actions)).items())),
            "also_reported": len(matched),
            "different_amounts": len(conflicts),
        },
        "later": {
            "reports": len(later),
            "by_category": dict(sorted(Counter(feed.category for _, feed, _ in later).items())),
            "by_provider": dict(sorted(Counter(feed.provider for _, feed, _ in later).items())),
            "paid": _totals(paid),
            "received": _totals(received),
        },
        "agents": [{"id": name, "reports": len(seen["reports"]), "funded": _totals(seen["funded"])}
                   for name, seen in sorted(agents.items(), key=lambda e: (-len(e[1]["reports"]), e[0]))][:ROWS],
        "reports": [{
            "id": receipt, "observed_at": feed.observed_at.isoformat(), "provider": feed.provider,
            "category": feed.category, "activity": feed.activity, "stage": feed.stage,
            "metrics": feed.metrics, "metric_units": feed.metric_units,
            "participants": [{"role": role, "kind": s.kind, "id": s.id} for role, s in feed.roles().items()],
        } for receipt, feed, _ in later[:ROWS]],
    }
