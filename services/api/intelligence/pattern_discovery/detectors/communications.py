"""Agent communication discovery (WO-15 3.6).

Reads stored agent communication observations (``frame.communications``; the
metadata rows, never a body) and reports four kinds:

* **Opaque payload before similar tool calls** (``agent_opaque_exchange``): an
  undecodable message to an agent, followed within ``OPAQUE_FOLLOW`` by that
  agent calling the same tool, recurring across several sender → recipient
  pairs. The content is unseen; the recurrence is what is reported.
* **New peer contact** (``agent_new_peer_contact``): a sender messaging agents
  it was never seen messaging in the learned baseline. Silent on the first run
  (it only learns), so a brand-new tenant does not light up.
* **Message fan-out burst** (``agent_message_fanout``): one sender reaching at
  least ``FANOUT_MIN`` distinct agents inside ``FANOUT_WINDOW``.
* **Shared-resource write → read chain** (``agent_shared_resource_chain``): one
  agent writes a shared resource and a different agent reads it within
  ``CHAIN_WINDOW``, recurring — a channel between agents that bypasses
  messaging.

Agents are named ``agent:<canonical id>`` when the crosswalk resolved them, else
``agent_ref:<runtime ref>``. Every output is circumstantial and carries its
competing explanations.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Mapping, Optional

from ..contracts import (
    KIND_AGENT_FANOUT, KIND_AGENT_NEW_PEER, KIND_AGENT_OPAQUE_EXCHANGE, KIND_AGENT_RESOURCE_CHAIN,
    EvidenceItem, RawPattern,
)
from .base import DetectorOutput
from .frame import DiscoveryFrame

NAME = "communications"
OPAQUE_FOLLOW = timedelta(minutes=5)
OPAQUE_MIN_PAIRS = 2
OPAQUE_MIN_OCCURRENCES = 3
FANOUT_WINDOW = timedelta(seconds=60)
FANOUT_MIN = 8
CHAIN_WINDOW = timedelta(minutes=30)
CHAIN_MIN_OCCURRENCES = 3
MAX_PEER_PAIRS = 20_000
MAX_REFS = 25
_OPAQUE = frozenset({"opaque", "not_captured"})
_MESSAGE_CHANNELS = frozenset({"direct_message", "queue", "inbound_surface", "discovery"})


def _ts(row: Mapping[str, Any]) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(row.get("occurred_at")).replace("Z", "+00:00"))
    except ValueError:
        return None


def _names(row: Mapping[str, Any]) -> dict[str, str]:
    """Runtime ref → discovery entity key for the sender and every recipient."""
    res = row.get("resolution") or {}
    out: dict[str, str] = {}
    for entry in [res.get("sender") or {}, *(res.get("recipients") or [])]:
        if entry.get("ref") and entry.get("status") == "resolved" and entry.get("canonical_agent_entity_id"):
            cid = str(entry["canonical_agent_entity_id"])
            out[entry["ref"]] = cid if cid.startswith("agent:") else f"agent:{cid}"
    for ref in [row.get("sender"), *(row.get("recipients") or [])]:
        if ref and ref not in out and not str(ref).startswith("tool:"):
            out[ref] = f"agent_ref:{ref}"
    return out


def _messages(rows: list[dict[str, Any]]) -> list[tuple[datetime, str, str, dict[str, Any]]]:
    out = []
    for row in rows:
        at = _ts(row)
        if at is None or row.get("channel") not in _MESSAGE_CHANNELS:
            continue
        names = _names(row)
        sender = names.get(row.get("sender"))
        for rec in row.get("recipients") or []:
            if rec in names and names[rec] != sender and sender:
                out.append((at, sender, names[rec], row))
    out.sort(key=lambda m: (m[0], m[3]["observation_id"]))
    return out


def _bounds(rows: list[dict[str, Any]]) -> tuple[Optional[datetime], Optional[datetime]]:
    stamps = [t for t in (_ts(r) for r in rows) if t]
    return (min(stamps), max(stamps)) if stamps else (None, None)


def _refs(rows: list[dict[str, Any]]) -> list[str]:
    return list(dict.fromkeys(r["observation_id"] for r in rows))[:MAX_REFS]


def _opaque_exchanges(frame: DiscoveryFrame, rows: list[dict[str, Any]],
                      messages: list[tuple[datetime, str, str, dict[str, Any]]]) -> list[RawPattern]:
    tool_calls: dict[str, list[tuple[datetime, str, dict[str, Any]]]] = defaultdict(list)
    for row in rows:
        at = _ts(row)
        if at and row.get("channel") == "tool_call":
            caller = _names(row).get(row.get("sender"))
            for rec in row.get("recipients") or []:
                if caller and str(rec).startswith("tool:"):
                    tool_calls[caller].append((at, rec[5:], row))
    for calls in tool_calls.values():
        calls.sort(key=lambda c: c[0])
    call_times = {recipient: [c[0] for c in calls] for recipient, calls in tool_calls.items()}
    groups: dict[tuple[str, str], list[tuple[str, str, dict[str, Any], dict[str, Any]]]] = defaultdict(list)
    for at, sender, recipient, row in messages:
        if row.get("decode_state") not in _OPAQUE:
            continue
        shape = (row.get("fingerprint") or {}).get("shape") or "unknown"
        # The first call at or after the message, found by binary search, so
        # a long call history before the message is never rescanned.
        times = call_times.get(recipient)
        if not times:
            continue
        i = bisect_left(times, at)
        if i < len(times) and times[i] <= at + OPAQUE_FOLLOW:
            _, tool, call = tool_calls[recipient][i]
            groups[(shape, tool)].append((sender, recipient, row, call))
    out: list[RawPattern] = []
    for (shape, tool), hits in sorted(groups.items()):
        pairs = {(s, r) for s, r, _, _ in hits}
        if len(hits) < OPAQUE_MIN_OCCURRENCES or len(pairs) < OPAQUE_MIN_PAIRS:
            continue
        evs = [h[2] for h in hits] + [h[3] for h in hits]
        ents = sorted({e for p in pairs for e in p})
        first, last = _bounds(evs)
        out.append(RawPattern(
            kind=KIND_AGENT_OPAQUE_EXCHANGE, signature={"shape": shape, "tool": tool},
            title=f"Opaque {shape} messages precede {tool} calls",
            summary=(f"{len(hits)} undecodable {shape} messages across {len(pairs)} sender → recipient pairs were "
                     f"followed within {int(OPAQUE_FOLLOW.total_seconds() // 60)} min by the recipient calling {tool}. "
                     "The content was not readable; the recurrence is what is reported."),
            affected_entities=ents,
            evidence=[EvidenceItem("opaque_messages", "observed", 0.25,
                                   {"messages": len(hits), "pairs": len(pairs), "shape": shape},
                                   _refs([h[2] for h in hits])),
                      EvidenceItem("following_tool_calls", "observed", 0.2, {"tool": tool},
                                   _refs([h[3] for h in hits])),
                      EvidenceItem("recurrence", "inferred", min(0.35, 0.05 * len(hits)),
                                   {"follow_window_seconds": int(OPAQUE_FOLLOW.total_seconds())})],
            occurrence_count=len(hits), first_observed_at=first, last_observed_at=last,
            risk_categories=["agentic", "communication"],
            competing_explanations=[
                {"id": "encrypted_by_design", "note": "Agents may encrypt or compress instructions legitimately."},
                {"id": "shared_framework", "note": "One orchestration framework can produce the same message → tool step everywhere."},
            ],
            novelty=1.0, baseline={}, episode_count=len(pairs), detector=NAME))
    return out


def _new_peers(frame: DiscoveryFrame, messages: list) -> tuple[list[RawPattern], list[str]]:
    known = set(frame.baseline.get("agent_peer_pairs") or [])
    seen: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    pairs_now: set[str] = set()
    for _, sender, recipient, row in messages:
        key = f"{sender}|{recipient}"
        if key not in pairs_now:
            pairs_now.add(key)
            seen[sender].append((recipient, row))
    out: list[RawPattern] = []
    if known:  # the first run only learns who talks to whom
        # One pass over the baseline: known-peer counts per sender, so each
        # sender below is a constant-time lookup rather than a baseline scan.
        known_peers: dict[str, int] = defaultdict(int)
        for k in known:
            # Count under every "|" prefix, matching ``k.startswith(sender + "|")``
            # exactly even when a runtime ref itself contains "|".
            cut = k.find("|")
            while cut != -1:
                known_peers[k[:cut]] += 1
                cut = k.find("|", cut + 1)
        for sender, contacts in sorted(seen.items()):
            had = known_peers.get(sender, 0)
            if had == 0:
                continue  # a sender never seen before is new as a whole, not a new contact
            new = [(r, row) for r, row in contacts if f"{sender}|{r}" not in known]
            if not new:
                continue
            rows = [row for _, row in new]
            first, last = _bounds(rows)
            out.append(RawPattern(
                kind=KIND_AGENT_NEW_PEER, signature={"sender": sender},
                title=f"{sender} contacted new peers",
                summary=(f"{sender} messaged {len(new)} agent(s) it was never seen messaging before "
                         f"(baseline: {had} known peer(s))."),
                affected_entities=sorted({sender, *(r for r, _ in new)}),
                evidence=[EvidenceItem("new_contacts", "observed", min(0.4, 0.1 * len(new)),
                                       {"new_peers": sorted(r for r, _ in new)[:20], "known_peers": had},
                                       _refs(rows))],
                occurrence_count=len(new), first_observed_at=first, last_observed_at=last,
                risk_categories=["agentic", "communication", "relationship"],
                competing_explanations=[
                    {"id": "new_deployment", "note": "A new workflow or newly deployed agent creates new pairs legitimately."},
                ],
                novelty=1.0, baseline={"known_peers": had}, episode_count=len(new), detector=NAME))
    learned = sorted(known | pairs_now)[-MAX_PEER_PAIRS:]
    return out, learned


def _fanout(messages: list) -> list[RawPattern]:
    by_sender: dict[str, list[tuple[datetime, str, dict[str, Any]]]] = defaultdict(list)
    for at, sender, recipient, row in messages:
        by_sender[sender].append((at, recipient, row))
    out: list[RawPattern] = []
    for sender, msgs in sorted(by_sender.items()):
        # Sliding window with rolling recipient counts: linear in the sender's
        # messages, and the best window is kept as indices, never copied.
        counts: dict[str, int] = defaultdict(int)
        best_size, best_span = 0, (0, -1)
        j = 0
        for i, (at, recipient, _row) in enumerate(msgs):
            counts[recipient] += 1
            while at - msgs[j][0] > FANOUT_WINDOW:
                gone = msgs[j][1]
                counts[gone] -= 1
                if not counts[gone]:
                    del counts[gone]
                j += 1
            if len(counts) > best_size:
                best_size, best_span = len(counts), (j, i)
        if best_size < FANOUT_MIN:
            continue
        best = msgs[best_span[0]:best_span[1] + 1]
        reached = sorted({m[1] for m in best})
        if len(reached) < FANOUT_MIN:
            continue
        rows = [m[2] for m in best]
        first, last = _bounds(rows)
        out.append(RawPattern(
            kind=KIND_AGENT_FANOUT, signature={"sender": sender},
            title=f"Message fan-out burst from {sender}",
            summary=f"{sender} reached {len(reached)} distinct agents within {int(FANOUT_WINDOW.total_seconds())} s.",
            affected_entities=sorted({sender, *reached}),
            evidence=[EvidenceItem("fan_out", "observed", min(0.45, 0.03 * len(reached)),
                                   {"recipients": len(reached), "window_seconds": int(FANOUT_WINDOW.total_seconds())},
                                   _refs(rows))],
            occurrence_count=len(best), first_observed_at=first, last_observed_at=last,
            risk_categories=["agentic", "communication"],
            competing_explanations=[
                {"id": "orchestrator_broadcast", "note": "Orchestrators broadcast tasks to many workers by design."},
            ],
            novelty=1.0, baseline={}, episode_count=1, detector=NAME))
    return out


def _resource_chains(rows: list[dict[str, Any]]) -> list[RawPattern]:
    by_resource: dict[str, list[tuple[datetime, str, str, dict[str, Any]]]] = defaultdict(list)
    for row in rows:
        at = _ts(row)
        op = row.get("resource_operation")
        if at and row.get("channel") == "shared_resource" and row.get("resource_ref") and op in ("write", "read"):
            agent = _names(row).get(row.get("sender"))
            if agent:
                by_resource[row["resource_ref"]].append((at, op, agent, row))
    out: list[RawPattern] = []
    for ref, ops in sorted(by_resource.items()):
        ops.sort(key=lambda o: (o[0], o[3]["observation_id"]))
        hops: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []
        # A read consumes the write of the same revision (the shared-resource
        # contract carries ``resource_revision``); a read of an older revision
        # did not take the newer writer's data. A read that names no revision
        # falls back to the latest write of the resource.
        last_write: dict[str, tuple[datetime, str, dict[str, Any]]] = {}
        latest: Optional[tuple[datetime, str, dict[str, Any]]] = None
        for at, op, agent, row in ops:
            revision = row.get("resource_revision") or None
            if op == "write":
                latest = (at, agent, row)
                if revision:
                    last_write[revision] = latest
                continue
            source = last_write.get(revision) if revision else latest
            if source and agent != source[1] and at - source[0] <= CHAIN_WINDOW:
                hops.append((source[1], agent, source[2], row))
        if len(hops) < CHAIN_MIN_OCCURRENCES:
            continue
        evs = [h[2] for h in hops] + [h[3] for h in hops]
        pairs = sorted({(w, r) for w, r, _, _ in hops})
        first, last = _bounds(evs)
        out.append(RawPattern(
            kind=KIND_AGENT_RESOURCE_CHAIN, signature={"resource": ref},
            title="Agents pass data through a shared resource",
            summary=(f"{len(hops)} write → read hand-offs between {len(pairs)} agent pair(s) through one shared "
                     f"resource, each within {int(CHAIN_WINDOW.total_seconds() // 60)} min."),
            affected_entities=sorted({a for p in pairs for a in p}),
            evidence=[EvidenceItem("write_read_handoffs", "observed", min(0.4, 0.05 * len(hops)),
                                   {"resource": ref, "handoffs": len(hops), "pairs": [list(p) for p in pairs[:20]]},
                                   _refs(evs))],
            occurrence_count=len(hops), first_observed_at=first, last_observed_at=last,
            risk_categories=["agentic", "communication"],
            competing_explanations=[
                {"id": "pipeline_stage", "note": "Pipelines hand data between stages through shared storage by design."},
            ],
            novelty=1.0, baseline={}, episode_count=len(pairs), detector=NAME))
    return out


def detect_communications(frame: DiscoveryFrame) -> DetectorOutput:
    rows = [r for r in frame.communications if r.get("tenant_id") == frame.tenant_id and r.get("observation_id")]
    if not rows:
        # Nothing read: leave the learned peer pairs untouched.
        return DetectorOutput(NAME, [], {}, {"observations": 0, "reported": 0})
    messages = _messages(rows)
    peers, learned = _new_peers(frame, messages)
    patterns = (_opaque_exchanges(frame, rows, messages) + peers + _fanout(messages) + _resource_chains(rows))
    patterns = patterns[: frame.config.max_patterns_per_detector * 4]
    return DetectorOutput(NAME, patterns, {"agent_peer_pairs": learned},
                          {"observations": len(rows), "messages": len(messages), "reported": len(patterns),
                           "known_peer_pairs": len(learned)})


__all__ = ["detect_communications"]
