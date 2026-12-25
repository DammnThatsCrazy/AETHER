"""One event of the ``attribution_v1`` view, and the filters on its links.

Both work on edges that the graph already walked. So the event, the drawing, the table, the timeline and the
API read one snapshot, and looking at an event never changes a count or an amount.
"""
from __future__ import annotations

from collections import deque
from decimal import Decimal
from typing import Any, Iterable, Mapping, Optional

ROLES = ("human", "agent")
MAX_PATHS = 25
#: Records of the attribution run itself: they are certain, so they state no confidence.
LEDGER = frozenset({"ATTRIBUTION_CREDIT", "TOUCHPOINT_SUBJECT"})
STOPS = {
    "depth": "The view ends here. What lies beyond it was not read; it is not known to be nothing.",
    "walk_ceiling": "The view reached its limit of links here, so more may follow.",
    "no_record": "This touchpoint is credited, but no record of it was found, so nothing can be followed from it.",
}
_OWNERS = {
    "Conversion": "campaign360", "Touchpoint": "campaign360", "Campaign": "campaign360",
    "User": "profile360", "Customer": "profile360", "Person": "profile360", "Contact": "profile360", "Entity": "profile360",
    "Agent": "agent360", "ExternalAgent": "agent360", "AgentInstance": "agent360", "SubAgent": "agent360",
    "ActionRecord": "execution360", "Task": "execution360", "Tool": "execution360",
    "Session": "journey360", "Device": "infrastructure360", "DeviceFingerprint": "infrastructure360", "IPAddress": "infrastructure360",
    "Wallet": "economic360", "Payment": "economic360", "Transaction": "economic360", "Order": "commerce360", "Product": "commerce360",
}


def stated(properties: Mapping[str, Any]) -> dict[str, Any]:
    """What a stored link says about its channel, its payment and how sure it is. ``None``: it does not say."""
    def text(*names: str) -> Optional[str]:
        return next((str(v) for n in names if (v := properties.get(n)) not in (None, "", "None")), None)

    try:
        sure = float(properties["confidence"])
    except (KeyError, TypeError, ValueError):
        sure = None
    return {"channel": text("channel"), "payment_state": text("payment_state", "settlement_status"),
            "confidence": sure if sure is not None and 0 <= sure <= 1 else None}


def validated(request: Mapping[str, Any]) -> dict[str, Any]:
    roles = sorted(set(request.get("actor_roles") or []))
    if unknown := [r for r in roles if r not in ROLES]:
        raise ValueError(f"unknown actor roles: {', '.join(map(str, unknown))}")
    sure = request.get("min_confidence")
    if sure is not None and not 0 <= float(sure) <= 1:
        raise ValueError("min_confidence must be between 0 and 1")
    return {"actor_roles": roles, "channels": sorted(set(request.get("channels") or [])),
            "payment_states": sorted(set(request.get("payment_states") or [])),
            "min_confidence": None if sure is None else float(sure)}


