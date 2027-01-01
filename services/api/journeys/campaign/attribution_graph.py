"""The ``attribution_v1`` campaign graph view: four layers, bounded, resumable.

Seeds are a conversion (virtual vertex), its credited touchpoints, and the
action records of its agent proof. A credited touchpoint is a Silver ledger
row, not a graph vertex: it is read back through the touchpoint repository,
shown as a virtual ``Touchpoint`` node, and its person and session vertices
seed the walk (linked by uncounted ``TOUCHPOINT_SUBJECT`` edges). A breadth-first walk follows tenant-owned
edges up to ``depth``. Every edge keeps its stored direction and is
classified into H2H, H2A, A2H or A2A. Only contact between two people or agents
is counted (``shared.graph.edge_meaning``), in the layer its two ends say; every
other edge (a device used, a page viewed, a likeness, a correlation) is shown
with ``counted: false`` and never enters ``layer_counts``.

The walk is done whole (under a hard ceiling), sorted by ``(type, id)`` and
paged by offset, so a resumed page neither skips nor repeats an edge. The
cursor is bound to the tenant, the caller's rights, the filters and the data
snapshot, which includes the walked edges (see ``attribution_cursor``). Every
page carries at least one edge, even when one edge needs more nodes than
``max_nodes``. ``attribution_focus`` filters the walked links and explains one event.
"""

from __future__ import annotations

import ast
import asyncio
from collections import deque
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional

from actions.agent_correlation.projection import action_record_id
from journeys.campaign import attribution_cursor as cursors
from journeys.campaign.attribution_focus import filtered, focus_on, stated
from journeys.campaign.attribution_focus import validated as validated_filters
from journeys.campaign.attribution_reader import attribution_boundary
from shared.graph.edge_meaning import counts_as, meaning_of
from shared.graph.graph import tenant_of
from shared.graph.relationship_layers import (
    SHOWN_WITH_LAYER,
    RelationshipLayer,
    UnknownEdgeTypeError,
    classify_edge_type,
    in_layers,
)
from shared.temporal.instant import coerce_utc_lenient

MAX_DEPTH = 3
MAX_NODES = 500
MAX_EDGES = 1500
WALK_CEILING = 5000
MAX_CAMPAIGN_SEEDS = 200
TOUCHPOINT_READ_CONCURRENCY = 16
LAYERS = ("H2H", "H2A", "A2H", "A2A")
#: v1 counted every edge of a layer, a device or a page view included.
COUNTING = "contact_v2"
_NON_ACTORS = frozenset({"Device", "DeviceFingerprint", "IpAddress", "IPAddress"})
_AGENT_TYPES = frozenset({"Agent", "ExternalAgent", "AgentInstance", "SubAgent"})
_HUMAN_TYPES = frozenset({"User", "Customer", "Person", "Contact"})