def filtered(edges: Iterable[dict[str, Any]], nodes: Mapping[str, Mapping[str, Any]],
             asked: Mapping[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """The links that match, and how many were left out because they do not say what was asked for."""
    kept, silent = [], 0
    for edge in edges:
        ledger = edge["type"] in LEDGER
        if asked["actor_roles"] and not ledger and any(
                (kind := nodes[end]["actor_kind"]) and kind not in asked["actor_roles"] for end in (edge["source"], edge["target"])):
            continue
        wanted = [(edge["channel"], asked["channels"]), (edge["payment_state"], asked["payment_states"])]
        if any(said is not None and said not in of for said, of in wanted if of):
            continue
        sure = None if ledger else asked["min_confidence"]
        if sure is not None and edge["confidence"] is not None and edge["confidence"] < sure:
            continue
        if any(said is None for said, of in wanted if of) or (sure is not None and edge["confidence"] is None):
            silent += 1
            continue
        kept.append(edge)
    return kept, silent


def _sum(credits: list[Mapping[str, Any]], field: str) -> Optional[str]:
    values = [c.get(field) for c in credits]
    return None if not values or any(v is None for v in values) else format(sum(map(Decimal, values)), "f")


def _paths(edges: list[dict[str, Any]], goals: set[str], start: Optional[str]) -> tuple[list[list[str]], bool]:
    """Every shortest way from the conversion to the event, through each of its credits, as link IDs.

    Two links between the same ends are two ways. The second value says whether there are more than ``MAX_PATHS``."""
    touching: dict[str, list[tuple[str, str]]] = {}
    for edge in edges:
        if edge["type"] != "ATTRIBUTION_CREDIT":
            touching.setdefault(edge["source"], []).append((edge["target"], edge["id"]))
            touching.setdefault(edge["target"], []).append((edge["source"], edge["id"]))
    # How far every node is from the event.
    away, queue = dict.fromkeys(goals, 0), deque(sorted(goals))
    while queue:
        at = queue.popleft()
        for other, _ in touching.get(at, ()):
            if other not in away:
                away[other] = away[at] + 1
                queue.append(other)
    found: list[list[str]] = []
    ways = [(e["target"], [e["id"]]) for e in edges
            if e["type"] == "ATTRIBUTION_CREDIT" and e["source"] == start and e["target"] in away]
    while ways and len(found) <= MAX_PATHS:
        at, path = ways.pop()
        if at in goals:
            found.append(path)
        else:
            ways += [(other, [*path, link]) for other, link in touching[at] if away[other] == away[at] - 1]
    return sorted(found[:MAX_PATHS]), len(found) > MAX_PATHS


def focus_on(ref: str, edges: list[dict[str, Any]], nodes: Mapping[str, Mapping[str, Any]],
             credits: list[Mapping[str, Any]], conversion_node: Optional[str]) -> dict[str, Any]:
    """An event (a node), a link or ``campaign:<id>``: its links in order, every way to it and every possible source."""
    by_id = {e["id"]: e for e in edges}
    campaign = ref.removeprefix("campaign:") if ref.startswith("campaign:") else None
    said: dict[str, Any] = {"id": ref}
    if campaign is not None and any(c.get("campaign_id") == campaign for c in credits):
        mine = [e for e in edges if e["type"] == "ATTRIBUTION_CREDIT" and e["campaign_id"] == campaign]
        own = [c for c in credits if c.get("campaign_id") == campaign]
        goals, about = {e["target"] for e in mine}, mine
        parents = []
        said |= {"kind": "campaign", "owner": "campaign360", "share": {
            "weight": _sum(own, "weight"), "gross": _sum(own, "gross"), "net": _sum(own, "net"), "currency": own[0].get("currency")}}
    elif ref in by_id:
        edge = by_id[ref]
        goals, about = {edge["source"], edge["target"]}, [edge]
        parents = [e for e in edges if e["target"] == edge["source"]]
        said |= {"kind": "edge", "edge": edge, "owner": _OWNERS.get(nodes[edge["target"]]["type"])}
    elif ref in nodes and any(ref in (e["source"], e["target"]) for e in edges):
        goals, about = {ref}, [e for e in edges if ref in (e["source"], e["target"])]
        parents = [e for e in about if e["target"] == ref]
        said |= {"kind": "node", "node": nodes[ref], "owner": _OWNERS.get(nodes[ref]["type"])}
    else:
        return {"id": ref, "kind": "missing", "reason": "not_in_view",
                "detail": "No link of this view touches it. It may lie beyond the depth, the period or the filters."}
    paths, more = _paths(edges, goals, conversion_node)
    walked = {i for path in paths for i in path}
    mentioned = walked | {e["id"] for e in [*about, *parents]}
    stops = {end for i in mentioned for end in (by_id[i]["source"], by_id[i]["target"]) if nodes[end].get("stopped")}
    return {
        **said,
        "edges": [by_id[i] for i in sorted(mentioned)],
        "timeline": [e["id"] for e in sorted(about, key=lambda e: (e["valid_from"] is None, e["valid_from"] or "", e["id"]))],
        "paths": paths, "more_paths": more,
        "parents": [{"from": e["source"], "edge_id": e["id"], "on_path": e["id"] in walked}
                    for e in sorted(parents, key=lambda e: (e["source"], e["id"]))],
        "evidence": sorted({ref for e in about for ref in e["evidence"]}),
        "stops": [{"node": n, "reason": nodes[n]["stopped"], "detail": STOPS[nodes[n]["stopped"]]} for n in sorted(stops)],
    }