def _actor_kind(vertex_type: str, properties: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    if vertex_type in _NON_ACTORS or "Model" in vertex_type:
        return None
    if vertex_type == "Entity":
        # Canonical entities carry their kind as a property: people created by
        # the entity API (entity_type=human) or by identity resolution.
        props = properties or {}
        kind = str(props.get("entity_type") or "").lower()
        if kind == "human" or (not kind and props.get("identity_resolved") is True):
            return "human"
        return "agent" if kind == "agent" else None
    if vertex_type in _AGENT_TYPES:
        return "agent"
    if vertex_type in _HUMAN_TYPES:
        return "human"
    return None


def _validated(request: Mapping[str, Any]) -> dict[str, Any]:
    depth = int(request.get("depth") or MAX_DEPTH)
    max_nodes = int(request.get("max_nodes") or 200)
    max_edges = int(request.get("max_edges") or 600)
    if not 1 <= depth <= MAX_DEPTH:
        raise ValueError(f"depth must be between 1 and {MAX_DEPTH}")
    if not 1 <= max_nodes <= MAX_NODES:
        raise ValueError(f"max_nodes must be between 1 and {MAX_NODES}")
    if not 1 <= max_edges <= MAX_EDGES:
        raise ValueError(f"max_edges must be between 1 and {MAX_EDGES}")
    layers = request.get("relationship_layers") or list(LAYERS)
    unknown = [layer for layer in layers if layer not in LAYERS]
    if unknown:
        raise ValueError(f"unknown relationship layers: {', '.join(map(str, unknown))}")
    window = request.get("time_range") or {}
    try:
        start = attribution_boundary(window.get("start"), exclusive_end=False)
        end = attribution_boundary(window.get("end"), exclusive_end=True)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid time_range: {exc}") from None
    return {
        "depth": depth, "max_nodes": max_nodes, "max_edges": max_edges,
        "layers": sorted(set(layers)), "start": start, "end": end,
        "conversion_id": request.get("conversion_id"), "model": request.get("model"),
        **validated_filters(request),
    }


def _edge_id(edge_type: str, source: str, target: str, valid_from: str) -> str:
    return "e_" + cursors.digest(edge_type, source, target, valid_from)


async def build_graph(
    reader: Any,
    graph_client: Any,
    tenant_id: str,
    campaign_id: str,
    request: Mapping[str, Any],
    *,
    rights: Iterable[str],
    now: datetime,
) -> dict[str, Any]:
    q = _validated(request)
    gaps: list[dict[str, str]] = []
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[str, dict[str, Any]] = {}
    seeds: list[str] = []
    credited: list[str] = []
    credits_out: list[dict[str, Any]] = []
    snapshot_ids: list[str] = []
    seed_limited = False
    conversion: Optional[dict[str, Any]] = None
    conversion_node: Optional[str] = None

    if q["conversion_id"]:
        explained = await reader.explain_conversion(tenant_id, campaign_id, str(q["conversion_id"]), model=q["model"])
        if explained["state"] != "available":
            return _withheld(explained["reason"], now)
        conversion_node = f"conversion:{q['conversion_id']}"
        nodes[conversion_node] = {"id": conversion_node, "type": "Conversion", "actor_kind": None, "virtual": True, "stopped": None}
        credits_out, conversion = explained["credits"], explained["conversion"]
        snapshot_ids.append(explained["snapshot"])
        for credit in credits_out:
            touchpoint = credit.get("touchpoint_id")
            if not touchpoint:
                continue
            credited.append(str(touchpoint))
            edge_id = _edge_id("ATTRIBUTION_CREDIT", conversion_node, touchpoint, credit["credit_id"])
            edges[edge_id] = {
                "id": edge_id, "source": conversion_node, "target": touchpoint, "type": "ATTRIBUTION_CREDIT",
                "layer": None, "counted": False, "evidence": [credit["credit_id"]], "valid_from": None,
                "weight": credit["weight"], "campaign_id": credit["campaign_id"], "confidence": None,
                "channel": credit["channel"], "payment_state": conversion["state"],
            }
        proof = explained.get("proof") or {}
        chain = proof.get("chain") or {}
        for obs in chain.get("observations") or []:
            seeds.append(action_record_id(tenant_id, obs["observation_id"]))
        snapshot_ids += [link["verdict_id"] for link in chain.get("proven_links") or []]
        if proof.get("state") == "unavailable":
            gaps.append({"code": "proof_unavailable", "detail": "the agent proof could not be read"})
    else:
        listed = await reader.list_conversions(tenant_id, campaign_id, model=q["model"], limit=MAX_CAMPAIGN_SEEDS)
        if listed["state"] == "unavailable":
            return _withheld(listed["reason"], now)
        snapshot_ids.append(listed["snapshot"] or "")
        try:
            credits = await reader._campaign_credits(  # noqa: SLF001
                tenant_id, campaign_id, q["model"], (q["start"], q["end"]))
        except Exception:  # noqa: BLE001 - a failed read is unavailable, never an empty graph
            return _withheld("attribution_read_failed", now)
        if q["model"]:
            credits = [c for c in credits if c.get("model_type") == q["model"]]
        all_seeds = sorted({str(c["touchpoint_id"]) for c in credits if c.get("touchpoint_id")})
        credited = all_seeds[:MAX_CAMPAIGN_SEEDS]
        if len(all_seeds) > MAX_CAMPAIGN_SEEDS:
            seed_limited = True
            gaps.append({"code": "seed_limit",
                         "detail": f"walked {MAX_CAMPAIGN_SEEDS} of {len(all_seeds)} credited touchpoints; "
                                   "explain one conversion to see its full graph"})
        gaps.append({"code": "proof_chains_need_conversion",
                     "detail": "agent proof chains are walked for one conversion at a time"})

    credited = list(dict.fromkeys(credited))
    rows: dict[str, Optional[Mapping[str, Any]]] = {}
    if graph_client is None:
        gaps.append({"code": "graph_unavailable", "detail": "no graph backend is configured"})
    else:
        try:
            rows = await _touchpoint_rows(getattr(reader, "_touchpoints", None), tenant_id, credited)
            anchors = [a for tp in credited for a in _anchors(rows.get(tp))]
            await _walk(graph_client, tenant_id, credited + anchors + seeds, q, nodes, edges, gaps)
        except Exception:  # noqa: BLE001 - a partial walk would undercount layers
            return _withheld("graph_read_failed", now)
    _link_touchpoints(credited, rows, nodes, edges, gaps)

    # The walked edges are part of the data: a graph that changes between
    # pages makes the cursor stale instead of skipping or repeating edges.
    # Filters come after it: they choose what is shown of one snapshot.
    snapshot = cursors.snapshot_digest(snapshot_ids + sorted(edges))
    shown, silent = filtered(edges.values(), nodes, q)
    ordered = sorted(shown, key=lambda e: (e["type"], e["id"]))
    # A link that starts or stops matching moves the ones after it, so a cursor
    # is also bound to what the filters let through.
    bound = cursors.binding(
        tenant_id=tenant_id, rights=rights, snapshot=cursors.digest(snapshot, [e["id"] for e in ordered]),
        filters={"campaign": str(campaign_id), **{k: (v.isoformat() if isinstance(v, datetime) else v)
                                                   for k, v in q.items() if k != "max_edges"}},
    )
    offset = 0
    if request.get("continuation_token"):
        offset = cursors.decode_offset(str(request["continuation_token"]), bound)

    if silent:
        gaps.append({"code": "filter_not_stated",
                     "detail": f"{silent} link(s) do not say what the filter asks for and are not shown"})
    if len(shown) < len(edges):
        nodes = {i: nodes[i] for i in {end for e in shown for end in (e["source"], e["target"])}}
    page = ordered[offset:offset + q["max_edges"]]
    reason = "max_edges" if offset + q["max_edges"] < len(ordered) else None
    page_nodes = _page_nodes(page, nodes)
    while len(page_nodes) > q["max_nodes"] and len(page) > 1:
        page = page[:-1]
        page_nodes = _page_nodes(page, nodes)
        reason = "max_nodes"
    if offset + len(page) >= len(ordered):
        reason = None
    elif not page:
        reason = reason or "max_nodes"
    next_offset = offset + len(page)

    layer_counts: dict[str, int] = {}
    for edge in ordered:
        if edge["counted"]:
            layer_counts[edge["layer"]] = layer_counts.get(edge["layer"], 0) + 1
    actor_counts: dict[str, int] = {}
    for node in nodes.values():
        if node["actor_kind"]:
            actor_counts[node["actor_kind"]] = actor_counts.get(node["actor_kind"], 0) + 1

    truncated = reason is not None and bool(page)
    if seed_limited and not truncated:
        # The last page of a capped walk: complete for the walked seeds only.
        truncated, reason = True, "seed_limit"
    return {
        "view": "attribution_v1",
        "state": "available",
        "reason": None,
        "nodes": page_nodes,
        "edges": page,
        "credits": credits_out,
        "conversion": conversion,
        "focus": focus_on(str(request["focus"]), ordered, nodes, credits_out, conversion_node) if request.get("focus") else None,
        "gaps": gaps,
        "layer_counts": layer_counts,
        "counting": COUNTING,
        "actor_counts": actor_counts,
        "as_of": now.isoformat(),
        "snapshot": snapshot,
        "truncated": truncated,
        "truncation_reason": reason if truncated else None,
        "continuation_token": cursors.encode(next_offset, bound) if truncated and reason != "seed_limit" else None,
    }


async def _touchpoint_rows(repo: Any, tenant_id: str,
                           touchpoint_ids: list[str]) -> dict[str, Optional[Mapping[str, Any]]]:
    if repo is None or not touchpoint_ids:
        return {}
    gate = asyncio.Semaphore(TOUCHPOINT_READ_CONCURRENCY)

    async def one(touchpoint_id: str) -> Optional[Mapping[str, Any]]:
        async with gate:
            return await repo.get(tenant_id, touchpoint_id)

    found = await asyncio.gather(*(one(tp) for tp in touchpoint_ids))
    return dict(zip(touchpoint_ids, found))


def _anchors(row: Optional[Mapping[str, Any]]) -> list[str]:
    """The graph identities a touchpoint row was projected onto: its person and session."""
    if not row:
        return []
    person = row.get("profile_id") or row.get("cluster_id") or row.get("anonymous_id")
    return [str(v) for v in dict.fromkeys((person, row.get("session_id"))) if v]


def _link_touchpoints(credited: list[str], rows: Mapping[str, Optional[Mapping[str, Any]]],
                      nodes: dict[str, dict[str, Any]], edges: dict[str, dict[str, Any]],
                      gaps: list[dict[str, str]]) -> None:
    unresolved = 0
    for touchpoint in credited:
        row = rows.get(touchpoint)
        if touchpoint not in nodes:
            nodes[touchpoint] = {"id": touchpoint, "type": "Touchpoint", "actor_kind": None, "virtual": True, "stopped": None}
            if row is None:
                unresolved += 1
                nodes[touchpoint]["stopped"] = "no_record"
        occurred = coerce_utc_lenient((row or {}).get("occurred_at"))
        valid_text = occurred.isoformat() if occurred else None
        for anchor in _anchors(row):
            if anchor == touchpoint or anchor not in nodes:
                continue
            edge_id = _edge_id("TOUCHPOINT_SUBJECT", touchpoint, anchor, valid_text or "")
            edges.setdefault(edge_id, {
                "id": edge_id, "source": touchpoint, "target": anchor, "type": "TOUCHPOINT_SUBJECT",
                "layer": None, "counted": False, "evidence": [touchpoint], "valid_from": valid_text,
                "channel": (row or {}).get("channel"), "payment_state": None, "confidence": None,
            })
    if unresolved:
        gaps.append({"code": "touchpoint_unresolved",
                     "detail": f"{unresolved} credited touchpoint(s) have no ledger row or graph vertex"})


def _page_nodes(page: list[dict[str, Any]], nodes: Mapping[str, dict[str, Any]]) -> list[dict[str, Any]]:
    ids = {e["source"] for e in page} | {e["target"] for e in page}
    return [nodes[i] for i in sorted(ids) if i in nodes]


async def _walk(graph_client: Any, tenant_id: str, seeds: list[str], q: Mapping[str, Any],
                nodes: dict[str, dict[str, Any]], edges: dict[str, dict[str, Any]],
                gaps: list[dict[str, str]]) -> None:
    async def visible(vertex_id: str) -> Optional[dict[str, Any]]:
        if vertex_id in nodes:
            return nodes[vertex_id]
        vertex = await graph_client.get_vertex_for_tenant(tenant_id, vertex_id)
        if vertex is None:
            return None
        nodes[vertex_id] = {"id": vertex_id, "type": vertex.vertex_type,
                            "actor_kind": _actor_kind(vertex.vertex_type, vertex.properties), "virtual": False,
                            "stopped": None}
        return nodes[vertex_id]

    visited: set[str] = set()
    queue = deque((s, 0) for s in dict.fromkeys(seeds))
    unknown_types: set[str] = set()
    while queue:
        vertex_id, depth = queue.popleft()
        if vertex_id in visited or depth >= q["depth"]:
            continue
        visited.add(vertex_id)
        if await visible(vertex_id) is None:
            continue
        for edge in await graph_client.get_edges(vertex_id, direction="both"):
            if tenant_of(edge.properties) != str(tenant_id):
                continue
            try:
                layer = classify_edge_type(edge.edge_type)
            except UnknownEdgeTypeError:
                unknown_types.add(edge.edge_type)
                continue
            always_shown = layer is RelationshipLayer.EXCLUDED and edge.edge_type not in SHOWN_WITH_LAYER
            # For contact the ends decide the layer, so it is filtered once both ends are read.
            wanted = always_shown or in_layers(edge.edge_type, q["layers"])
            if not wanted and meaning_of(edge.edge_type) != "contact":
                continue
            valid_from_raw = edge.properties.get("valid_from") or edge.created_at
            valid_from = coerce_utc_lenient(valid_from_raw)
            if valid_from is not None and (
                (q["start"] is not None and valid_from < q["start"])
                or (q["end"] is not None and valid_from >= q["end"])
            ):
                continue
            other = edge.to_vertex_id if edge.from_vertex_id == vertex_id else edge.from_vertex_id
            known = other in nodes
            if await visible(other) is None:
                continue
            contact = counts_as(edge.edge_type, *(nodes[end]["actor_kind"] for end in (edge.from_vertex_id, edge.to_vertex_id)))
            if not (contact in q["layers"] if contact else wanted):
                if not known:
                    del nodes[other]
                continue
            valid_text = valid_from.isoformat() if valid_from else None
            edge_id = _edge_id(edge.edge_type, edge.from_vertex_id, edge.to_vertex_id, valid_text or "")
            if edge_id not in edges:
                edges[edge_id] = {
                    "id": edge_id, "source": edge.from_vertex_id, "target": edge.to_vertex_id,
                    "type": edge.edge_type, "layer": contact or layer.value,
                    "counted": contact is not None,
                    "evidence": _edge_evidence(edge.properties),
                    "valid_from": valid_text, **stated(edge.properties),
                }
            if len(edges) >= WALK_CEILING:
                for node in nodes.values():
                    if node["id"] not in visited and not node["virtual"]:
                        node["stopped"] = "walk_ceiling"
                gaps.append({"code": "walk_ceiling", "detail": f"the walk stopped at {WALK_CEILING} edges"})
                return
            queue.append((other, depth + 1))
    for node in nodes.values():
        if node["id"] not in visited and not node["virtual"]:
            node["stopped"] = "depth"
    if unknown_types:
        gaps.append({"code": "unclassified_edge_types", "detail": ", ".join(sorted(unknown_types))})


def _reference_list(value: Any) -> list[Any]:
    """A list property as a list. The Neptune backend stores every value as text."""
    if isinstance(value, str):
        text = value.strip()
        if text in ("", "None"):
            return []
        try:
            value = ast.literal_eval(text) if text.startswith(("[", "(")) else [text]
        except (ValueError, SyntaxError):
            value = [text]
    return list(value or [])


def _edge_evidence(properties: dict[str, Any]) -> list[str]:
    """Evidence behind an edge. ``evidence_refs`` is what the writer stores; edges
    written earlier may carry ``evidence_ids``."""
    refs = [*_reference_list(properties.get("evidence_refs")), *_reference_list(properties.get("evidence_ids"))]
    return list(dict.fromkeys(str(ref) for ref in refs))[:10]


def _withheld(reason: Optional[str], now: datetime) -> dict[str, Any]:
    return {
        "view": "attribution_v1", "state": "unavailable", "reason": reason,
        "nodes": [], "edges": [], "credits": [], "conversion": None, "focus": None, "gaps": [], "layer_counts": {}, "counting": COUNTING, "actor_counts": {},
        "as_of": now.isoformat(), "snapshot": None, "truncated": False, "truncation_reason": None,
        "continuation_token": None,
    }
